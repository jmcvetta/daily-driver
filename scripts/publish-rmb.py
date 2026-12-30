#!/usr/bin/env python3
"""Verify a complete draft release before publishing it and moving Git aliases."""

import argparse
import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlencode

TARGETS = (
    "x86_64-unknown-linux-musl",
    "aarch64-unknown-linux-musl",
)
REPO = "jmcvetta/daily-driver"
RELEASES = f"repos/{REPO}/releases"
STABLE_TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
COMMIT_SHA = re.compile(r"[0-9a-f]{40}")


def run(*args: str) -> bytes:
    """Run a command and return its standard output."""
    return subprocess.check_output(args)


def validate_identity(tag: str, sha: str) -> None:
    """Pin the checkout, both plugin versions and the exact tag to one commit."""
    if not STABLE_TAG.fullmatch(tag):
        raise ValueError("expected an exact v<major>.<minor>.<patch> tag")
    if not COMMIT_SHA.fullmatch(sha):
        raise ValueError("expected a full lowercase commit SHA")
    for manifest in (".claude-plugin/plugin.json", ".omp-plugin/plugin.json"):
        version = json.loads(Path(manifest).read_text(encoding="utf-8"))["version"]
        if tag != f"v{version}":
            raise ValueError(f"tag does not match plugin version in {manifest}")
    head = run("git", "rev-parse", "HEAD^{commit}").decode().strip()
    tagged = run("git", "rev-parse", f"refs/tags/{tag}^{{commit}}").decode().strip()
    if head != sha or tagged != sha:
        raise ValueError("checkout, exact tag and release commit differ")


def marketplace(tag: str, sha: str) -> bytes:
    """Pin the Daily Driver marketplace source without changing other entries."""
    catalog = json.loads(Path(".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    plugins = catalog["plugins"]
    entries = [plugin for plugin in plugins if plugin["name"] == "daily-driver"]
    if (
        catalog["name"] != "daily-driver"
        or len(entries) != 1
        or not any(plugin["name"] == "worktrunk" for plugin in plugins)
    ):
        raise ValueError("marketplace identity or entries differ")
    if tag != f"v{entries[0]['version']}":
        raise ValueError("tag does not match marketplace plugin version")
    entries[0]["source"] = {"source": "github", "repo": REPO, "sha": sha}
    return (json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode()


def assets(directory: Path, tag: str, sha: str) -> dict[str, bytes]:
    """Read and validate the complete asset set before any remote operation."""
    expected = {}
    for target in TARGETS:
        name = "rmb-" + target
        binary = (directory / name).read_bytes()
        if not binary:
            raise ValueError(f"empty executable: {name}")
        checksum = f"{hashlib.sha256(binary).hexdigest()}  {name}\n".encode()
        if (directory / (name + ".sha256")).read_bytes() != checksum:
            raise ValueError(f"invalid checksum: {name}")
        expected[name] = binary
        expected[name + ".sha256"] = checksum
    expected["marketplace.json"] = marketplace(tag, sha)
    return expected


def api(*args: str) -> bytes:
    """Use authenticated gh requests against GitHub.com."""
    return run("gh", "api", "--hostname", "github.com", *args)


def release_is_draft(release: dict, release_id: int, tag: str) -> bool:
    """Check the release ID and tag; the exact remote tag binds its commit."""
    if (
        type(release.get("id")) is not int
        or release["id"] != release_id
        or release.get("tag_name") != tag
        or release.get("prerelease") is not False
        or type(release.get("draft")) is not bool
    ):
        raise ValueError("release identity or state mismatch")
    return release["draft"]


def require_draft(release_path: str, release_id: int, tag: str) -> None:
    """Stop writes if the draft changed after it was first inspected."""
    release = json.loads(api(release_path))
    if not release_is_draft(release, release_id, tag):
        raise ValueError("release is no longer a draft; retry to verify publication")


def inventory(release_path: str, expected: dict[str, bytes]) -> dict:
    """Collect the relevant assets across all pages of the release inventory."""
    pages = json.loads(api("--paginate", "--slurp", f"{release_path}/assets?per_page=100"))
    found = {}
    for page in pages:
        for item in page:
            name = item["name"]
            if name not in expected:
                continue
            if name in found:
                raise ValueError(f"duplicate asset: {name}")
            found[name] = item
    return found


def verify_existing(found: dict, expected: dict[str, bytes], *, complete: bool) -> None:
    """Read back assets by ID and reject missing required, unfinished, or different bytes."""
    if complete and (missing := expected.keys() - found.keys()):
        raise ValueError(f"release inventory is incomplete: {', '.join(sorted(missing))}")
    for name, item in found.items():
        if item.get("state") != "uploaded":
            raise ValueError(f"asset is not uploaded: {name}")
        actual = api("-H", "Accept: application/octet-stream", f"{RELEASES}/assets/{item['id']}")
        if actual != expected[name]:
            raise ValueError(f"released asset differs: {name}; never overwrite it")


def upload(release_path: str, name: str, data: bytes) -> None:
    """Upload bytes to the fixed GitHub endpoint without following redirects."""
    token = os.environ.get("GH_TOKEN")
    if not token:
        raise ValueError("GH_TOKEN is required to upload release assets")
    connection = http.client.HTTPSConnection("uploads.github.com", timeout=120)
    endpoint = f"/{release_path}/assets?{urlencode({'name': name})}"
    try:
        connection.request("POST", endpoint, body=data, headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/octet-stream",
            "User-Agent": "daily-driver-release-publisher",
            "X-GitHub-Api-Version": "2022-11-28",
        })
        status = connection.getresponse().status
    except (OSError, http.client.HTTPException):
        raise ValueError(f"could not upload asset: {name}") from None
    finally:
        connection.close()
    if status != 201:
        raise ValueError(f"upload failed for {name}: HTTP {status}")


def newer_published_release(tag: str) -> bool:
    """Detect a strictly newer stable version, regardless of API result order."""
    version = tuple(map(int, tag[1:].split(".")))
    pages = json.loads(api("--paginate", "--slurp", f"{RELEASES}?per_page=100"))
    for page in pages:
        for release in page:
            if release.get("draft") is False and release.get("prerelease") is False:
                match = STABLE_TAG.fullmatch(release["tag_name"])
                if match and tuple(map(int, match.groups())) > version:
                    return True
    return False


def remote_refs(*tags: str) -> dict[str, str]:
    """Observe remote tag object IDs together with annotated tags' peeled IDs."""
    patterns = []
    for tag in tags:
        ref = f"refs/tags/{tag}"
        patterns.extend((ref, ref + "^{}"))
    rows = run("git", "ls-remote", "origin", *patterns).decode().splitlines()
    return {ref: oid for oid, ref in (row.split("\t") for row in rows)}


def verify_remote_tag(refs: dict[str, str], tag: str, sha: str) -> None:
    """Reject a missing exact remote tag or a tag that points elsewhere."""
    ref = f"refs/tags/{tag}"
    if ref not in refs or refs.get(ref + "^{}", refs[ref]) != sha:
        raise ValueError("exact remote tag does not match the release commit")


def move_aliases(release_id: int, tag: str, sha: str) -> None:
    """Advance the latest release aliases in one leased push, without rewinding."""
    major, minor, _ = tag.split(".")
    aliases = (major, f"{major}.{minor}")
    refs = remote_refs(tag, *aliases)
    verify_remote_tag(refs, tag, sha)
    if json.loads(api(f"{RELEASES}/latest"))["id"] != release_id:
        print("Release is not current latest; aliases unchanged")
        return

    updates = {}
    for alias in aliases:
        ref = f"refs/tags/{alias}"
        oid = refs.get(ref, "")
        commit = refs.get(ref + "^{}", oid)
        if commit == sha:
            continue
        if commit:
            try:
                run("git", "merge-base", "--is-ancestor", commit, sha)
            except subprocess.CalledProcessError as error:
                if error.returncode != 1:
                    raise
                raise ValueError(f"refusing to rewind alias: {alias}") from error
        updates[alias] = oid

    if not updates:
        return
    leases = []
    refspecs = []
    for alias, oid in updates.items():
        run(
            "git", "-c", "user.name=github-actions[bot]",
            "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
            "tag", "-f", "-a", alias, "-m", f"Release {alias} ({tag})", sha,
        )
        ref = f"refs/tags/{alias}"
        leases.append(f"--force-with-lease={ref}:{oid}")
        refspecs.append(f"{ref}:{ref}")
    run(
        "git", "-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential",
        "push", "--atomic", "--no-follow-tags", *leases, "origin", *refspecs,
    )


def publish(release_id: int, tag: str, sha: str, expected: dict[str, bytes]) -> None:
    """Verify the release contents and promote only a complete, non-stale draft."""
    release_path = f"{RELEASES}/{release_id}"
    draft = release_is_draft(json.loads(api(release_path)), release_id, tag)
    verify_remote_tag(remote_refs(tag), tag, sha)
    found = inventory(release_path, expected)
    verify_existing(found, expected, complete=not draft)
    if draft:
        missing = expected.keys() - found.keys()
        if missing:
            require_draft(release_path, release_id, tag)
            verify_remote_tag(remote_refs(tag), tag, sha)
            for name, data in expected.items():
                if name in missing:
                    upload(release_path, name, data)
            verify_existing(inventory(release_path, expected), expected, complete=True)
        require_draft(release_path, release_id, tag)

    verify_remote_tag(remote_refs(tag), tag, sha)
    if newer_published_release(tag):
        print("Newer stable release exists; publication and aliases unchanged")
        return
    if draft:
        release = json.loads(api(
            "--method", "PATCH", "--field", "draft=false", "--raw-field", "make_latest=true", release_path,
        ))
        if release_is_draft(release, release_id, tag):
            raise ValueError("release did not leave draft state")
    move_aliases(release_id, tag, sha)
    print("Published inventory and bytes verified")


def main() -> None:
    """Validate local inputs and write to GitHub only in publish mode."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--release-id", type=int)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    if args.publish and (args.release_id is None or args.release_id <= 0):
        parser.error("--publish requires a positive --release-id")
    validate_identity(args.tag, args.sha)
    expected = assets(args.directory, args.tag, args.sha)
    if not args.publish:
        print("Identity and complete asset set validated; no release writes")
        return
    publish(args.release_id, args.tag, args.sha, expected)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError, KeyError) as error:
        print(f"rmb publication failed: {error}", file=sys.stderr)
        sys.exit(1)
