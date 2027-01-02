# Omp routes — embark

`SKILL.md` names each operation in words. This file names the call, for a
session running in Oh My Pi. Claude Code's routes are in
[`claude.md`](claude.md); [`codex.md`](codex.md) carries the same fallback.

**Omp has no session-opening client, so the web route has no calls here.**
The wave uses the harness-local subagent fallback in `SKILL.md`'s
`Open the sessions`; Remembrancer schedules epic coverage but does not start
Omp or dispatch workers.

For an explicit Omp embark command, read the requested issue before dispatch:
use `issue://<number>` or `gh issue view <number> --repo <owner>/<repo>
--json number,title,url,labels`. Preserve any explicitly supplied repository.
If it confirms an epic or discovery, set the orchestrator title in the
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
blocked. Independent research and diagnostics remain subject to their ordinary
guards. Reporting a defect does not satisfy the title barrier; use the normal
attributed reporting routes. After the authoritative issue read, set the title
using [`session-title`](../../session-title/references/omp.md).


The wave
========

| Step | Operation | Call |
| ---- | --------- | ---- |
| `Read the epic` | Read identity before dispatch | `read issue://<number>` or structured `gh issue view` |
| `Take the wave` | Read each eligible child's body and claim | `issue://<number>`, comments included |
| `Open the sessions` | Dispatch one implementor per eligible child, concurrently | `task`, one item per child issue in one batch |
| `Open the sessions` | Name the implementor | The item's `name`, in `session-title`'s form |
| `Post the muster roll` | Comment on the epic | `daily_driver_gh_write({ args: ["issue", "comment", <number>, "--body-file", <path>] })` |

The wrapper appends and deduplicates provenance for the comment; submit it
without a new attribution block. Dispatch is one batch, never one call per
child: the items run concurrently, and an item that fails to launch is
reported in its own result while the rest of the batch sails. The batch carries
a shared context with only what every implementor needs: repository, base
branch, and the fallback protocol of `Open the sessions`. Issue scope stays in
the issue; do not copy it into the shared context.


The route an implementor runs
=============================

The `task` surface selects an `agent`, not a model. Select the agent named for
the required class (`mechanical`, `routine`, `intermediate`, `complex`, or
`frontier`); each item sets only `agent`, with no per-item model argument. The
implementor attempts its effective Omp class role once; a missing or failed
selection explains and continues, not admission. Apply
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
| `Watch the wave` | Read subagent job state | Returned job IDs: `read proc://<job-id>`; cancel only that ID with `write proc://<job-id>/kill` |
| `Watch the wave` | Receive subagent results | `wait` when blocked; results also auto-deliver |
| `Watch the wave` | Schedule epic and child coverage | One Remembrancer epic obligation through `daily_driver_watch({action:"rmb", ...})` |
| `Watch the wave` | Find a PR for an issue | `issue://<number>` — `closed_by_pull_requests` |
| `Watch the wave` | Read a child issue | `issue://<number>`, comments included |
| `Land the pull request` | Read and conditionally merge gated PR | `pr`'s [landing contract](../../pr/references/land-the-pull-request.md#harness-routes) |
| `Close the epic` | Comment with landed PRs or missing claim | `daily_driver_gh_write({ args: ["issue", "comment", <number>, "--body-file", <path>] })` |
| `Close the epic` | Close as completed | `gh issue close <number> --reason completed` |

Post the epic evidence comment before closing. Do not close when a child
outcome is unsupported or landing is by hand. Check the child's own completion
contract: a PR for a task or bug, or an evidenced answer recorded on the issue
for research. A closed issue alone does not prove the epic outcome.

After the whole epic operation completes or reaches its evidenced by-hand
stopping point, call `daily_driver_notify({reason:"work_complete",
key:"epic-complete",message:"<epic outcome or by-hand action>"})`. Do not
notify for a wave or child completion. For a genuine unresolved human handoff,
call `daily_driver_notify({reason:"attention_required",key:"<stable action
key>",message:"<specific action needed>"})` before the chat handoff. Keys are
nonblank, at most 160 characters; messages are nonblank, at most 400; neither
may contain control characters or secrets. Child agents route attention
handoffs to the orchestrator, not the user. An undertaking's ready report is
different: the child returns it to the orchestrator, which visibly relays it.
Recoverable errors, waits, reminders, progress and ordinary final replies do
not notify. Notifications do not replace the record or chat handoff.


Remembrancer epic coverage (Rust-owned)
----------------------------------------

An Omp epic uses one live scheduling path: the Rust `rmb` obligation store,
Considerance and native timer adapter. Do not also register a legacy
`daily_driver_watch` backstop, detached service, CI watcher, or owner reminder
for the same wave. Before cutover, if a legacy `embark:` backstop is active,
cancel its exact known owner `triggerId` with `daily_driver_cancel_schedule`.
If cancellation fails, retain that owner, report the failure, and do not
register this Remembrancer run or a second scheduler. Do not call
`daily_driver_watch` with legacy `action:"stop"`: the shipped adapter rejects
that action. If the trigger ID is unknown, do not infer or silently migrate it;
report the cutover gap. Remembrancer unavailable or unreadable means report
the coverage gap; never replace it with another scheduler.

Every Remembrancer call goes through `daily_driver_watch` with `action:"rmb"`,
`key` and `request` (a JSON string of `{"responsibility": <scope>,
"command": {...}}`). The key includes an explicit run identity:
`embark:<host>/<owner>/<repo>#<number>:run:<run-uuid>` (lowercase normalized
host and `owner/repo`). Use a new UUID only for a new explicitly authorized
run; preserve the exact run key when resuming.

| Purpose | Key | Request JSON |
| --- | --- | --- |
| Register epic coverage | Epic key | `{"responsibility":"epic","command":{"op":"register","authority":"observe","plan":{"next":"examine","due":<now-ms>}}}` |
| Find active epic runs across sessions | Epic subject key `embark:<host>/<owner>/<repo>#<number>` (no `:run:`) | `{"responsibility":"epic","command":{"op":"find"}}` |
| Adopt a prior session's active run | Exact epic run key from `find` | `{"responsibility":"epic","command":{"op":"adopt","revision":<revision>}}` |
| Bind native worker job to child `N` | Child key (`#<N>:run:<same-run-uuid>`) | `{"responsibility":"child","command":{"op":"assign","revision":<child-revision>,"job_id":"<native job id>"}}` |
| Read-only inspection | Epic or child key | `{"responsibility":"epic" or "child","command":{"op":"inspect"}}` |
| Hold one scope | Epic or child key | `{"responsibility":<scope>,"command":{"op":"hold","revision":<rev>,"scope":"child" or "epic" or "delivery"}}` |
| Release one scope | Epic or child key | `{"responsibility":<scope>,"command":{"op":"release","revision":<rev>,"scope":<scope>}}` |
| Stop the run | Epic key | `{"responsibility":"epic","command":{"op":"stop","revision":<rev>}}` |
| Discharge after evidence | Epic key | `{"responsibility":"epic","command":{"op":"discharge","revision":<rev>,"reason":"coordinated"}}` |

Cross-session epic recovery rules:

- Before registering a new epic run UUID or resuming an epic in a fresh Omp
  session, call `find` with the epic subject key. Its `epic_runs` lists active
  local coverage and provides each exact `key` and `revision`. `find` makes no
  GitHub calls and schedules nothing. To look up a known stopped or discharged
  run, use its exact key. Do not search transcripts or the filesystem.
- To continue an existing wave after the prior orchestrator exited, `inspect`
  the exact key. If `current_lineage` was false, `adopt` using the inspected
  `record.revision` instead of registering another run. Adoption keeps the
  run key, deadlines, holds and retry budgets, advances the revisions, and
  refreshes the replacement session's timer. Treat inherited worker IDs as
  unknown until reconciled from native or durable lifecycle evidence; a
  missing local job does not authorize a replacement. If adoption reports
  busy, reconcile the prior run; do not treat uncertainty as a stop.
- With duplicate active runs left by an older version, reconcile their
  ownership and stop the superseded runs before adopting the surviving one.
  For a deliberately new, authorized run, stop all superseded coverage first.
  Use `inspect` and epic `stop` with each exact key and current revision.
  If legacy stores report the same key in multiple lineages, do not choose
  one by guesswork: control each copy from its own lineage. Other controls
  require local ownership. Registration refuses a reused UUID in the same
  repository or another active run for the same epic. A stop or discharge
  cannot be undone by adoption.

Rust owns coverage and notification policy. During each Considerance, `rmb`
reads current GitHub membership, parents, blocker states, issue outcomes and
closing PRs in bounded batches with per-child failure isolation. It requests
verified native Omp job state and either exact numeric `availableSlots` or,
when absent, boolean `atCapacity`. The boolean establishes free or full
capacity without providing a worker-status count. JavaScript only gathers
owner-checked native facts, forwards them, performs native
delivery/admission/cancellation, and arms the single native timer at the
earliest deadline returned by Rust. JavaScript has no obligation store,
coverage rule, retry budget or scheduler.

GitHub access uses `RMB_GITHUB_TOKEN`, `GH_TOKEN` or `GITHUB_TOKEN` in that
precedence. `RMB_GITHUB_ENDPOINT` or `GITHUB_API_URL` selects an enterprise or
custom root, which requires a direct token. When all three token variables are
absent and the root is standard GitHub.com, `rmb` can use the host’s `gh api`
access read-only; do not extract tokens, copy credentials, or add a broker,
service or scheduler. Registration, inspection and native-only work never
probe the broker. Missing or denied GitHub access reports `denied` for live PR
and epic coverage with a GitHub-specific notice (`GitHub access unavailable`
or `GitHub access denied`), distinct from `native worker capacity unavailable`.
A failed membership read preserves the last success and creates no fabricated
child row; restore the same run and route rather than replacing Remembrancer.
Inspection stays read-only and makes no GitHub calls.

Operational rules for the coordinator:

- Rust creates durable child coverage records for current open children from
  GitHub membership. Before binding a dispatched worker, inspect the child and
  use its `record.revision` in `assign`. A running job covers only its bound
  child, never its siblings.
- For open, unblocked, unheld children, a Remembrance distinguishes unassigned
  work with free capacity from a running worker with ten minutes of no native
  activity and no running jobs of its own. The latter still owns the branch.
  Inspect its session and active tools immediately. If it is making progress,
  waiting on a real operation or under a hold, leave it alone. For a confirmed
  stall, use `Recover a session` now, preserving the assignment and worktree.
  Do not wait for another interval. Missing activity or job inventory is not
  proof of inactivity. A missing job from a listing is not termination, a
  terminated worker is not a running cover, and Remembrancer never dispatches
  or replaces a worker. The coordinator decides and acts under existing
  authority when intoned.
- An open blocker delays its dependent child until GitHub verifies the blocker
  closed, even after the blocking worker exits or its result is lost. A
  research child needs no PR to demonstrate progress; an absent PR alone is
  never a research stall.
- Inspection is read-only: `blockers:null` means unknown blockers and
  `blockers:[]` means a confirmed empty open-blocker list. `inspect` makes no
  GitHub calls, schedules nothing and starts no agent turn.
- Holds suspend only their scope. `release` rechecks current facts before
  delivery and cannot clear a stop. `stop` fences the epic and all child
  coverage rows immediately; in-flight effects are reconciled on resume.
- Native job events are coalesced hints, never an independent wake and never
  postpone the covering timer. Disconnect and session shutdown clear the
  native timer with no surviving daemon or headless run. Resume runs one
  Considerance that rechecks current graph and workers.
- An empty child list never discharges an epic. `coordinated` discharge is
  accepted only with verified coordinated-outcome evidence (non-empty
  completed child membership and closed completed epic); explicit operator
  termination uses `reason:"terminated"`. Remembrancer never closes issues,
  merges PRs or changes epic completion authority.

After reconciliation establishes the coordinated outcome, discharge the
obligation with `reason:"coordinated"`. An incomplete epic awaiting a by-hand
action or genuine human-only prerequisite is not complete or explicitly
terminated: keep the epic open and preserve its existing obligation, evidenced
wait condition, prerequisite and concrete resume trigger. A by-hand stopping
point alone does not authorize `reason:"terminated"`; use that reason only on
explicit operator termination. A stopped record stays stopped; only a later
explicitly authorized invocation may use a new run UUID. Timers stop on
shutdown; same-session resume reconciles overdue work once. Stop before any
stop-time push: use the inspected revision, then reconcile pending effects and
confirm they are settled before pushing. Unknown or pending effects do not
permit a push. A stop does not transfer landing authority.


The strong-model review
=======================

At each implementor's ready gate, the round is run by a strong model — the
orchestrator or shared advisor, never the implementor. The implementor hands
its head over messaging above and waits; the surface is `review-cycle`'s own
[`omp.md`](../../review-cycle/references/omp.md): the `reviewer` task agent,
dispatched through `task`. Its findings go back to the implementor over
messaging and are answered under that round's workflow.
