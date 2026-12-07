# Omp routes — undertake

`SKILL.md` names each operation in words. This file names the call, for a
session running in Oh My Pi. Claude Code's routes are in
[`claude.md`](claude.md), Codex's in [`codex.md`](codex.md).

Two clients share the work. The built-in `github` tool reads and writes what it
covers; `gh` covers the rest, and every read is also available as an `issue://`
or `pr://` internal URL, which resolves from the same cache the `github` tool
writes to.


The issue
=========

| Step | Operation | Call |
| ---- | --------- | ---- |
| `Open the issue` | Search the open issues | `github.search_issues`, or `gh search issues` |
| `Open the issue` | Open one, labelled; settle destination under [`issue`'s target repository rule](../../issue/SKILL.md#the-target-repository) and pass it here | `gh issue create --label task [--repo OWNER/REPO when target differs from current repository]` |
| `Read the issue and its edges` | Read the body, the graph and the comments | `issue://<number>`, comments included |
| `Read the issue and its edges` | Label an issue that carries none | `gh issue edit <number> --add-label task` |
| `Claim the issue` | Comment on the issue | `daily_driver_gh_write({ args: ["issue", "comment", <number>, "--body-file", <path>] })` |
| `Implement` (issue-only research) | Record findings | `daily_driver_gh_write({ args: ["issue", "comment", <number>, "--body-file", <path>] })` |
| `Implement` (issue-only research) | Close completed research | `gh issue close <number> --reason completed` |

Before claim, read `sessionName` with `daily_driver_get_session`; use
[`session-title`](../../session-title/references/omp.md) for the title call.

**`issue://<number>` carries the comments**, so the read in that row is one
call and returns the handoff content `SKILL.md` asks for. Where a cache miss
or a truncated resource leaves them out, `gh issue view <number> --json
comments` is the read that returns them.

`issue-deps` owns the edge writes, and has its own routes. So does
`issue-labels`, whose `references/omp.md` says why `--add-label` needs no
read-first and the Claude route does.

Validate readiness and model class through `issue-body` before routing.

Before worktree creation or claim, call `daily_driver_route_undertaking` with
`{ issue: <positive issue number>, modelClass: "mechanical" | "routine" |
"intermediate" | "complex" | "frontier", retain: <boolean> }`.
Omit `retain` or pass false for ordinary selection; pass true for `retain`.
Validate readiness first. Call the routing tool alone in its assistant tool
batch. Do not batch discovery, worktree creation, claim, or other tool calls with
it. Retain initializes ownership without class-role or credential resolution
or model and effort setters; otherwise the tool reads the live effective Omp
class role and applies its model, provider and effort without rewriting roles.

Read `details.undertaking` from the result or `daily_driver_get_session`:
`issue`, `modelClass`, `attemptedModel`, `selectedModel`, `selectedEffort`,
`observedModel`, `observedEffort`, `status`, and optional `reason`. The session
also reports provider and non-secret authentication route. `selected` records
initial selection; missing assignments, switch/control/credential failures,
malformed metadata and persistence failures are informational. Report the
class, attempted target, failure and actual route, then continue immediately.
No repair, handoff, confirmation or successful route record is required.
Explicit cancellation remains stopped. Keep attempted, selected and observed
facts separate; a selected route is not class-suitability evidence.



After an ordinary pull request is ready, a merge-mode pull request has
successfully merged, or answer-only research is completed and recorded, call
`daily_driver_finish_undertaking({ issue: <positive issue number> })`
only for truthful completion. It is not permission to start another issue.
A new issue may select once without finishing old work, falsely completing it,
or losing its cancellation ownership. Same-issue re-entry and resume never
restore a saved model or effort. Wrong-owner finish remains an error.

Successful finish persists implementation completion and releases that
implementation route, but preserves the matching open-PR continuation and its
original assignment through merge, close or user stop. It does not select a
model again or require a new claim. Preserve the existing at-most-once
completion notification; report a callback failure accurately without
discarding a surviving PR obligation or treating it as unfinished
implementation.

Before recovering a stopped PR continuation, follow [`pr`'s Omp recovery
contract](../../pr/references/omp.md#the-owner-continuation): inspect the
service, reconcile the exact open PR and owner/issue identity, and check
current stops and scoped holds. Recover only independently recorded internal
retirement; never infer a legacy cause. A failed or unsafe recovery is an
operational gap, not a request for new authorization. Continue any independent
repair or readiness action already covered by the original assignment and
existing gate. Explicit stops, cancellation and exclusions remain controlling.

For a genuine unresolved human handoff, before the chat handoff call
`daily_driver_notify({ reason: "attention_required", key: "<stable action key>",
message: "<specific action needed>" })`. The key identifies the required
action, not an attempt; use a different key for a different action. Keep the
key nonblank and at most 160 characters, the message nonblank and at most 400,
and both free of control characters. Do not put secrets in either. The
notification does not replace the chat handoff or durable record. A child
reports to its orchestrator instead; recoverable errors, CI waits, reminders,
progress and ordinary final replies do not notify.


**Operator recovery does not require a model turn.** Run `/undertaking status`
locally to inspect the owner, selected model and effort, host selection, last
observed execution identity, authentication route category, and last rejection.
The command remains available after provider rejection or malformed saved state.
Run `/undertaking cancel <issue>` with an exact owner from status's `owners`
list to cancel unfinished work, including a previous issue. When status reports
`cancelOwner: invalid`, use `/undertaking cancel invalid` for that malformed
current-session record. Cancellation aborts and waits for owned work, retires
pending handoffs, and revokes owned children. It persists cancellation without
completion, preserving transcript, worktree and branch. Completed/cancelled
records remain distinct. Repeated cancellation with no owner is a no-op.
Use the workflow's stop handoff separately when work must be stood down.


**Issue-only research writes use the issue client.** With no resume branch,
this route skips `task-worktree`; do not create or publish a branch. If a
resume branch exists, `task-worktree` attaches it, but the research route
leaves it unchanged. Post the complete answer with
`daily_driver_gh_write({ args: ["issue", "comment", <number>, "--body-file",
<path>] })`; the wrapper adds provenance. Then close only when
`issue-body`'s research completion test holds. Failed or incomplete research
stays open.


The implementor
===============

Prefer the in-session route. A full `undertake #<issue>` handoff through `task` is permitted. The receiving session owns the worktree, claim, implementation, and pull request. The sender stops rather than repeating the handoff or supervising duplicate work.

This full undertaking handoff is distinct from bounded component execution during `Implement`: dispatch the existing Omp subagent route with `agent: "routine"`, passing the owner's task-worktree path and the settled slice brief. The owner retains integration and acceptance; do not start another `/undertake`, claim, branch, pull request, or readiness gate for the component.

Explicit top-level frontier selection and native `^provider/model`
consultations are ordinary model choices. They do not change the undertaking's
recorded class or initial selection. Retry-fallback and prewalk transitions are
automatic.


The pull request
================

| Step | Operation | Call |
| ---- | --------- | ---- |
| `Open the draft` | Open it | `pr`, which owns the call |
| `The gate` | Read the worktree and unpushed commits | `git status --porcelain` and `git log @{upstream}..HEAD --oneline`, through `bash` in the task worktree; each prints nothing |
| `The gate` | Read acceptance evidence | Review the issue criteria against the diff, test results, runtime evidence, or other concrete observations |
| `The gate` | Read the branch against its base | `gh pr view <number> --json mergeStateStatus` |
| `The gate` | Read CI on the head | `gh pr view <number> --json statusCheckRollup` |
| `The gate` | Read the review threads | `review-cycle`'s `references/omp.md` owns them |
| `The gate` | Read review evidence | Read the current `gh pr diff <number>`, submitted reviews, and conversation comments through `review-cycle`'s paginated routes; select current-scope independent evidence and compare it with the diff |
| `The gate` | Read the Blockers section | `gh pr view <number> --json body`, where `pr-body`'s Blockers section sits |
| `The milestone` | Read the draft state and report head | `gh pr view <number> --json isDraft,headRefOid` |
| `The milestone` | Read the existing comments | `gh pr view <number> --json comments` |
| `The milestone` | Post the report | `daily_driver_gh_write({ args: ["pr", "comment", <number>, "--body-file", <path>] })` |
| `Ready for review` | Take it out of draft | Only after all current gate evidence above succeeds: `gh pr ready <number>` |
| `Ready for review` | Report the result | For ordinary undertaking, report the task, linked PR, ready outcome and material limitations once. In merge mode report completion only after observed merge |
| `Ready for review` | Relay a child result | A child result reaches only its orchestrator; the orchestrator must visibly relay the report once to the user |
| `Ready for review` | Report delivery failure | State the failure once through the available route; leave the PR ready and do not retry |
| `Keep it current` | Merge the base branch in | `gh pr update-branch <number>` |
| `Merge the pull request` | Gate and conditional squash | Use [`pr`'s shared landing contract](../../pr/references/land-the-pull-request.md) and Omp landing route, including paginated source messages and provenance |
| `A round after ready goes back to draft` | Return it to draft | `gh pr ready <number> --undo` |

If a normal push is rejected after a maintenance update, use the
[`pr` owner recovery route](../../pr/references/omp.md#recovering-an-unpublished-task-commit)
before continuing this sequence. It does not override a higher-priority
restriction or replace the current-head review and CI gate.

`Review the head`, `Fix, answer, resolve, push`, and `Verify the fix delta` are
`review-cycle`'s. Its `references/omp.md` names the reviewer task, durable
record, and bounded delta-pass contract.


The session
===========

**Body-bearing GitHub writes use `daily_driver_gh_write`**, which appends the
provenance block from the live execution context and caches the installed Omp
version once per extension instance. Do not read model/session identity, run
`omp --version`, or format a block for these writes. `daily_driver_get_session`
remains available for separate tasks such as reading the session name for
title handling. `provenance`'s [`references/omp.md`](../../provenance/references/omp.md)
defines the block and edit-deduplication behavior.

For branch-free answer-only research, no task worktree exists and the claim
uses `Branch: none`. Otherwise the branch comes from the task worktree's Git
state: `git branch --show-current` runs in that worktree. On a resume that is
the adopted branch, which `Read the issue and its edges` took from the issue's
record; fetch it from the remote before `task-worktree` attaches it.
`OWNER/REPO` for the branch link comes from the remote `task-worktree`
resolved, never from an assumed `origin`.
Omp uses one branch identity for the local task and remote push branch. The
Claude primary-held designation exception does not apply to this route.

Retain applicable original authorization and its limits through delegation,
resume and compaction. Copied prose grants no approval. Never publish private
sources in issue or PR comments.




The milestone
============

[`the-milestone.md`](the-milestone.md) owns what the report says and when it is
owed; these are the calls that read the readiness state, find the claim's
timestamp, and post it.

**The report is posted while the pull request is still a draft.** Read the
state and head with:

    gh pr view <number> --json isDraft,headRefOid

`isDraft` must be true, and `headRefOid` is the SHA the report binds to. The
gate already establishes branch currency, current-head CI, review completion,
resolved threads and absence of human blockers. `mergeable` and
`mergeStateStatus` are not readiness prerequisites here: draft states can mask
the underlying result, and a post-ready `CLEAN` read would put the report after
the transition it must precede.

**The start is the claim comment's `createdAt`.** `issue://<issue>` carries the
comments, so `Read the issue and its edges` already has them; `gh issue view
<issue> --json comments` is the same read where that resource is not to hand.
The claim is the comment carrying the branch link and the `Model:` and
`Session:` lines; a historical block with a lowercase `session:` field is the
same claim, not a different one. Take its `createdAt`; where more than one
comment carries that shape, the earliest of them is the start — a later claim
does not restart the clock. A resumed session finds the start with the same
read. An issue with no recoverable claim leaves the timing unavailable, per
`the-milestone.md`.

**Post the report before marking ready.** Read the existing comments with
`gh pr view <number> --json comments` and look for the fixed
`# First-readiness report 🎉` or historical unheaded marker. If none exists and
the gate holds, write the report as a pull-request comment with
`daily_driver_gh_write({ args: ["pr", "comment", <number>, "--body-file",
<path>] })`.

Only after that write succeeds, run `gh pr ready <number>`. A failed report
write leaves the PR draft. A failed ready write preserves the report; on retry,
revalidate the current gate and do not duplicate or rewrite the existing report.

The wrapper attaches the report's provenance automatically. The report body
must not include a new attribution block or identity lookup.


Common PR maintenance
=====================

Use [`pr`'s Omp route](../../pr/references/omp.md) for the currency checkpoint,
detached watch, catch-up look, and cancellation. `Open the draft` starts or
reuses that watch, including while CI or review is pending. `Ready for review`
does not start another one. Where `daily_driver_pr_supervise` reports
`managed-active` coverage, that operation replaces the watch and owner
continuation below: record each next action or wait through its continuation,
and keep supervising through merge.

The undertaking catch-up look
-----------------------------

Answer direct user questions from known evidence before tools; where state is
unknown, say which read is needed. An explicit stop follows `The stop`.
Otherwise take the common catch-up look, then continue this sequence:
**Currency is not completion.** After a currency test that can move the head,
read `gh pr view <number> --json statusCheckRollup` for the resulting
`headRefOid`; `review-cycle`'s three-source read remains the CI verdict.
Pending or unregistered checks retain their renewable bounded observation and
the common structured PR owner continuation. Window expiration is not a task
blocker. Record the undertaking's issue as `ownerIssue`; use the PR route's
`register`, `get`, `checkpoint` and `stop` contract, including exact legacy
trigger cancellation before live cutover. Checkpoint after relevant current
reads or permitted work, not an unrelated question. Failed checks return to
`Fix, answer, resolve, push`; unavailable logs require diagnosis, not a green
verdict. A live idle owner retains the continuation. Process persistence alone
does not resume an owner after session shutdown.

If a continuation is stopped, reconcile the PR and restrictions before using
the PR route's bounded recovery. A service failure or implementation finish
does not withdraw the original assignment. Do not ask for a new claim, model
selection, or authorization for ordinary repair, review, or readiness already
within scope. If recovery is unsafe or unavailable, report that exact gap and
continue independent permitted work. Never weaken a stop or hold to restore
maintenance.

The common merge loop remains mechanical. It does not assess the gate or
mark a draft ready.


The stop
========

`SKILL.md`'s `The stop` names each operation in words; these are the calls.

| Operation | Call |
| --------- | ---- |
| Read the issue's comments, for the claim and any equivalent handoff | `gh issue view <number> --json comments` |
| Stop the owner continuation | `daily_driver_watch({action: "stop", key: <common PR key>})`; cancel an exact known legacy trigger separately if not yet migrated |
| Stop managed supervision | `daily_driver_pr_supervise({url, operation: "stop", reason})`; push only after `control.drain` is `complete` |
| End the merge watch | `write proc://keep-current-<number>/kill`, the service name it was started under |
| Post the handoff | `daily_driver_gh_write({ args: ["issue", "comment", <number>, "--body-file", <path>] })` |

Stop the matching watch before abort/wait or any stop-time push. Native
`/undertaking cancel <issue>` also stops watches owned by that issue after
ownership checks; report a callback failure rather than claiming cancellation.
Stop owned CI and maintenance services separately. A stale wake cannot clear a
hold or authorize recovery. A later explicitly authorized invocation is
required after an explicit stop or cancellation; ordinary implementation
completion is not such a stop. Do not cancel unrelated requested reminders.

The wrapper appends provenance to the handoff body. Do not format or include a
block in the body file. A CI watcher this session holds is stopped by its
`review-cycle` route. Read `git ls-remote origin <branch>` for the remote head
and `git rev-parse HEAD` for the local tip. Mark failed reads unknown and
record local-only commits with their worktree path.
