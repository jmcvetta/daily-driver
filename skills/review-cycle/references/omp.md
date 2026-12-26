# Omp routes — review-cycle

`SKILL.md` names each operation in words. This file names the call, for a
session running in Oh My Pi. Claude Code's routes are in
[`claude.md`](claude.md), Codex's in [`codex.md`](codex.md).


The review surface
==================

The **`reviewer`** task agent, dispatched through the `task` tool, is the
default review surface: a code-review specialist taking the pull request brief
and reading the diff through `pr://`. An explicit operator selection overrides
this default for its stated scope under `Operator-selected review method`.

**It takes no effort argument.** Use Omp's effective task-agent model and
reasoning depth or effort for `reviewer`, read from the task tool's agent
listing when it reports them. Do not substitute a hard-coded model, a sample
overlay, or the owner's model. The round does not set a level by hand or change
persistent configuration. An operator may supply a reviewer override at Omp
startup or explicitly select an independent method for the pass; the owner
does not edit persistent configuration. For a deeper pass, point the operator
to the startup override route shown in `omp_configs/README.md` rather than
changing persistent settings; that example is not a product default.

**The delegated reviewer posts its own review.** Give it the relevant history,
the reviewed revision, and the current head, and include the shared checklist
from `review-record.md` in both the full-review and fix-delta briefs. Tell it
in the dispatch that its brief is the complete contract and that it must not
load `review-cycle`. At dispatch record the review method, configured model,
reasoning depth, and any other actual depth controls available; use
`unreported` for unavailable values and never infer them from transcripts or
the publishing owner. Before it returns, it calls `daily_driver_post_review`
with the reviewed `commitId`, a `body` recording verdict, scope, those
configured method, model, and depth facts, assessed areas, what was ruled out,
and coverage limits, and one inline `comments` entry per line-specific
finding. A clean review has the body and no comments. It must not edit files,
run checks, answer findings, or resolve threads; posting the review is its
only repository-side write.

`daily_driver_post_review` fixes the event to `COMMENT`, rejects a head that
moved from `commitId`, and returns `{reviewId, htmlUrl, commitId}`. A full
review that returns no current review URL is incomplete: no corrections and
no readiness. Input and GitHub validation rejections may be corrected and
retried, but one pass creates one successful review. After a timeout,
disconnect, or other uncertain submission, read the pull request's existing
reviews before any retry so a created review is not duplicated. The owner also
verifies that the returned review still covers the current head before fixes.

There is no owner-scribe route, per-comment posting mode, separate
review-summary comment, or ordinary-comment fallback for the default delegated
review. An implementor-authored summary is not this evidence. Existing
credible independent human or agent review can supply the review evidence
without another task dispatch.

### Delegated reviewer posting and attribution

Every review body, inline comment, and threaded reply carries one provenance
block for its actual author. The reviewer child's own session writes the
review, so the tool adds that child's ordinary provenance to the review body
and to every inline comment. Do not pass `reviewerModel`, `reviewerProvider`,
or `reviewerSession` for this route.

The wrapper's reviewer-attribution parameters remain available to unrelated
callers that record someone else's result: for those, use the observed model,
provider, and session, with `unreported` for each unavailable field. Do not
inspect persisted reviewer transcripts or infer identity from the configured
role, another review pass, or the publisher's session. Link existing published
results without rewriting them. Configured model and depth values go in the
review text, not in provenance fields; the child's own
`daily_driver_post_review` call remains the authority for its observed
attribution.

Dispatch deadline and incomplete results
----------------------------------------

**Bound every new Omp full-review or fix-delta dispatch.** Fix one absolute
deadline per dispatch at launch, fifteen minutes after start. The bound covers
analysis, publication, and any submission retry; it is not the CI window and
never renews. Retain the exact job or process ID, reviewed SHA, and deadline.
The shared freshness rule still permits reusing an already completed credible
review whose content is unchanged; it does not turn a head-moved in-flight
dispatch into a completed one.

For the default `task` dispatch, retain the job ID returned by the `task` tool
and arm a one-shot `daily_driver_schedule` wake for the remainder, bound to the
exact pull request through `prUrl` where applicable. On expiry, observed head
movement, or operator supersession, stop that job with
`write proc://<job-id>/kill`. Cancel the wake with `daily_driver_cancel_schedule`
using the trigger ID it returned after completion or cancellation; an
already-delivered wake must match the active invocation before it acts. If
arming the wake fails after launch, stop the newly started task and report that
the bound could not be installed. This is an invocation deadline, not a second
PR owner reminder or a CI watch. It stops a live task on the deadline wake; do
not claim the timer is a process-enforced hard kill.

A selected method running as a process uses an existing whole-process timeout,
including termination grace, and its supported stop handle; for OCR,
`--timeout` bounds subtasks only. If an invoked route cannot be bounded and
stopped, report that gap instead of starting unbounded work or silently falling
back.

On a result or deadline wake, verify that the dispatch completed within its
bound and still covers the current head. Timeout, partial coverage, a head
moved during the dispatch, and supersession are incomplete outcomes: report
the reason, and do not accept late or partial output as a clean review. When
publication is uncertain, inspect existing reviews before any retry; do not
duplicate a late post or treat it as proof of timely completion. Stop the
obsolete job before any replacement; if stop cannot be confirmed, report the
gap. Do not change when a full review or fix-delta pass is required.

Operator-selected review method
-------------------------------

Honor the operator's selected independent method for its stated scope, including
a switch from a running review. Stop the superseded invocation before starting
its replacement. Do not silently fall back, install a replacement framework, or
change persistent reviewer configuration. The default method's prerequisites
are not prerequisites for a different selected method.

Give an invoked reviewer the pull request, actual base branch, reviewed and
current revisions, relevant history and dispositions, and applicable issue or
specification requirements. Include the shared checklist from
`review-record.md` in the brief. Tell it in the dispatch that its brief is the
complete contract and that it must not load `review-cycle`. For a full review,
require the complete three-dot pull-request diff, affected callers, and
relevant tests to be inspected for concrete correctness defects and unmet
requirements, not style.
For a fix-delta pass, use the bounded brief in `Fix-delta verification` below.
The reviewer must not edit files or run project checks; the author owns CI.
Apply `SKILL.md`'s effort rule only when the selected surface takes a level.

Require a result tied to the reviewed content, recording assessed areas, what
was ruled out, coverage limits, and concrete findings. Include valid diff
anchors where available. A failed invocation or partial coverage is not a
clean result. Do not silently switch methods again on failure.

For an operator-selected OCR pass only, record the requested `--effort` (review
rounds), separately configured model reasoning effort, and model. Require
`manifest.terminal_state == "complete"` and completed coverage of the
requested scope, not just selected paths or a zero exit. An absent or
incomplete manifest, skipped in-scope coverage, a reported truncation, or any
observed individual completion at or above 16,384 tokens makes the pass
incomplete, even with a complete manifest. Unknown telemetry stays
`unreported`. Do not add OCR as a default, dependency, or readiness gate.

Keep the selected method and scope clear in the review evidence. Use the
selected surface's own publication, and link an existing published result
instead of duplicating it. Apply
`Delegated reviewer posting and attribution` if the selected method delegates
the pass in Omp.


Fix-delta verification
======================

When a new pass is needed, dispatch one `reviewer` task agent unless the
operator selected another independent method. Existing credible independent
human or agent review of the delta can also satisfy the pass.

Give the reviewer the pull request, base branch, prior reviewed revision,
current revision, relevant original findings and dispositions. Include the
shared checklist from `review-record.md` in the brief. Tell it in the dispatch
that its brief is the complete contract and that it must not load
`review-cycle`. Require it to
compare the relevant pull-request content at those revisions, excluding
base-only changes, and inspect affected callers. Comparing the three-dot
pull-request diffs is one way to establish the content delta; do not infer it
from commit ancestry alone. It reports whether each implemented finding is
solved and any concrete regressions in that delta. It must not perform a
full-PR audit or offer style improvements.

When the default Omp delegate performs the fix-delta pass, it posts its own
review at the new head through `daily_driver_post_review`, under the same
contract: the reviewed revision, configured method, model, reasoning depth, and
other actual depth controls, assessed areas, ruled-out areas, whether each
implemented finding is solved, and any concrete regression or coverage limit
in its body; anchored defects inline; a clean pass as a body with no comments.
A pass that returns no current review URL is incomplete. Do not record the
result as an implementor comment. Preserve enough result history to recognize
repeated unresolved defects and failed approaches. The author must not invent
the reviewer's verdict.

An operator-selected method applies its own surface and publication rules to
the delta; do not require this tool of it. A method that cannot post directly
retains its closest supported native review record and states the limitation.

The tool adds the reviewer's ordinary provenance to the body and each comment;
do not put an attribution block in the authored text.

Ready for review
===============

After a successful cycle, apply the shared
[`readiness gate`](readiness.md) using current PR state, base currency, all
three CI sources, durable review evidence, review threads and blockers. A
direct run has no undertaking report. When `undertake` supplies issue context,
call `daily_driver_first_readiness({ issue, pr })` after its additional gate
holds and before readiness; do not attempt the ready write if that call fails.
If the PR is already ready, do not write.

For a draft PR that passes, run `gh pr ready <number>` from the repository
checkout. Re-read the PR state and head immediately before the write. If the
write fails, report the failure and leave the PR draft; revalidate all affected
evidence before any retry. This step does not stop `pr`'s base-maintenance
watch or merge the PR.

The wait
========

For new work use the [live PR responsibilities](../../pr/references/omp.md#live-pr-responsibilities)
route. A PR owner reuses the existing `review` and `ci` responsibilities.
A standalone review registers `review` alone under
`review-cycle:<host>/<owner>/<repo>#<number>:run:<uuid>` with authority
`observe` and plan `{next:"wait-review",due:Date.now()}`. It checks both
current-head CI and feedback. Use the same `rmb` request, inspection and
control formats as the PR owner. When the standalone assignment ends,
explicitly discharge its responsibility with
`{op:"discharge",revision,reason:"terminated"}`; never discharge borrowed
PR maintenance at review completion.

Do not pair this route with the legacy wait, service, journal, checkpoint
or reminder instructions below. Only Rust schedules checks and delivery.
A native result is a hint, not evidence of success or permission to act.
After a wake, apply the same three-source current-head verdict and review
gates. If a read is incomplete, report the gap; do not create another watch.
The following transport instructions apply only to managed or existing
legacy work.

For a PR transferred to the [opt-in active supervisor](../../pr/references/omp.md#opt-in-active-supervision),
that actor owns the single durable observation/delivery route. Do not start the
legacy CI service or owner fallback below alongside it. Handle a supervisor
delivery through `daily_driver_pr_supervise` first, use its fresh evidence as
the work input without a prerequisite GitHub inventory, and record a CI wait
as a `waitFor: {kind: "ci"}` continuation with its supporting evidence. Retain
the same three-source current-head verdict and independent-review
requirements; fingerprints in the evidence do not replace reading review
bodies. These transport operations do not establish readiness.

**A bounded service observes CI; a live owner handles its result.** Use named
Bash services for `gh pr checks --watch` and, where needed, `gh run watch`.
Keep the owner continuation from [`pr`'s route](../../pr/references/omp.md#the-owner-continuation)
throughout the wait. A review inside a PR owner's watch uses its `pr:` key and
`pr` state, never a second record. A standalone review registers one
`review-cycle:<host>/<owner>/<repo>#<pr>` key with workflow `review-cycle`
and initial delaySeconds 120. Normalize host and repository case; supply the
same structured fields and authority/hold safeguards as the PR route.
Before an ordinary pause, finish or handoff, apply its
[watched-turn reconciliation contract](../../pr/references/omp.md#the-owner-continuation)
to every unfinished review obligation. A borrowed review reconciles the
existing PR registration; a standalone review reconciles its own. A CI
service alone does not cover the owner's remaining review or readiness work.
Store exact compared observations including head, CI window and deadline, the
service names and next unmet action. Use `get` to recover state and checkpoint
only after current reads or permitted work. Retain 120 seconds while current-head
CI is pending or unregistered; otherwise apply the PR route's backoff.
For an unchanged reconciled wait, use the `observe` receipt and typed
`ci`, `review`, `feedback`, `merge`, or `human` condition in a fully covered
disposition through the PR route.
Include all CI-window deadlines. An unavailable observation or an ordinary
checkpoint retains the existing reconciliation path rather than quiet polling.
If replacing a legacy owner, first cancel its exact known trigger ID; on
failure retain it and report the failure without registering a second owner.
Unknown IDs are not silently migrated; unrelated reminders are untouched.

Capture the head SHA, a unique window identifier, and a UTC deadline fifteen
minutes ahead. Start a service without `async` or the Bash `timeout` parameter,
which service mode rejects:
Use a leading `cd "<task-worktree>" &&` with the absolute task-worktree
path shell-quoted in the command; this hoists the service into that directory.


```text
{
  "command": "cd \"<task-worktree>\" && printf 'ci-watch-started sha=<sha> window=<window> deadline=<utc>\\n'; exec timeout --signal=TERM --kill-after=5s <remaining>s gh pr checks --watch <pr> --repo <owner>/<repo>",
  "name": "ci-<pr>-<short-sha>-<window>",
  "ready": {"log": "ci-watch-started"}
}
```

The launch marker proves launch only, not registration or green CI. GNU
`timeout` bounds this observation window, sends TERM at its deadline, then KILL
after five seconds. Use strictly positive remaining seconds, never zero
(which disables the limit). Exit 124 means window expiration, not CI failure.
Other nonzero exits also prove no green verdict. Diagnose missing utilities
or an unavailable watch route rather than starting an unbounded shell job.

Before starting, inspect the recorded service with `read proc://<name>`.
Reuse a running watcher; starting a live name restarts it and resets its
bound. Inspect immediately after launch. If it has exited, read CI rather
than requesting persistence. Otherwise write `persist` to `proc://<name>/mode`
and read back `persist=true`. On mode failure or missing confirmation, stop
the running service and diagnose the failure. Do not call it durable or use
`detached` for a bounded CI watch.

Use `wait` with no arguments only when no other work remains. Caller-owned
service results also auto-deliver. A continuation, a service result, and `wait`'s
own safety-cap return are wakes, not verdicts. Inspect the existing service
and reread CI; do not launch a duplicate because a continuation fired.

The verdict
-----------

Read the head before each launch and after every watch, then read all three
sources for that exact SHA, every page:

| Source | Call |
| ------ | ---- |
| Check runs | `gh api --paginate --slurp /repos/{owner}/{repo}/commits/{sha}/check-runs` |
| Commit statuses | `gh api --paginate --slurp /repos/{owner}/{repo}/commits/{sha}/status` |
| Workflow runs | `gh api --paginate --slurp '/repos/{owner}/{repo}/actions/runs?head_sha={sha}&per_page=100'` |

`gh pr checks --watch` observes the rollup only. It can exit before workflow
jobs register. Its exit, even zero, never replaces these reads.

Do not filter workflow inventory by status. Keep a run only if `head_sha`
matches and `pull_requests` is empty or contains this PR. A branch name does
not establish identity. Count the current `run_attempt` only. A run is terminal
only when `status` is `completed` and `conclusion` is non-null. Queued,
requested, waiting, pending, in-progress, null, and unknown states remain
nonterminal. Terminal failure returns to `Fix, answer, resolve, push`; it is
not a reason to keep waiting for green.

A nonterminal workflow after the rollup watcher exits gets a run service
within the same window:

```text
{
  "command": "cd \"<task-worktree>\" && printf 'run-watch-started sha=<sha> window=<window> deadline=<utc> run=<run-id> attempt=<n>\\n'; exec timeout --signal=TERM --kill-after=5s <remaining>s gh run watch <run-id> --repo <owner>/<repo>",
  "name": "ci-<pr>-<short-sha>-<window>-run-<run-id>-<attempt>",
  "ready": {"log": "run-watch-started"}
}
```

Apply the same inspection, persistence, and cleanup rules. No `--fail-fast`,
unmanaged shell job, or shell `sleep`. Fine-grained tokens cannot use
`gh run watch`; diagnose that route limit and use the managed owner continuation
for fresh inventory reads where authorized reads still work. A watch without
`--exit-status` can return zero for a failed run; read the verdict.

Renew the window, retain ownership
----------------------------------

The deadline is absolute **within a window**, not forever for that head.
Record it in the service marker and reuse its remainder across all watches
in that window, including after a resume. At expiration:

1. Read the head, service status, and all three CI sources.
2. If current-head work remains nonterminal, end any old window services,
   record a new window identifier and fifteen-minute deadline, and continue
   with a new bounded watch. Do this without another user prompt. Keep the
   existing owner continuation; do not duplicate it or report a human blocker.
3. If the head moved, stop old-head services and discard their verdict.
   Reobserve the new head before starting its window.
4. If inventory is terminal and no known registration gap remains, continue
   failure diagnosis or the readiness gate. Review need not wait for this.
   Stop obsolete CI services. A standalone review submits a terminal
   disposition only after its remaining obligations are terminal; an ongoing PR
   owner retains its common record.

A missing window record is not permission to reset a live watcher. Inspect
the process, preserve its bound, and recover its log where possible. After
the old service ends, fresh head and inventory reads can establish a new
window. Never infer green or abandon ownership because the record is missing.

Zero check runs, no statuses, and no matching workflow runs are initially
unknown, not green. A successful subset with a known missing check is
incomplete too. Do not repeatedly relaunch an empty rollup watcher. Keep the
managed continuation and reobserve registration on its next wake while an
applicable check may still register.

For an empty inventory, establish absence using complete current evidence:

- Read the PR's base and head SHA, event and changed paths, including all
  pages. Read the repository's workflow inventory and the workflow definitions
  applicable to that event and revision; evaluate branch, path and other
  trigger filters. Include external check providers and any other configured
  sources, not only GitHub Actions.
- Read the base branch's applicable protection and rulesets, including inherited
  rules, and their required check contexts and sources. Confirm that the reads
  establish the absence of applicable requirements; an ambiguous not-found,
  permission error or incomplete ruleset inventory does not do so.
- Reconcile these sources with all three current-head inventories above. If no
  workflow, external provider or required check applies and no matching run is
  pending or failed, record **no applicable CI**, the head, and the evidence
  used. This satisfies the CI evidence path without calling unrun checks
  passed. Re-read after a head or relevant configuration change.

If an expected check can still register, keep the verdict pending; a missing
required check is not a pass. Diagnose a persistent gap from configuration and
workflow evidence; elapsed time alone proves neither absence nor failure. A
denied, malformed, truncated or failed read leaves the verdict unknown.
Report a genuine missing capability or external prerequisite with its evidence
and resume path; do not label a timeout as one.

Process durability is not session resumption
--------------------------------------------

The common structured owner continuation is separate from the persistent CI
service and detached currency service. Retain it during CI waits; on a wake,
inspect before renewing any service. Its state records the PR, branch,
window/service identities, next unfinished action, authority references and
holds. A service result that actually reconciles the watch is checkpointed;
an unrelated user question alone does not postpone the fallback. An unchanged
look has no chat reply, toast, repeated status comment or "still watching"
message. Answer direct user questions first; report meaningful progress,
changed required human contributions and whole-operation completion concisely.
Once CI is terminal, a stale CI wake reads current state and continues the
current phase, not a new old-head wait.

Runtime timers stop on session shutdown; the same session can restore saved
deadlines on resume, but no agent monitors across shutdown. A service can
outlive shutdown but cannot launch or resume an agent. A live idle or parked
owner retains its continuation. If registration or checkpoint fails, diagnose
and keep supervising through service completion while possible; report the
exact continuation gap.

On an owner turn, inspect the maintenance service and take `pr`'s pinned
base/head currency checkpoint before assessing readiness. Only proven stale
ancestry admits an update; unknown evidence and merge-state labels do not.
Do not wait for current-head CI; assess the resulting head after an update.
Resolve mechanical conflicts and service failures under the existing
undertaking rules; ask only for a genuine semantic decision or missing external
prerequisite. Merge, close and user stop end the matching PR continuation;
implementation completion does not. Before recovering a stopped continuation,
inspect the service, reconcile the exact open PR and owner/issue identity, and
check applicable user stops and scoped holds. Recover only an exact
same-owner/issue/PR predecessor with independently recorded internal
retirement, using the PR route's `daily_driver_watch({action: "recover",
key: <prior key>})`. Never infer legacy stop causes; explicit stops,
cancellation, terminal cleanup, transfer retirement, conflicting ownership
and damaged evidence are not recoverable through this route. If recovery is
unsafe or unavailable, report the exact gap and continue other independently
permitted work. A stale wake cannot clear a hold or recover itself. Only a later
explicitly authorized workflow may create a fresh run after an explicit stop.



Review history, publication, and threads
========================================

Read the history needed under `SKILL.md`: new reviews and replies, open
findings, and relevant prior decisions, using the previous checkpoint or
links. The calls below support reconstruction when incremental state is
missing, including after a resume, or when a dispute requires it. Paginate
needed results to completion. A GraphQL `PullRequest.reviewThreads` query
provides `id`, `isResolved`, `isOutdated`, comments, replies, revisions, paths,
lines, and bodies. A REST comments page does not supply the `PRRT_…` node ID
needed to resolve a thread.

After review, check current-head content and any inline anchors. The default
Omp delegate posts through `daily_driver_post_review`, so the owner reads that
review rather than republishing it. Preserve the reviewed revision if the head
moved, and obtain applicable new review for behavioral changes. Check the
existing record before dispatching so a resumed run does not duplicate
findings.

The review body and its inline comments are the durable record. The
implementor replies verdict-first on each finding thread, resolves it, and
links a cross-cutting disposition to the review. GitHub validates paths,
sides, lines, and ranges; the tool does not parse the diff or rewrite anchors.
Never invent an anchor.

For an unrelated write that records someone else's result, supply the three
`reviewer*` arguments described in `Delegated reviewer posting and
attribution`. Do not use them for the default delegated review, whose author
posts it.

| Operation | Call |
| --------- | ---- |
| Read reviews | `gh api --paginate /repos/{owner}/{repo}/pulls/{n}/reviews` |
| Read threads | paginated `gh api graphql` query of `PullRequest.reviewThreads` |
| Post review (reviewer child) | `daily_driver_post_review({ pr, commitId, body, comments })` |
| Reply on a thread | `daily_driver_gh_write({ args: ["api", "-X", "POST", "/repos/{owner}/{repo}/pulls/{n}/comments/{comment_id}/replies", "--input", "reply.json"] })` |
| Resolve a thread | `gh api graphql` with the `resolveReviewThread` mutation |

The identifier trap `SKILL.md` states applies to reply and resolve: the
mutation takes the thread's `PRRT_…` node ID, while reply takes the comment's
numeric ID. Keep returned review or comment links with the covered revision
and dispositions so later rounds can find the evidence without republishing
it. The wrapper adds and deduplicates ordinary provenance for reply bodies; do
not add a new block to `reply.json`.
