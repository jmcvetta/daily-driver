# Omp routes — review-cycle

`SKILL.md` names each operation in words. This file names the call, for a
session running in Oh My Pi. Claude Code's routes are in
[`claude.md`](claude.md), Codex's in [`codex.md`](codex.md).


The review surface
==================

The **`reviewer`** task agent, dispatched through the `task` tool, is the
default review surface: a code-review specialist taking the pull request brief
and reading the diff through `pr://`. An explicit operator selection overrides
this default for its stated scope.

**It takes no effort argument.** Use Omp's effective task-agent model and
reasoning depth or effort for `reviewer`, read from the task tool's agent
listing when it reports them. Do not substitute a hard-coded model, a sample
overlay, or the owner's model. The round does not set a level by hand or
change persistent configuration. An operator may supply a reviewer override at
Omp startup or explicitly select an independent method for the pass.

**The delegated reviewer posts its own review.** Give it relevant history,
the reviewed revision, current head, and shared checklist from
`review-record.md`. Its brief is the complete contract; tell it not to load
`review-cycle`. Record the review method, configured model, reasoning depth,
and actual depth controls, using `unreported` for unavailable values. Before
returning, it calls `daily_driver_post_review` with the reviewed `commitId`, a
body recording verdict, scope, method/model/depth, assessed areas, ruled-out
areas and coverage limits, and one inline `comments` entry per line-specific
finding. A clean review has the body and no comments. It must not edit files,
run checks, answer findings, or resolve threads.

`daily_driver_post_review` fixes the event to `COMMENT`, rejects a moved head,
and returns `{reviewId, htmlUrl, commitId}`. A full review with no current
review URL is incomplete. On uncertain submission, read existing reviews
before retrying. Verify that a returned review still covers the current head
before fixes. Existing credible independent human or agent review can supply
the evidence without another dispatch.

### Delegated reviewer posting and attribution

The reviewer child's own session writes the review, so the tool adds that
child's ordinary provenance to its body and every inline comment. Do not pass
`reviewerModel`, `reviewerProvider`, or `reviewerSession` for this route. For
unrelated callers recording another person's result, use observed model,
provider, and session, with `unreported` for unavailable fields. Do not infer
identity from the configured role, another review pass, or the publishing
owner. Link existing published results without rewriting them.

Dispatch deadline and incomplete results
----------------------------------------

Bound each new Omp full-review or fix-delta dispatch to one absolute deadline
fifteen minutes after launch. The bound covers analysis, publication, and any
submission retry; it is not a CI deadline and never renews. Retain the exact
job/process ID, reviewed SHA, and deadline. For a default `task` dispatch,
retain its job ID and arm a one-shot `daily_driver_schedule` wake for the
remaining interval. The shipped tool rejects `prUrl` because PR reminders are
retired; put the exact PR URL, invocation identity, job ID and reviewed SHA in
the reminder message, and retain its returned trigger ID. At expiry, observed
head movement, or operator supersession, stop that job with
`write proc://<job-id>/kill`; cancel its exact trigger after completion or
cancellation. If arming fails, stop the new task and report the bound gap.
An already-delivered deadline wake acts only when its trigger ID, dispatch ID,
reviewed SHA, and active invocation match the current reviewer. Ignore stale,
cancelled, or superseded wakes. This deadline is not a second PR wait or CI
watch and is not a process-enforced hard kill.

A selected process method needs an existing whole-process timeout, including
termination grace, and a supported stop handle. For OCR, `--timeout` bounds
subtasks only. If a route cannot be bounded and stopped, report the gap rather
than starting unbounded work or silently falling back. On result or deadline,
verify timely completion and current-head coverage. Timeout, partial coverage,
head movement, or supersession is incomplete; do not accept late output as a
clean review. Stop an obsolete job before replacement and confirm termination.
If stop cannot be confirmed, report the gap and do not launch a replacement.
Do not change when a full review or fix-delta pass is required.

Operator-selected review method
-------------------------------

Honor the operator's selected independent method for its stated scope,
including a switch from a running review. Stop the superseded invocation first.
Do not silently fall back, install a replacement framework, or change
persistent reviewer configuration. The default method's prerequisites do not
apply to another selected method.

Give an invoked reviewer the pull request, actual base branch, reviewed and
current revisions, relevant history and dispositions, and applicable issue or
specification requirements. Include the shared checklist from
`review-record.md`; require concrete correctness defects and unmet requirements,
not style. For a full review, inspect the complete three-dot pull-request diff,
affected callers, and relevant tests. For fix-delta, use the bounded scope
below. The reviewer must not edit files or run project checks; the author owns
CI. Record assessed areas, ruled-out areas, coverage limits, and concrete
findings with valid diff anchors where available. Failed or partial work is not
clean.

For an operator-selected OCR pass only, record requested `--effort` (review
rounds), separately configured model reasoning effort, and model. Require
`manifest.terminal_state == "complete"` and completed requested scope. An
absent/incomplete manifest, skipped in-scope coverage, reported truncation, or
an observed individual completion at or above 16,384 tokens makes the pass
incomplete. Unknown telemetry stays `unreported`. Do not add OCR as a default,
dependency, or readiness gate. Use the selected surface's publication and link
an existing result instead of duplicating it.

Fix-delta verification
======================

When a new pass is needed, dispatch one `reviewer` task agent unless the
operator selected another independent method. Existing credible independent
review of the delta can also satisfy the pass. Give the reviewer the pull
request, base branch, prior reviewed revision, current revision, original
findings and dispositions, and shared checklist. Its brief is complete; it
must not load `review-cycle`. Require comparison of relevant PR content at
those revisions, excluding base-only changes, inspection of affected callers,
and a report on whether each implemented finding is solved and on concrete
delta regressions. Do not request a full-PR audit or style improvements.

The default delegate posts at the new head through
`daily_driver_post_review`, recording reviewed revision, method/model/depth,
assessed and ruled-out areas, each finding's resolution, regressions and
coverage limits in its body; anchored defects go inline. A clean pass has a
body and no comments. No current review URL means incomplete. Preserve enough
history to recognize repeated unresolved defects and failed approaches. The
author must not invent the reviewer's verdict. An operator-selected method
uses its own publication rules and states any limitation.

Ready for review
===============

Apply the shared [`readiness gate`](readiness.md) using current PR state, base
currency, all three CI sources, durable review evidence, review threads, and
blockers. A direct run has no undertaking report. When `undertake` supplies
issue context, call `daily_driver_first_readiness({ issue, pr })` after its
additional gate holds and before readiness; do not attempt the ready write if
that call fails. If the PR is already ready, do not write.

For a passing draft, run `gh pr ready <number>` from the repository checkout.
Re-read PR state and head immediately before the write. If it fails, report the
failure and leave the PR draft; revalidate affected evidence before retrying.
This does not stop PR maintenance or merge the PR.

The wait
========

For a PR owner's review, use its existing Remembrancer `review` responsibility;
never register a second obligation for borrowed review work. A standalone
review registers one `review` responsibility under
`review-cycle:<host>/<owner>/<repo>#<pr>:run:<uuid>` with authority `observe`
and plan `{next:"wait-review",due:Date.now()}`.
Preserve the exact run key when resuming. On a wake, inspect the same run's
`review` responsibility and, for a PR owner, its existing `ci` responsibility
with `command:{op:"inspect"}` and their current revisions. Then inspect
current-head CI and feedback; a native result is a hint, not evidence of
success or permission to act.

Remembrancer is the only scheduler for PR and review waits. Do not start a CI
service, journal, owner continuation, timer, supervisor, or fallback watcher.
If registration, storage, an examination, or native timer coverage is
unavailable, report the gap and do not substitute another scheduler. Preserve
the current-head three-source CI verdict and independent-review requirements.

When the standalone review ends, discharge only its own `review`
responsibility with the inspected revision and reason `terminated`. Never
discharge borrowed PR maintenance at review completion. A stop fences the run;
resume does not restart it. A later explicitly authorized run uses a new UUID.
Omp shutdown ends polling; resumption reconciles overdue obligations once. Do
not cancel unrelated reminders.
Current-head evidence operations
--------------------------------

Read all pages for the exact current PR head before assessing CI. A native
result is a hint only; it never replaces these reads.

| Evidence | Omp operation |
| --- | --- |
| Check runs | `gh api --paginate --slurp /repos/{owner}/{repo}/commits/{sha}/check-runs` |
| Commit statuses | `gh api --paginate --slurp /repos/{owner}/{repo}/commits/{sha}/status` |
| Workflow runs | `gh api --paginate --slurp '/repos/{owner}/{repo}/actions/runs?head_sha={sha}&per_page=100'` |
| Reviews | `gh api --paginate /repos/{owner}/{repo}/pulls/{number}/reviews` |
| Issue comments | `gh api --paginate /repos/{owner}/{repo}/issues/{number}/comments` |
| Review threads | Paginated `gh api graphql` query of `PullRequest.reviewThreads`; include each thread's `id`, `isResolved`, `isOutdated`, path, line, and comments/replies. Follow cursors to completion for both the thread and comments connections. |

Match workflow runs by the exact `head_sha`. Include runs whose `pull_requests`
list is empty (for example, branch-push workflows) and runs whose non-empty
list contains this PR; exclude a non-empty list that identifies only other
PRs. Assess only the current `run_attempt`. An empty source is unknown until
the applicable
workflow and required-check inventory establishes that no results are due.
A terminal failing check returns to `Fix, answer, resolve, push`.

Review replies and resolution
-----------------------------

Reply to a finding with the numeric comment ID from its `discussion_r...` URL:

`daily_driver_gh_write({args:["api","-X","POST","/repos/{owner}/{repo}/pulls/{number}/comments/{comment_id}/replies","--input","reply.json"]})`

Resolve the exact GraphQL review-thread node ID, not the numeric comment ID:

`gh api graphql -f query='mutation($threadId:ID!){resolveReviewThread(input:{threadId:$threadId}){thread{id isResolved}}}' -f threadId=<PRRT_node_id>`

The reply records the verdict first, then the concise disposition. Resolve only
after the reply succeeds and the fix or reason is durable. If the reply result
is uncertain, inspect comments before retrying; do not duplicate a reply.

When the standalone review ends, discharge only its own `review`
responsibility with the inspected revision and reason `terminated`. Never
discharge borrowed PR maintenance at review completion. A stop fences the run;
resume does not restart it. A later explicitly authorized run uses a new UUID.
Omp shutdown ends polling; resumption reconciles overdue obligations once. Do
not cancel unrelated reminders.
