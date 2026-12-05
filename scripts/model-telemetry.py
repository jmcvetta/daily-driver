#!/usr/bin/env python3
"""Mine per-model rework from undertaking claims and review comments.

Claims carry model provenance; historical first-readiness reports may also
carry elapsed time and provenance. `review-cycle` posts `Review verification`
comments with pass, findings and outcome. Missing historical timing remains
unavailable; this analysis never requires a report to be published.

This script walks a repository's merged pull requests, keeps the ones that
closed a task issue or bug issue (`Closes #N` in the body, `task` or `bug`
label on #N), parses the comments above plus the check-runs list on the pull
request's head SHA, and writes one JSON record per pull request under
`evals/provenance/production/<owner>/<repo>/<pr>.json`. `render_table` then folds
every repository's records into the per-model table in
`evals/provenance/production/README.md`.

USAGE

    python3 scripts/model-telemetry.py jmcvetta/daily-driver
    python3 scripts/model-telemetry.py jmcvetta/career --since 2026-08-01
    python3 scripts/model-telemetry.py jmcvetta/daily-driver --refresh

Needs `GITHUB_TOKEN` or `GH_TOKEN` for the REST API. No third-party import --
the REST client is `urllib`, the same choice `scripts/evals-cases-from-prs.py`
makes and for the same reason: nothing here needs the dev venv.

WHY PULL REQUESTS ARE THE WALK, NOT ISSUES

The task as described walks "closed issues labelled task or bug" and follows
each to its closing pull request. REST v3 exposes no such link -- only
GraphQL returns an issue's closing pull requests, and this script is
REST-only by design (see above). `scripts/evals-cases-from-prs.py` already
solved the same problem in the other direction: walk merged pull requests,
and read `Closes #N` out of each one's own body (a line `undertake`'s `pr`
step always writes). This script reuses that direction and that regex.

FIXTURE GROUNDING

The comment shapes below are read from real, current comments on this
repository -- issue #414's claim comment (pre-`provenance`-skill shape) and
pull request #418's claim, `Review verification`, and `First-readiness
report` comments (post-`provenance`-skill shape) -- rather than from the
task issue's own prose, which predates pull request #418 and describes an
older readiness-report shape (`Claimed`/`Ready`/`Elapsed`/`Model`/`Harness`/
`Session`/`Head` as separate lines) that no longer matches what `undertake`
actually posts. Both the old claim shape (`Model:`/`session:` with no
`Harness:` line or leading `---`), the historical three-field block
(`Model:`/`Harness:`/`session:`), and the current provider-inclusive block
(`Model:`/`Provider:`/`Harness:`/`Session:`) parse, because a repository
walked with `--since` unset sees every era.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PRODUCTION_DIR = ROOT / "evals" / "provenance" / "production"
README_PATH = PRODUCTION_DIR / "README.md"

API_ROOT = "https://api.github.com"


class TelemetryError(Exception):
    """A GitHub call that never succeeded, or a bad CLI argument."""


# ---------------------------------------------------------------------------
# Comment grammars -- pure functions, each exercised offline by
# `scripts/check-model-pr-metrics.py` against fixture text.
# ---------------------------------------------------------------------------

# `Model: ...` then an optional `Provider: ...` and `Harness: ...`, then
# `Session:`/`session: ...`, each on its own line. The `Provider:` and
# `Harness:` lines are optional so this one pattern parses the oldest claim
# shape (`Model:`/`session:` only), the historical `provenance` block
# (`Model:`/`Harness:`/`session:`), and the current provider-inclusive block
# (`Model:`/`Provider:`/`Harness:`/`Session:`) -- the leading `---` is not
# required, since it is found wherever it falls, the way
# `skills/provenance/SKILL.md` says the claim lookup must. The provider is
# consumed but not returned: telemetry's output schema does not aggregate by
# provider.
_PROVENANCE_RE = re.compile(
    r"^Model: ?(?P<model>\S.*)$\n"
    r"(?:^Provider: ?\S.*$\n)?"
    r"(?:^Harness: ?(?P<harness>\S.*)$\n)?"
    r"^[Ss]ession: ?(?P<session>\S.*)$",
    re.MULTILINE,
)
# A standalone fallback for `harness:` lines that fall outside the `Model:`/
# `Harness:`/`Session:` sequence above -- the oldest readiness-report shape
# (PR #405's own, pre-dating even the pre-`provenance`-skill claim shape)
# writes `Model:`, then `session:`, then a trailing lowercase `harness:` line.
_HARNESS_LINE_RE = re.compile(r"^harness: ?(?P<harness>\S.*)$", re.MULTILINE | re.IGNORECASE)


def parse_provenance_block(body: str) -> dict[str, str | None] | None:
    """The `model`, `harness` (or None) and `session` a `Model:`/`Session:`
    pair names, or None where the text carries no such pair. The provider
    line, when present, is accepted and not returned.
    """
    match = _PROVENANCE_RE.search(body)
    if not match:
        return None
    fields = match.groupdict()
    harness = fields["harness"].strip() if fields["harness"] else None
    if harness is None:
        stray = _HARNESS_LINE_RE.search(body)
        harness = stray.group("harness").strip() if stray else None
    return {
        "model": fields["model"].strip(),
        "harness": harness,
        "session": fields["session"].strip(),
    }


def find_claim_comment(comments: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The earliest issue comment shaped like `undertake`'s claim: a `Branch:`
    line and a parseable provenance pair. Earliest, not first-found, because
    a claim collision (`SKILL.md`'s `Claim the issue`) leaves more than one
    and the earliest is the one whose clock is running.
    """
    candidates = [
        c
        for c in comments
        if "Branch:" in str(c.get("body") or "")
        and parse_provenance_block(str(c.get("body") or ""))
    ]
    if not candidates:
        return None
    return min(candidates, key=lambda c: str(c.get("created_at") or ""))


_READINESS_MARKER = "First-readiness report"
_READINESS_HEADING = "# First-readiness report 🎉"
# Only the exact H1 is current; historical reports used the unheaded marker.
_READINESS_TIMES_RE = re.compile(
    r"from claim \((?P<claimed>[^)]+)\) to (?:first merge readiness|first ready-for-review gate) \((?P<ready>[^)]+)\)"
)
# Pre-`provenance`-skill shape: separate "start: T1" / "ready: T2" lines
# (PR #405's own First-readiness report reads this way).
_START_READY_RE = re.compile(
    r"^start: ?(?P<claimed>\S.*)$\n^ready: ?(?P<ready>\S.*)$",
    re.MULTILINE | re.IGNORECASE,
)
# Case-insensitive: the current shape writes "Head:", the older one "head:".
_HEAD_RE = re.compile(r"^head: ?(?P<sha>[0-9a-f]{7,40})$", re.MULTILINE | re.IGNORECASE)


def _parse_iso(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def find_readiness_report(comments: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The pull request's current or historical first-readiness report."""
    for comment in comments:
        body = str(comment.get("body") or "")
        first_line = body.lstrip().splitlines()[0] if body.lstrip() else ""
        if first_line in {_READINESS_HEADING, _READINESS_MARKER}:
            return comment
    return None


def parse_readiness_report(body: str) -> dict[str, Any]:
    """Elapsed minutes, claim timestamp, readiness timestamp, head SHA and
    provenance pair from one first-readiness report.

    New reports timestamp the first successful ready-for-review gate before
    the ready transition. Historical reports may timestamp merge readiness
    after that transition; both remain readable. Timing fields are `None`
    where the report has no recoverable start.
    """
    elapsed_minutes: float | None = None
    claimed_at: str | None = None
    ready_at: str | None = None
    times = _READINESS_TIMES_RE.search(body) or _START_READY_RE.search(body)
    if times:
        claimed_dt = _parse_iso(times.group("claimed"))
        ready_dt = _parse_iso(times.group("ready"))
        if claimed_dt and ready_dt:
            claimed_at = times.group("claimed")
            ready_at = times.group("ready")
            elapsed_minutes = round((ready_dt - claimed_dt).total_seconds() / 60, 2)

    head_match = _HEAD_RE.search(body)
    provenance = parse_provenance_block(body) or {"model": None, "harness": None, "session": None}

    return {
        "model": provenance["model"],
        "harness": provenance["harness"],
        "session": provenance["session"],
        "claimed_at": claimed_at,
        "ready_at": ready_at,
        "elapsed_minutes": elapsed_minutes,
        "head_sha": head_match.group("sha") if head_match else None,
    }


_REVIEW_VERIFICATION_MARKER = "Review verification"
_PASS_RE = re.compile(r"^pass: (?P<n>\d+)$", re.MULTILINE)
_FINDINGS_LINE_RE = re.compile(r"^findings: (?P<value>.+)$", re.MULTILINE)
_OUTCOME_RE = re.compile(r"^outcome: (?P<value>.+)$", re.MULTILINE)


def parse_review_verification(body: str) -> dict[str, Any] | None:
    """One `Review verification` comment's `pass` number, `outcome`, and the
    count of its `findings:` lines -- a comment carrying `findings: none`
    counts zero, since that line records the absence of a finding rather than
    one named `none`.
    """
    if not body.lstrip().startswith(_REVIEW_VERIFICATION_MARKER):
        return None
    pass_match = _PASS_RE.search(body)
    outcome_match = _OUTCOME_RE.search(body)
    findings = [
        m.group("value").strip()
        for m in _FINDINGS_LINE_RE.finditer(body)
        if m.group("value").strip().lower() != "none"
    ]
    return {
        "pass": int(pass_match.group("n")) if pass_match else None,
        "outcome": outcome_match.group("value").strip() if outcome_match else None,
        "findings_count": len(findings),
    }


def parse_review_verifications(comments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every `Review verification` comment on the pull request, in order."""
    parsed = []
    for comment in comments:
        record = parse_review_verification(str(comment.get("body") or ""))
        if record is not None:
            parsed.append(record)
    return parsed


def count_check_reruns(check_runs: list[dict[str, Any]]) -> int:
    """Reruns on the head SHA: for each check-run name that appears more than
    once, every extra occurrence past the first is a rerun.
    """
    counts: dict[str, int] = {}
    for run in check_runs:
        name = str(run.get("name") or "")
        counts[name] = counts.get(name, 0) + 1
    return sum(count - 1 for count in counts.values() if count > 1)


_MODEL_CLASS_RE = re.compile(
    r"^##\s*Model class\s*$\s*`?(mechanical|routine|intermediate|complex|frontier)`?(?![\w-])",
    re.IGNORECASE | re.MULTILINE,
)


def read_model_class(issue_body: str | None) -> str:
    """The `## Model class` token from an issue body, or `unlabelled`.
    Same grammar `scripts/evals-cases-from-prs.py` reads, duplicated rather
    than imported -- every `check-*.py` and mining script in this repository
    is standalone, and the regex stays local.
    """
    if not issue_body:
        return "unlabelled"
    match = _MODEL_CLASS_RE.search(issue_body)
    return match.group(1).lower() if match else "unlabelled"


_CLOSES_RE = re.compile(
    r"\b(?:close[sd]?|fixe?[sd]?|resolve[sd]?)\s*:?\s*#(\d+)",
    re.IGNORECASE,
)


def closed_issue_number(pr_body: str | None) -> int | None:
    """The issue number a `Closes #N` / `Fixes #N` / `Resolves #N` line in the
    pull request body names, or None. Same grammar
    `scripts/evals-cases-from-prs.py` reads.
    """
    if not pr_body:
        return None
    match = _CLOSES_RE.search(pr_body)
    return int(match.group(1)) if match else None


def is_model_mismatch(claim_model: str | None, report_model: str | None) -> bool:
    """Whether the claim comment and the readiness report name two different,
    actually-reported models. A pull request with a claim but no readiness
    report has nothing for the claim to disagree with -- `report_model` is
    None there, never the `"unreported"` placeholder `build_record` displays.
    """
    return bool(claim_model and report_model and claim_model != report_model)


# ---------------------------------------------------------------------------
# GitHub REST client -- urllib only, the same shape as
# `scripts/evals-cases-from-prs.py`'s.
# ---------------------------------------------------------------------------


def _request(url: str, token: str) -> Any:
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - github REST API
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise TelemetryError(f"GET {url} -> {exc.code}: {detail[:300]}") from exc


def _paginated(url_template: str, token: str, max_pages: int = 50) -> list[Any]:
    items: list[Any] = []
    for page_number in range(1, max_pages + 1):
        page = _request(f"{url_template}&page={page_number}", token)
        if not isinstance(page, list):
            raise TelemetryError(f"expected a list from {url_template}, got {type(page).__name__}")
        items.extend(page)
        if len(page) < 100:
            break
    return items


def list_merged_pulls(owner: str, repo: str, token: str, max_pulls: int) -> list[dict[str, Any]]:
    url = f"{API_ROOT}/repos/{owner}/{repo}/pulls?state=closed&per_page=100&sort=updated&direction=desc"
    max_pages = (max_pulls + 99) // 100
    return _paginated(url, token, max_pages=max_pages)[:max_pulls]


def get_pr_files(owner: str, repo: str, number: int, token: str) -> list[dict[str, Any]]:
    return _paginated(f"{API_ROOT}/repos/{owner}/{repo}/pulls/{number}/files?per_page=100", token)


def get_issue(owner: str, repo: str, number: int, token: str) -> dict[str, Any] | None:
    try:
        return _request(f"{API_ROOT}/repos/{owner}/{repo}/issues/{number}", token)
    except TelemetryError as exc:
        if "-> 404" in str(exc):
            return None
        raise


def get_issue_comments(owner: str, repo: str, number: int, token: str) -> list[dict[str, Any]]:
    return _paginated(f"{API_ROOT}/repos/{owner}/{repo}/issues/{number}/comments?per_page=100", token)


def get_check_runs(owner: str, repo: str, sha: str, token: str) -> list[dict[str, Any]]:
    document = _request(f"{API_ROOT}/repos/{owner}/{repo}/commits/{sha}/check-runs?per_page=100", token)
    runs = document.get("check_runs", []) if isinstance(document, dict) else []
    return runs


# ---------------------------------------------------------------------------
# The walk.
# ---------------------------------------------------------------------------


def build_record(
    owner: str,
    repo: str,
    token: str,
    pr: dict[str, Any],
    issue: dict[str, Any],
) -> dict[str, Any]:
    """One pull request's telemetry record. `pr` and `issue` are the raw
    REST documents for the pull request (from the merged-pulls list -- it
    already carries `merged_at`, `head`, `base` and `body`) and the task or
    bug issue it closes.
    """
    number = pr["number"]
    files = get_pr_files(owner, repo, number, token)
    additions = sum(int(f.get("additions") or 0) for f in files)
    deletions = sum(int(f.get("deletions") or 0) for f in files)

    pr_comments = get_issue_comments(owner, repo, number, token)
    issue_comments = get_issue_comments(owner, repo, issue["number"], token)

    claim = find_claim_comment(issue_comments)
    claim_provenance = parse_provenance_block(str(claim.get("body") or "")) if claim else None

    readiness_comment = find_readiness_report(pr_comments)
    readiness = parse_readiness_report(str(readiness_comment.get("body") or "")) if readiness_comment else None

    verifications = parse_review_verifications(pr_comments)

    head_sha = str((pr.get("head") or {}).get("sha") or "")
    check_runs = get_check_runs(owner, repo, head_sha, token) if head_sha else []

    report_model = readiness["model"] if readiness else None
    claim_model = claim_provenance["model"] if claim_provenance else None
    model = report_model or claim_model or "unreported"

    return {
        "repo": f"{owner}/{repo}",
        "issue": issue["number"],
        "pull_request": number,
        "model": model,
        "claim_model": claim_model,
        "model_mismatch": is_model_mismatch(claim_model, report_model),
        "harness": readiness["harness"] if readiness else (claim_provenance["harness"] if claim_provenance else None),
        "session": readiness["session"] if readiness else (claim_provenance["session"] if claim_provenance else None),
        "claimed_at": readiness["claimed_at"] if readiness else None,
        "ready_at": readiness["ready_at"] if readiness else None,
        "elapsed_minutes": readiness["elapsed_minutes"] if readiness else None,
        # No `Review verification` comment means the count is unavailable, not
        # zero: a zero would claim a review that found nothing.
        "review_passes": len(verifications) if verifications else None,
        "findings_count": sum(v["findings_count"] for v in verifications) if verifications else None,
        "check_reruns": count_check_reruns(check_runs),
        "merged_at": pr.get("merged_at"),
        "additions": additions,
        "deletions": deletions,
        "changed_files": len(files),
        "model_class": read_model_class(issue.get("body")),
    }


def scan_repository(
    owner: str,
    repo: str,
    token: str,
    since: datetime | None,
    max_pulls: int,
    refresh: bool,
) -> list[Path]:
    """Write a record for every merged pull request that closed a `task` or
    `bug` issue, since `since` if given. Idempotent: a record already on disk
    for a merged pull request is left alone unless `refresh` is set. Returns
    the paths written.
    """
    repo_dir = PRODUCTION_DIR / owner / repo
    written: list[Path] = []

    for pr in list_merged_pulls(owner, repo, token, max_pulls):
        merged_at = pr.get("merged_at")
        if not merged_at:
            continue
        if since is not None:
            merged_dt = _parse_iso(merged_at)
            if merged_dt is None or merged_dt < since:
                continue

        out_path = repo_dir / f"{pr['number']}.json"
        if out_path.exists() and not refresh:
            continue

        issue_number = closed_issue_number(pr.get("body"))
        if issue_number is None:
            continue
        issue = get_issue(owner, repo, issue_number, token)
        if issue is None:
            continue
        labels = {label.get("name") for label in issue.get("labels", []) if isinstance(label, dict)}
        if not labels & {"task", "bug"}:
            continue

        record = build_record(owner, repo, token, pr, issue)
        repo_dir.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        written.append(out_path)

    return written


# ---------------------------------------------------------------------------
# The renderer.
# ---------------------------------------------------------------------------


def load_all_records() -> list[dict[str, Any]]:
    """Every pull-request record on disk, across every repository directory
    under `evals/provenance/production/`, in path order.
    """
    if not PRODUCTION_DIR.exists():
        return []
    records = []
    for path in sorted(PRODUCTION_DIR.glob("*/*/*.json")):
        records.append(json.loads(path.read_text(encoding="utf-8")))
    return records


def render_table(records: list[dict[str, Any]]) -> str:
    """Markdown table, one row per model: count, median elapsed minutes,
    median review passes, findings per pull request, and rerun rate. Medians,
    not means, for elapsed time and passes -- a single very long undertaking
    should not move every other model's row. Review passes and findings are
    conditional on a `Review verification` comment existing: they use only
    records where they are known, and a model with none reads `n/a`.
    """
    by_model: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        by_model.setdefault(record["model"], []).append(record)

    lines = [
        "| Model | PRs | Median elapsed | Median review passes | Findings/PR | Rerun rate |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for model in sorted(by_model):
        rows = by_model[model]
        elapsed = [r["elapsed_minutes"] for r in rows if r["elapsed_minutes"] is not None]
        median_elapsed = f"{statistics.median(elapsed):.0f} min" if elapsed else "n/a"
        passes = [r["review_passes"] for r in rows if r["review_passes"] is not None]
        median_passes = f"{statistics.median(passes):g}" if passes else "n/a"
        findings = [r["findings_count"] for r in rows if r["findings_count"] is not None]
        findings_per_pr = f"{sum(findings) / len(findings):.1f}" if findings else "n/a"
        rerun_rate = sum(1 for r in rows if r["check_reruns"] > 0) / len(rows)
        lines.append(
            f"| {model} | {len(rows)} | {median_elapsed} | {median_passes} | "
            f"{findings_per_pr} | {rerun_rate:.0%} |"
        )
    return "\n".join(lines) + "\n"


def write_readme(records: list[dict[str, Any]]) -> None:
    """Render `evals/provenance/production/README.md` from `records`."""
    table = render_table(records)
    repos = sorted({r["repo"] for r in records})
    body = (
        "# Production provenance\n\n"
        "Per-model rework mined from `undertake` claims, historical readiness "
        "reports where available, and `review-cycle`'s `Review verification` comments, by "
        "`scripts/model-telemetry.py`. Each pull request under a repository "
        "directory here is one JSON record; this table is `render_table` over "
        "every record present.\n\n"
        "Refresh a repository with `make model-telemetry REPO=owner/repo`, or "
        "`python3 scripts/model-telemetry.py owner/repo --refresh` to re-fetch "
        "records already on disk.\n\n"
        "Median review passes and Findings/PR cover only pull requests with a "
        "`Review verification` comment; `n/a` means none had one.\n\n"
        f"Sources: {', '.join(repos) if repos else 'none yet'}.\n\n"
        f"{table}"
    )
    PRODUCTION_DIR.mkdir(parents=True, exist_ok=True)
    README_PATH.write_text(body, encoding="utf-8")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repo", help="owner/repo to scan for merged pull requests")
    parser.add_argument("--since", default=None, help="only pull requests merged on or after this ISO date")
    parser.add_argument("--refresh", action="store_true", help="re-fetch records already on disk")
    parser.add_argument("--max-pulls", type=int, default=200, help="most recently updated merged PRs to scan")
    args = parser.parse_args(argv)

    owner, _, repo = args.repo.partition("/")
    if not repo:
        parser.error("repo must be 'owner/repo'")

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token:
        raise TelemetryError("GITHUB_TOKEN or GH_TOKEN must be set")

    since = None
    if args.since:
        since = datetime.strptime(args.since, "%Y-%m-%d").replace(tzinfo=timezone.utc)

    written = scan_repository(owner, repo, token, since, args.max_pulls, args.refresh)
    print(f"{args.repo}: {len(written)} record(s) written")

    write_readme(load_all_records())
    print(f"wrote {README_PATH.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except TelemetryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)
