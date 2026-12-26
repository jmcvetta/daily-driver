# Omp routes — embark

`SKILL.md` names each operation in words. This file names the call, for a
session running in Oh My Pi. Claude Code's routes are in
[`claude.md`](claude.md); [`codex.md`](codex.md) carries the same fallback as
this one.

**Omp has no session-opening client, so the web route has no calls here.** The
wave goes out through the harness-local subagent fallback `SKILL.md`'s
`Open the sessions` states, and the tables below are that fallback resolved to
Omp's surfaces. The absence of a session-opening client means the agent-driven
wave needs an owner turn; it does not mean supervised processes cannot survive
a client exit. The fallback exists for session work, not process supervision.

For an explicit Omp embark command, read the requested issue before dispatch:
use the single-issue `issue://` read, or `gh issue view <number> --repo
<owner>/<repo> --json number,title,url,labels`. Preserve any explicitly
supplied repository. The successful result supplies the title, number, URL and
labels. If it confirms an epic or discovery, set the orchestrator title in the
[`session-title` epic form](../../session-title/SKILL.md) before dispatch or
claims. Read-only research and diagnostics remain available while identity or
title recovery is pending; they do not release the barrier. A free-form
request without an explicit command does not activate this barrier.

Only interactive or RPC user input activates or supersedes this barrier.
Plain `embark`, `/embark`, and `/skill:embark` commands each start a fresh
identity check, including a repeated command for the same issue. Timer
reminders, background results, and extension-origin input retain the current
state even when their text starts with `Embark #<number>`. Provider-turn
preparation is not a new user command.

Recovering the startup barrier
=============================

While identity or title recovery is pending, dispatch and issue claims remain
blocked. Independent research, diagnostics, and other work remain subject to
their ordinary guards. Reporting a defect does not satisfy the title barrier;
use the normal attributed reporting routes. After the authoritative issue
read, set the title using [`session-title`](../../session-title/references/omp.md).


The wave
========

| Step | Operation | Call |
| ---- | --------- | ---- |
| `Read the epic` | Read its identity before dispatch | `read issue://<number>` or the structured `gh issue view` form above |
| `Take the wave` | Read each eligible child's body and claim | `issue://<number>`, comments included |
| `Open the sessions` | Dispatch one implementor per eligible child, concurrently | `task`, one item per child issue in a single batch |
| `Open the sessions` | Name the implementor | the item's `name`, in `session-title`'s form |
| `Post the muster roll` | Comment on the epic | `daily_driver_gh_write({ args: ["issue", "comment", <number>, "--body-file", <path>] })` |

The wrapper appends and deduplicates provenance for the comment; submit it
without a new attribution block.


The dispatch is one batch, never one call per child: the items run
concurrently, and an item that fails to launch is reported in its own result
while the rest of the batch sails — the one-ship rule `SKILL.md` states,
delivered by the surface itself. The batch carries a shared `context` beside
its items, because the surface requires one, and it holds only what every
implementor needs: the repository, the base branch, and the fallback protocol
of `Open the sessions`. Issue scope stays in the issue; a summary of it in the
context is the second copy `SKILL.md` forbids.



The route an implementor runs
=============================

The `task` surface selects an `agent`, not a model. Select
the agent named for the required class (`mechanical`, `routine`,
`intermediate`, `complex`, or `frontier`); each item sets only `agent`, with
no per-item model argument. The implementor attempts its effective Omp class
role once; a missing or failed selection explains and continues, not admission.
Apply
[`issue-body`'s required-class policy](../../issue-body/references/omp.md#the-required-class).
`task.agentModelOverrides[agentName]` takes precedence over discovered agent
frontmatter, including tagged-role assignments such as `@routine` or
`@frontier`. Reviewer and scout specialization and host helper inference are
independent.

Record the required class, selected agent/effective route, and observed
execution model separately. Use `unreported` when execution identity is
unavailable; record an observed different model or fallback. `sonic` is a
bundled agent, not a model role.


Asking for help
===============

**The messaging is the orchestrator's own agent messaging.** A subagent
inherits the orchestrator's identity on it, and a question it sends arrives as
steering; the orchestrator answers the same way. The advisor of
`Open the sessions` is the orchestrator itself by default. A shared strong
advisor is one further subagent dispatched once for the wave, addressed by the
identifier its dispatch returned — one advisor for the wave, never one per
task.


The watch
=========

| Step | Operation | Call |
| ---- | --------- | ---- |
| `Watch the wave` | Read subagent job state | The job IDs returned by `task`: `read proc://<job-id>` for status and `write proc://<job-id>/kill` to cancel |
| `Watch the wave` | Receive subagent results | `wait` with no arguments when blocked; results also auto-deliver |
| `Watch the wave` | Preserve a pull request CI watch | `review-cycle`'s persistent named Bash service |
| `Watch the wave` | Find a pull request for an issue when one exists | `issue://<number>` — `closed_by_pull_requests` |
| `Watch the wave` | Read a child issue's body and comments | `issue://<number>` |
| `Land the pull request` | Read and conditionally merge the gated PR | `pr`'s shared [landing contract](../../pr/references/land-the-pull-request.md#harness-routes) |
| `Close the epic` | Comment with the landed pull requests or missing claim | `daily_driver_gh_write({ args: ["issue", "comment", <number>, "--body-file", <path>] })` |
| `Close the epic` | Close as completed | `gh issue close <number> --reason completed` |

`Close the epic` posts its evidence comment before `gh issue close`, and never
calls the latter when a child outcome is unsupported or landing is by hand.
Read the delivered outcome against the story's own completion contract: a
pull request for a task or bug, the evidenced answer recorded on the issue for
research.
An issue's closed state alone does not prove the epic outcome was met.

After the whole epic operation completes or reaches its evidenced by-hand
stopping point, and after cancelling the backstop and dropping subscriptions,
call `daily_driver_notify({ reason: "work_complete", key: "epic-complete",
message: "<epic outcome or by-hand action>" })`. Do not notify for a wave or
child completion. For a genuine unresolved human handoff, call
`daily_driver_notify({ reason: "attention_required", key: "<stable action key>",
message: "<specific action needed>" })` before the chat handoff. Choose a
stable key for the specific required action, not an attempt. Keys must be
nonblank and at most 160 characters; messages must be nonblank and at most
400 characters; neither may contain control characters or secrets. Child
agents route genuine attention-required handoffs to the orchestrator, not the
user. The `undertake` `Ready for review` report is different: the child returns
it to the orchestrator, which visibly relays it to the user's conversation.
Recoverable errors, CI waits, reminders, progress and ordinary final replies
do not notify. Notifications do not replace the record or chat handoff.


CI waiting uses `review-cycle`'s persistent named Bash service. Start the
service once, request `persist` through `write proc://<name>/mode`, and
confirm it with `read proc://<name>`. Do not pass `async` or `timeout` to
named-service mode. If persistence fails, stop the service and report the
failure; do not claim that CI remains watched.

This durability does not turn the process into an agent. A persistent service
can continue its bounded command after a client exits, but cannot reopen a
terminated owner. While the session is live, each implementor retains `pr`'s
owner continuation across renewable CI windows. An implementor result that says
only a detached service remains is unfinished, not an active agent watch.
Inspect its lifecycle and recover an ended owner on the same branch under
`Recovering an implementor`; do not wait for a user status request. Preserve
genuine prerequisites and avoid a second writer alongside a live owner.
After actual session shutdown, a later invocation must read the graph and
PR evidence; do not claim cross-shutdown recovery.

Register one `daily_driver_watch` backstop with action `register`, delaySeconds
`600`, and key `embark:<host>/<owner>/<repo>#<epic>` (host and repository
normalized to lowercase). Supply state with workflow `embark`, host, repository,
epic number, `nextAction` and `authorityRefs`; `holds`, `workers`, `services`,
and `observations` may be omitted for a new registration and default to empty
arrays. An omitted `workers` list is valid only for initial registration: an
active-wave quiet checkpoint (`wait: {kind: "wave"}`) requires current worker
records, and an empty worker collection can never establish quiet-wave
eligibility, so record each active worker's issue and job before checkpointing
a wave wait. Supply branch, worktree, ownerIssue, lastReported and any recorded
operational facts where applicable. Record worker issue/job IDs, relevant PRs
and exact compared values, not policy dumps or credentials. Authority
references are not approval; holds persist until the user releases them.

Before an ordinary pause, finish or handoff, apply the
[Omp watched-turn reconciliation contract](../../pr/references/omp.md#the-owner-continuation)
while this registration is active. Account for every unfinished child,
including undispatched siblings, against current dependencies, capacity,
ownership, holds and execution limits. A running worker covers only its own
matching work and result wake; it cannot establish coverage for a sibling.
Continue permitted uncovered work without duplicating a live owner. The graph
alone does not establish permission, readiness or capacity. The `observe`
result's item IDs are `epic` and each open child as `<owner>/<repo>#<number>`;
submit an assessment for each through `disposition`. A `job` assessment must
match that child's recorded worker.

Use `get` to recover the current record. After relevant current reads or
permitted work, `checkpoint` the latest snapshot and 600-second delay; an
unrelated question or event alone is not reconciliation. The module maintains
fallback coverage and coalesces due work with native worker/service turns.
Never create a second backstop or migrate delayed implementor reports into it.
When no wave action or report is owed, call `daily_driver_watch` with
`action: "observe"` and reconcile its exact snapshot. Submit a fully covered
disposition using its `receipt` and `wait: {kind: "wave", deadlines: []}` only
when the complete active wave is still waiting and all other unfinished
children are accounted for. Include any known action deadlines as UTC milliseconds.
A stale receipt or unavailable observation requires normal
reconciliation; a checkpoint without a receipt clears the quiet baseline.
When a quiet-task threshold wakes the coordinator, a fresh receipt-backed
checkpoint for the same registration, workers and observed evidence records
the investigated children as reconciled only if no action or report is owed.
Those children remain quiet on later unchanged checks, including after a
same-session resume. Another stalled child, changed or unavailable evidence,
an expired deadline, or an ordinary checkpoint wakes or requires normal
reconciliation. Quiet checks retain the 600-second cadence and never decide a
landing.
For a live legacy backstop, cancel its exact known `triggerId` with
`daily_driver_cancel_schedule` before registering. If cancellation fails,
retain the legacy owner and report the failure; an unknown ID is not migrated.
Never cancel unrelated requested reminders.

Remembrancer epic coverage (Rust-owned)
----------------------------------------

An Omp epic covered by Remembrancer uses **one live scheduling path**: the
Rust `rmb` obligation store, Considerance and native timer adapter. It does not
also register a legacy `daily_driver_watch` backstop for the same epic. If a
legacy `embark:` backstop is active, stop it first with `daily_driver_watch`
`action: "stop"` for that key before registering the Remembrancer epic
obligation; never run both schedulers for one wave. Once an epic is registered
with Remembrancer, Rust also fences legacy `register`/`observe`/`checkpoint`/
`disposition` actions and legacy timer wakes for that epic identity and stops
matching legacy watches when its RMB route handles the epic.

Every Remembrancer call goes through `daily_driver_watch` with
`action: "rmb"`, `key` and `request` (a JSON string of
`{"responsibility": <scope>, "command": {...}}`). The `key` must include an
explicit run identity: `embark:<host>/<owner>/<repo>#<number>:run:<run-uuid>`
(with lowercase normalized host and `owner/repo`). Use a fresh `<run-uuid>`
only for a new explicitly authorized run, never on restart or resume.

| Purpose | `key` | `request` JSON |
| --- | --- | --- |
| Register epic coverage | Epic key | `{"responsibility":"epic","command":{"op":"register","authority":"observe","plan":{"next":"examine","due":<now-ms>}}}` |
| Bind a native worker job to child `N` | Child key (`#<N>:run:<same-run-uuid>`) | `{"responsibility":"child","command":{"op":"assign","revision":<child-revision>,"job_id":"<native job id>"}}` |
| Read-only inspection | Epic or child key | `{"responsibility":"epic" or "child","command":{"op":"inspect"}}` |
| Hold one scope | Epic or child key | `{"responsibility":<scope>,"command":{"op":"hold","revision":<rev>,"scope":"child" or "epic" or "delivery"}}` |
| Release one scope | Epic or child key | `{"responsibility":<scope>,"command":{"op":"release","revision":<rev>,"scope":<scope>}}` |
| Stop the run | Epic key | `{"responsibility":"epic","command":{"op":"stop","revision":<rev>}}` |
| Discharge after evidence | Epic key | `{"responsibility":"epic","command":{"op":"discharge","revision":<rev>,"reason":"coordinated"}}` |

Rust owns coverage and notification policy. During each Considerance `rmb`
reads current GitHub membership, parents, blocker states, issue outcomes and
closing PRs in bounded batches with per-child failure isolation, and asks the
extension for verified native Omp job state and numeric `availableSlots`
capacity. JavaScript only gathers those owner-checked native facts, forwards
them to `rmb`, performs native delivery/admission/cancellation and arms the
one native Omp timer with the earliest deadline `rmb` returns (600 s for an
unchanged healthy epic, or an earlier applicable PR, child or retry deadline).
JavaScript has no obligation store, coverage rule, retry budget or scheduler.

Operational rules for the coordinator:

- Rust creates durable child coverage records for current open children from
  GitHub membership. Bind each dispatched worker job ID to its child with
  `assign` (reading `record.revision` from a prior `inspect` first). A running
  job covers only its bound child, never its siblings.
- A Remembrance reaches the coordinator only for open, unblocked (complete
  blocker evidence), unheld children with no live assigned job and confirmed
  free native capacity. A missing job from a listing is not termination, a
  terminated worker is not a running cover, and Remembrancer never dispatches
  or replaces a worker — the coordinator decides and acts under its existing
  authority when intoned.
- An open blocker delays its dependent child until GitHub verifies the blocker
  closed, even after the blocking worker exits or its result is lost. A
  research child needs no pull request to demonstrate progress, and an absent
  PR alone is never treated as a research stall.
- Inspection is read-only: `blockers: null` means unknown blockers and
  `blockers: []` means a confirmed empty open-blocker list. `inspect` makes
  no GitHub calls, schedules nothing and starts no agent turn.
- Holds suspend only their scope. `release` rechecks current facts before
  delivery and cannot clear a stop. `stop` fences the epic and all its child
  coverage rows immediately; in-flight effects are reconciled on resume.
- Native job events inform a Considerance only as coalesced hints, never as an
  independent wake and never by postponing the covering timer. Disconnect and
  session shutdown clear the native timer with no surviving daemon or
  headless run; resuming work runs one Considerance that rechecks current
  graph and workers.
- An empty child list never discharges an epic. `"coordinated"` discharge is
  accepted only when Rust has recorded verified coordinated-outcome evidence
  (non-empty completed child membership and closed completed epic); explicit
  operator termination uses `"reason":"terminated"`. Remembrancer never
  closes issues, merges PRs or changes epic completion authority.

After reconciliation establishes completion, by-hand handoff or a genuine
human-only handoff, submit the corresponding terminal disposition. An ongoing
human wait uses its evidenced prerequisite and resume path. Stop the persistent
named CI service separately with `write proc://<name>/kill` when it is no
longer needed. A stale wake does not
clear a hold or authorize registration. A stopped record stays stopped; only a
later explicitly authorized invocation may use the canonical key plus
`:run:<uuid>` for a fresh run. Timers stop on shutdown; same-session resume
restores journaled deadlines, but no process monitors across shutdown.



The strong-model review
=======================

At each implementor's ready gate, the round is run by a strong model — the
orchestrator or the shared advisor, never the implementor. The implementor
hands its head over the messaging above and waits; the surface is
`review-cycle`'s own [`omp.md`](../../review-cycle/references/omp.md): the
`reviewer` task agent, dispatched through `task`. Its findings go back to the
implementor over the messaging above and are answered under the round's
protocol; the ready gate is `undertake`'s, and it is not satisfied until the
round on the head is.

A repair authored by the orchestrator is reviewed by the shared advisor or
another independent reviewer, never by its author.


Recovering an implementor
=========================

Address corrections to the subagent identifier through agent messaging. Read
its lifecycle using `proc://<job-id>`, cancel through
`proc://<job-id>/kill`, and dispatch a replacement through `task` under
`Recover a session`.
