# Opt-in PR supervision

The accepted design for [#1038](https://github.com/jmcvetta/daily-driver/issues/1038)
is the [research report](https://github.com/jmcvetta/daily-driver/issues/1022#issuecomment-7128430156)
and its [correction](https://github.com/jmcvetta/daily-driver/issues/1022#issuecomment-7128609718).
The existing [Omp maintenance route](../skills/pr/references/omp.md) remains
authoritative unless an explicitly configured owner completes a per-PR transfer.
No real PR's ownership was transferred as integration proof.

Remote head fencing does not see unpublished owner commits. The owner
reconciles a proven maintenance-only remote advance through the
[Omp recovery route](../skills/pr/references/omp.md#recovering-an-unpublished-task-commit);
neither supervisor takes ownership of the local worktree.

## Bounded capability evidence

On 2026-11-24, installed Omp 19.1.1 completed an isolated local proof:

```sh
python3 scripts/probe-omp-cold-activation.py
```

The proof uses a disposable home, an empty sandbox, and a localhost scripted
provider. It does not inherit credentials, contact GitHub, install a watch,
or use a real PR. It starts an actual Omp RPC process, requests an actual tool
acknowledgment, verifies that acknowledgment in the saved session, terminates
the process, and starts another process with `--resume <same-session-file>`.
The resumed process persists a second acknowledgment. It also checks the
supported `omp session lease --json` route while each session is live. The
first run exposed an incorrect probe assertion about `type` versus
`customType`; correcting that assertion produced the two persisted records.

This proves a cold CLI activation primitive and durable tool acknowledgment,
not a working PR delivery adapter. The scripted acknowledgment does not claim
that a real owner read GitHub or accepted a supervisor generation.

### What the supported APIs establish

The exact installed-version manuals are the source, not the absence of a
service file:

- [RPC, v19.1.1](https://github.com/can1357/oh-my-pi/blob/v19.1.1/docs/rpc.md)
  defines commands on a process's stdin and results on its stdout. `prompt`,
  `follow_up`, and `switch_session` control that process. A prompt scheduling
  response is not completion. `get_session_lease` and the CLI lease command
  report held/unknown sessions; they do not return a delivery endpoint.
- [SDK, v19.1.1](https://github.com/can1357/oh-my-pi/blob/v19.1.1/docs/sdk.md)
  exposes in-process session construction/resumption and explicitly assigns
  process lifecycle to the embedder. It does not restart a stopped embedder.
- [Extensions, v19.1.1](https://github.com/can1357/oh-my-pi/blob/v19.1.1/docs/extensions.md)
  provides `pi.sendMessage` for the bound live session. Managed timers are
  unreferenced and cleared on `session_shutdown`. They are not a restart host.

These APIs support a real bridge; they do not need a preinstalled adapter.
`extensions/pr-supervision-inbox.mjs` now binds an opt-in SQLite inbox to the
actual live Omp owner. `scripts/pr-inbox-host.py` uses the native lease probe
before exclusively cold-resuming an owner with its recorded session and route.
A held or unknown session is not opened by the host. An expected-session guard
rejects a fork or replacement before delivery. The extension checks admission
fences again at delivery and before tool calls.

Omp writes a new session's JSONL lazily, once its history holds an assistant
message, so the file does not exist at that session's `session_start`. A fresh
owner with no recorded row therefore binds later: on `tool_call`, `turn_end`,
`agent_end` or the one-second tick, once the file has a complete first line.
The deferred bind runs every persisted-identity, agent-binding, live-owner and
stop check. Until then recovery reports `pending-persistence`, no delivery is
admitted, and only supervision `inspect` is allowed. A transient read failure
or incomplete journal is retried. A final refusal leaves the owner unbound,
disarms the timer and notifies. A missing file is never accepted for an
owner that already has a row.

A delivery's `running` evidence clears only on the run's final extension
`agent_end`. A paused loop (`willContinue`) keeps it. Omp writes the RPC
`agent_end` frame before it runs extension `agent_end` handlers, so
`probe-pr-inbox.py` waits a bounded time for that drain after the frame.
Shutdown and session replacement discard local binding state but never drain
persisted running evidence. Omp emits `session_shutdown` before it aborts a
running turn, so shutdown cannot prove the turn ended. If Omp disposes a run
without a final `agent_end`, a stop drain reports a timeout rather than
claiming that delivery has quiesced.

The bounded `python3 scripts/probe-pr-inbox.py` proof uses an actual transient
systemd user service with `Restart=on-failure`, not an installed watch. It
delivered generation 1 to the already-live owner, then automatically restarted
the controller and resumed the same saved owner for generations 2 and 3.
Duplicate/older generations retained their receipt; generation 4 was stopped
before delivery and caused no provider request. Only the localhost scripted
model ran. The probe also exercises dropped-receipt redelivery.

This resolves the basic host/live-owner delivery primitive, not active PR
supervision. `daily_driver_pr_inbox_receipt` records transport receipt for a
standalone inbox only; it is not accepted fresh-GitHub work, readiness, or CI.
The bridge must still be integrated with authoritative PR reconciliation,
atomic transfer and stop-time actor cancellation. No live service is installed
or enabled; no real PR is changed by either capability proof.

### Explicit receipt transport

Initialize an owner-only inbox with `scripts/pr-inbox.py --database <path>
enqueue <identity> --session <id> --generation <n> --context <nonsecret-json>`.
Opt a session into that inbox with `DAILY_DRIVER_PR_INBOX=<path>` and the
explicit `--extension <plugin>/extensions/pr-supervision-inbox.mjs` option.
This is separate from the shadow ledger; do not enqueue real work without its
task authority or use it as a second wake owner beside existing maintenance.

The host command is `scripts/pr-inbox-host.py --database <path>`; `--once`
performs one bounded pass. It selects work with the same eligibility statement
as the owner extension and the active controller
([`extensions/pr-inbox-statements.json`](../extensions/pr-inbox-statements.json)). It holds an exclusive file lock across host work.
The extension checks ownership and due work every second without opening a
write transaction for an empty delivery poll. It refreshes the owner heartbeat
every five seconds, on binding, and on route changes; recovery still uses the
ten-second freshness boundary. It admits one generation and retries an
unreceived delivery at most five times with bounded exponential backoff.
Duplicate and older generations do not reset that budget. A newer generation
fences the old admission. `stop`, `hold` and
`release` are explicit inbox controls; stops cannot be cleared by release.
On graceful shutdown the owner metadata remains for cold recovery. The host
reuses configured credentials in place and never copies them.

Neither transport receipt nor a heartbeat proves a continuous healthy agent.
Exhausted retries, missing owner context or an unavailable lease/activation
route retain a durable diagnostic. The isolated proof demonstrates process
restart, not machine-reboot availability or deployed continuous coverage.

## Opt-in read-only ledger

`scripts/pr-supervisor.py` is an explicit shadow consumer. It uses Python's
standard SQLite library and `gh api --method GET`. Its command surface has no
update, wake, subscription, readiness, cutover, rollback, or stopped-record
resume operation. Registering a PR here does **not** register active supervision.

Use an owner-only directory outside Git for the database and nonsecret task
context. Context contains references such as issue, branch, worktree and Omp
session ID; do not copy credentials, prompts, or protected instructions into it.
For an independently authorized shadow observation, the command form is:

```sh
python3 scripts/pr-supervisor.py --database /absolute/private/shadow.sqlite register \
  --host github.com --repository owner/repository --number 123 \
  --owner github-login --context /absolute/private/task-context.json
python3 scripts/pr-supervisor.py --database /absolute/private/shadow.sqlite reconcile
python3 scripts/pr-supervisor.py --database /absolute/private/shadow.sqlite list
```

`reconcile` makes one pass over due records and exits. There is no installed
scheduler: the stored next-observation time is 120 seconds, **not** a guarantee
that a process will run then. Restarting this command enumerates due records.
Missed deadlines and failed observations retain an outage interval; successful
recovery closes the interval without claiming uninterrupted coverage.

Registrations normalize host/repository case and retain the original owner and
context. Concurrent registrations adopt the same record. An immediate SQLite
transaction leases each observation writer; a monotonic fencing epoch rejects
late results after expiry, takeover, hold, stop or terminal PR cleanup. Network
reads occur outside the database transaction. The database refuses nonprivate
files and final-component symlinks. Store schema version is 1; unknown schemas
fail rather than resetting state.

Each observation reads the PR's actual head and base, all paginated check runs,
status history, matching workflow runs, and conversation/review feedback. A
second PR read rejects a moved head/base or terminal transition during the
inventory walk. Malformed, denied, incomplete or empty inventory never means
green. Matching workflows can defer a proposed currency update even when no
check run registered. Newer status contexts and current workflow attempts
supersede their older history. On the same head SHA, a newer workflow run of
the same workflow and event (with a higher run ID) supersedes an older run
and the check runs of the older run's check suite, so a cancelled run replaced
by a green run does not fail current-head CI. A cancelled workflow run with no
newer run of that workflow on the head remains a CI failure.

Normalized evidence includes CI identities/states and feedback fingerprints,
not feedback bodies. Only conversation prose attributed to the registered
owner session is ignored; a human using the same login and another session's
review remain visible. The latest proposed action and changed-observation
generation are persisted. A proposal is **not** a pending delivery or an
acknowledged owner action. Neither periodic unchanged observations nor event
hints activate an agent: there is no delivery adapter in this shadow consumer.

`hold <identity> --reason <reason>`, `release <identity> --reason <reason>` and
`stop <identity> --reason <reason>` affect this ledger only. Holds survive reopen
and re-registration. Release clears a hold but cannot clear a stop. Stop fences
in-flight shadow reads and clears proposals. Merged/closed PRs retain terminal
evidence, fence the writer and leave the due set. These controls do not cancel
the existing authoritative maintenance route; use that route's stop procedure
before a stop-time push. Never use a shadow stop as evidence that live actors
were stopped.

## Active controller and the supervision operation

`scripts/pr-active-supervisor.py` shares the ledger and inbox database.
`run` holds one controller file lease, reconciles due records, and dispatches
cold owner work through a bounded worker pool. A service manager must own its
restart policy; the command does not install or enable a live service.
The configured reconciliation interval is 120 seconds. Event hints can move
the next read earlier, but cannot move the periodic outage deadline.
Missed deadlines and access failures remain durable degraded evidence.

Set `DAILY_DRIVER_PR_SUPERVISOR` to an absolute owner-only database path in an
authorized owner profile. The Omp runtime then exposes one public operation,
`daily_driver_pr_supervise({url, operation?, worktree?, continuation?, reason?, ownerSession?})`.
`url` is the exact PR URL; the identity is parsed without GitHub.

```mermaid
flowchart LR
  W[PR create/edit or adoption] --> S[daily_driver_pr_supervise]
  S --> R[(SQLite store v2: records, authorities, obligations, deliveries)]
  C[Controller run] --> R
  R --> D[One eligible delivery]
  D --> O[Recorded owner turn]
  O --> S
  S --> F[Stop or terminal fence]
```

| Operation | Effect |
| --- | --- |
| `reconcile` (default) | Ensures the registration (also run after an attributed PR create/edit), performs an authorized handoff for the recorded owner, accepts the runtime's own bound delivery with one fresh read, and applies an optional continuation. Another session only observes. |
| `inspect` | Reads stored state without GitHub, including a damaged record. |
| `hold`, `release`, `stop` | Controls below; each needs a nonempty reason. `stop` also works on a damaged record whose owner is unknown. |
| `rebind` | Deliberate recovery rebinding below. |

The result reports `outcome` (`observed`, `unknown`, `fenced` or `degraded`),
actual `coverage` (`managed-active`, a legacy route verified in the owner
runtime, or a concrete `gap`), observation time, interval and outage, `fresh`
or `historical` evidence (head, base ref, live base tip, ancestry, the full
normalized CI inventory, feedback and metadata, never under one shared key),
the obligation, the next unmet action, control drain and sanitized
diagnostics. Callers never supply generation, admission, expected head or
fence values. A completed PR write whose registration fails reports the write
and its URL separately; only registration is retried.

The controller compares the PR head with the live tip of its actual base
branch, not the PR's pinned `base.sha`. It reads
`branches/<URL-encoded base ref>` in the base repository before and after the
compare request; matching branch-tip SHAs bracket a stable comparison.
Before an update it revalidates authority, PR state, head, base ref and live
tip, then repeats the bracketed comparison. Only unchanged, still-stale
evidence permits the expected-head request. Currency updates do not wait for
CI; current-head CI remains an independent readiness requirement.
Unknown or changed evidence never authorizes a write. Accepted asynchronous
requests remain pending until observed settled. It never rebases,
force-pushes, marks ready, closes issues or merges PRs.

Stop and hold first commit a durable fence in a short SQLite transaction, then
wait on a per-PR mutation lock. Remote work never holds a database transaction;
other PRs, owner heartbeats and management reads remain usable during drain.

### Owner obligation

The store keeps one obligation per PR under its recorded owner: a revision and
a state of `actionable`, `waiting`, `terminal` or `stopped`, with a semantic
next action or a wait `{kind, ref}` and normalized evidence references.
Attempts, next-attempt time and admission stay on the delivery row.
Observation generation, obligation revision and admission identity are
separate values.

A delivery asks the owner to call the operation first. The runtime binds
the call to the current delivery marker in the turn or the owner's latest
persisted input. Omp records a revived child's routed parent input as a
native IRC entry even though the start prompt is empty. The inbox verifies
the entry's sender against the child's parent binding and requires the exact
admitted store row for that owner. Model output, tool results and an accepted
delivery's old marker never bind one. Acceptance captures
the admission, obligation revision and ledger evidence, makes one fresh read,
then rechecks in one short transaction: authority epoch, stop and hold, owner,
unresolved expected-head update, revision, and the delivery's generation,
fence, admission and running marker. The fresh open state, head, base ref,
live base tip and currency must match the delivery's pinned evidence; a moved
scope asks the controller to reconcile and runs no obsolete action. Ledger
evidence that changed during the read and disagrees with the fresh result is
rejected; an identical repeated poll is not a conflict. The commit pins the
snapshot as an immutable row in `accepted_observations`, marks the delivery
received and creates or updates the obligation, seeded from the plan
(`owner_gate` when unspecified). A new head or base reseeds it.

A continuation has exactly one `nextAction` or `waitFor` and nonempty
`evidenceRefs`. An `observationId` must resolve for the same PR and head. A
`toolCallId` must name a successful native result in the recorded owner's
persisted Omp branch whose content names this PR or worktree; the store keeps
only a normalized reference and digest. A supervision or receipt result, bare
result ID, free text or unverified flag is not progress. In the delivery's turn the pinned read is
reused; outside a delivery only the bound live owner, with no competing
running admission, may continue after its own fresh read. Identical reports,
extra reads and polls never advance the revision. A new revision starts a new
retry budget; a newer observation of the same obligation keeps it. Before an
obligation exists, each changed generation starts a new budget, and a moved
head or base gives an actionable obligation a new revision. A pending delivery
whose pinned evidence moved, such as the live base tip, is replaced once with
a new generation.

| Obligation | Trigger | Result |
| --- | --- | --- |
| Actionable | Terminal turn end or proven-dead owner | Due again with the same revision and budget. |
| Waiting `ci` | Changed terminal or failing current-head CI, or invalidated usable evidence | One reassessment; an unchanged pending poll is silent. |
| Waiting `feedback` | Relevant feedback changed | One reassessment. |
| Waiting `human` | The owner's continuation with evidence | Replaced by the new action; observations never wake it. |
| Waiting `merge` | New actionable evidence, or merge/close | Reassessment, or terminal. Ready is not terminal. |
| Any wait | Moved head or base | One reassessment. |
| Any nonterminal | Verified merge/close or explicit stop | Terminal or stopped, fenced. |

An unavailable read never satisfies a wait, and an outage does not repeat
unchanged owner turns. A hold suspends without terminating.

Only a terminal `agent_end` settles a turn. One shared conditional statement
clears the exact running marker and, for unfinished actionable managed work,
returns the delivery to pending with a new fence and the same attempts and
next-attempt time. A late end cannot clear a replacement marker; fenced,
waiting and terminal work is never rescheduled. A stale owner heartbeat only
triggers inspection: the host requeues running work only after every session
in the recorded owner chain has a free native lease, no owned activation is
unresolved, and the owner process and marker are unchanged on recheck.
Otherwise the marker stays with a concrete diagnostic. An RPC activation ends
after its current turn even when a retry is scheduled later. The limit of five
attempts and its backoff apply; exhausted work stays diagnosable and
nonterminal.

### Store version

The managed store is SQLite `user_version` 2 and its delivery payload carries
`version: 2`; consumers never admit another payload version. A version-1
managed store is not opened by normal use. The private `upgrade` command
migrates it offline only after it holds the controller and standalone host
locks, every per-PR mutation guard and owner activation guard, finds no owned
activation, and reads a free native lease for every recorded owner. One
transaction rotates fences, rewrites queued managed payloads, clears old
admission tokens and running markers, and keeps generations, references,
retries, holds and stops. If exclusion cannot be established, nothing is
migrated. A standalone receipt inbox keeps its own behavior.

### Cold child recovery

The bounded `python3 scripts/probe-omp-child-resumption.py` proof uses a
disposable profile and localhost provider. Parent `--resume`, followed by a
native `write agent://ChildProof`, revives the same persisted child with its
original `sub/ChildProof` binding and a persisted native-tool acknowledgment.
An empty RPC `get_subagents` snapshot does not prevent this supported resolver.
Direct child `--resume` preserves the session ID but incorrectly binds it as
`main/Main`; the host never uses that route for a child. RPC `--restore`
requires an interactive terminal and is not this adapter's route.

The host checks both child and parent leases and refuses a held or unknown
parent. It resumes the recorded parent as a restricted dispatch carrier:
only native write to the exact recorded child and wait are admitted.
Parent and child identity stay exact. A changed model, provider, effort,
authentication route or directory enters `rebind-required` before delivery;
only supervisor `status` and `rebind` are admitted until recovery succeeds.
Native dispatch reads current generation/stop/hold state, and the child
rechecks admission before tools. Credentials are used in place, never copied
or forwarded from arbitrary environment variables.

The same command runs `scripts/probe-pr-active-supervisor.py` under an actual,
bounded transient systemd user unit with `Restart=on-failure`. The active
controller and actual child owner persist fresh-read work acknowledgments for
two fixture heads across controller restart. A stop during the resumed
parent's queued/in-flight turn prevents native child dispatch, a child
provider request and acknowledgment of the stopped generation. This is not
proof that an arbitrary already-running provider request can be undone.
The probe uses isolated `gh` response fixtures, not a real PR.
That recorded run used the earlier acknowledgment tool. The probes now drive
`daily_driver_pr_supervise` and a `merge` wait continuation; they have not
been rerun on that protocol, so the lifecycle claims above are unverified for
it until they are.
The bounded `scripts/probe-omp-child-resumption.py` proof also exercises
legacy authorization on the inbox's real SQLite connection. A current queued
or running token allows its next tool; a separate connection that stops or
holds the record, transfers the authority, removes its row, or changes its
token or epoch denies the next tool boundary. A tool call in a session without
a supervised legacy token receives no guard.

### Deliberate recovery rebinding

The recorded live owner uses `daily_driver_pr_supervise` with operation
`rebind`, the exact PR URL and a nonempty reason. `ownerSession` is accepted
only for the verified parent-carrier case. The rebind verifies the saved
session header, agent binding and live process before updating execution
metadata. A parent carrier must also prove the full saved
parent/child chain; it updates its own route, not the child's identity or route.
While degraded, the inbox retains its process heartbeat but admits only
`inspect` and `rebind`.

A directory change requires the same repository, branch and registered
non-primary worktree Git directory recorded at registration. An explicit
`git worktree move` retains that identity; another checkout, even of the same
repository, cannot replace it. A historical record without this evidence
cannot authorize a directory move. A failed rebind leaves recorded context
unchanged. Rebinding does not infer or renew task approval, copy credentials,
clear a hold or release a stop. Stopped actors cannot recover.

Session-journaled fallback watches also fail closed on damaged state.
`daily_driver_watch` action `get` returns the suspension diagnostic and known
registration identity without restoring the payload. Action `stop` writes an
idempotent stopped tombstone for that registration, without rewriting the
damaged entry. Later valid entries, damaged entries and history rewinds cannot
revive it. A new authorized run needs its own registration.


### Implementation completion and continuation recovery

Implementation completion is not PR termination. The matching open-PR
continuation remains under the original assignment through merge, close or
user stop; completion does not cancel its maintenance or readiness work. It
does not grant scope beyond that assignment, renew expired approval, or
override exclusions, explicit stops or scoped holds. Ordinary service repair,
review and readiness already within scope do not need a new request.

Before recovering a stopped legacy continuation, inspect its service and
reconcile fresh state for the exact PR, its open status, and its same owner,
issue and PR identity. Check all applicable user restrictions and scoped holds
before the recovery call. `daily_driver_watch({action: "recover", key:
<prior key>})` accepts only the prior key and uses the validated journal
snapshot. It may reuse an already-active exact continuation, or append one
fresh incarnation only when the journal independently records internal
retirement for that exact predecessor. The predecessor tombstone and scoped
holds remain. A wake cannot invoke recovery to authorize itself.

Never infer a stop cause from implementation completion, adjacent journal
entries, timestamps or transcript context. A legacy stopped entry without
independent exact cause evidence, damaged/incomplete evidence, another owner,
or an explicit stop, cancellation or terminal fence stays stopped. Transfer
retirement belongs only to the handoff and rollback procedure below, not generic
recovery. If recovery is unsafe or unavailable, report the exact state or
capability gap; continue any independent repair or readiness work permitted by
the original assignment and existing current-head CI/review gate.

Runtime timers still stop at session shutdown; this recovery rule adds no
cross-shutdown agent guarantee. A service cannot resume an agent by itself.
Active-supervisor transfer remains explicit and per-PR: retain old maintenance
until the authorized handoff completes, and use the supervision operation's
controls and the authorized rollback rather than legacy recovery. Holds and stops remain fenced.

### Handoff, rollback and stop

The `shadow`, `transferring`, `active` and `rollback` authorities are private.
A route changes only after an operator records an authorized handoff for the
recorded owner (`scripts/pr-active-supervisor.py authorize-handoff <identity>
--direction active|shadow --reason <reason>`). A PR write, a `worktree`
argument or the presence of a database is not that authorization. The owner's
next `reconcile` performs it:

1. **Inventory.** In the bound owner runtime, enumerate PR-bound reminders
   (bind them with `daily_driver_schedule`'s `prUrl`), this PR's structured
   watches including damaged registrations, and `omp ps list --json` actors
   in the recorded worktree cross-checked against the watches' recorded
   services. An actor in the worktree owned by another session is unknown. A queued or unbound reminder naming the PR, an unknown service, a
   damaged registration or an unavailable listing makes the inventory
   incomplete: nothing is cancelled and authority is unchanged.
2. **Save and fence.** One short transaction saves the rollback inventory
   once, advances the fences and records the transition and control epoch. An
   exact retry keeps the first inventory; a different one is refused. The
   owner rechecks the inventory after the fence; a change leaves a fenced
   transition. The next `reconcile` resumes it from the saved inventory, not
   from live state, and an operator may instead authorize a rollback of it.
3. **Drain.** The shared drain helper accounts for expected-head requests,
   owned activations and running turns, outside SQLite.
4. **Effects.** Each service stop or restart and each owner-side timer or
   watch change records an intent under the current transition and control
   fence with no stop or hold, then its verified completion. A retry verifies
   first and skips completed effects; an outcome no supported read proves is
   recorded as ambiguous and never repeated.
5. **Publish.** After a fresh observation, a compare-and-set on the
   transition epoch, source state and control epoch, with no stop or hold,
   publishes the new authority. Active publication rechecks the controller.
   Terminal PR evidence fences instead of activating either route.

Rollback saves its restoration plan before the target commit, publishes
`shadow` by the same compare-and-set, and only then restarts saved services
and restores saved timers and watches. It reports `restored` only after every
required effect is verified; an interrupted restoration resumes from the saved
plan, never a second authority switch. Managed work stays fenced. A rollback
on a PR already in shadow changes nothing.

Transferred and restored legacy timers carry an authority-epoch admission.
A timer that fires before transfer but delivers afterwards cannot run.
Queued legacy admissions have a 120-second lease, their original message and
a five-attempt retry budget. A managed retry rotates an abandoned queued token;
an owner restart/rebind rebuilds that retry from the private database. Old
tokens cannot start or finish replacement work. Once owner work has started,
its token does not expire by age: only completion or an explicit control fence
can release it. This does not give the old route autonomous cold activation.

The legacy wake adapter checks each supervised tool boundary with one fresh
prepared SQLite read on the inbox's existing owner connection. It verifies the
record, shadow authority, delivery token and epoch, and either a running wake
or an unexpired queued lease. Start, finish, retry, recovery and control remain
durable supervisor operations; the boundary read is not cached permission.
Already-running admitted legacy work must drain before transfer. Rollback
first fences new deliveries and drains mutations, then reads fresh state and
restores only the recorded prior services and original reminder message/deadline.
Successful timer restoration is persisted so retries do not duplicate it.
Matching structured PR/review watches are saved and stopped as part of the
same transfer. Rollback restores their state and deadline under a new watch
incarnation without clearing prior stop tombstones. A second transfer fences
that restored fallback as well.
Retransfer creates a new fenced transport incarnation from fresh evidence.
Stops and holds are never cleared by rollback or re-registration.

Use the `stop` operation before any stop-time push. Accepted stop/hold commits the
control intent and advances observation, delivery and legacy-admission fences
**before** waiting for prior remote work. The next durable admission and
supervised tool boundary rejects the old authority. A readiness-only hold is
not a supervision hold: it does not authorize cancellation of other work.

Control and status results include `control: {operation, fence, drain,
diagnostic?}`. While the call waits, another status connection sees
`drain: "pending"`. Only `drain: "complete"` establishes local quiescence for
a stop-time push. An unresolved expected-head request remains `pending`;
timeouts, failed cancellation or unavailable accounting return `failed` with
a sanitized diagnostic. Both retain the fence. Retrying the same control
drains the same fence, not a new actor. Release cannot clear a stop, and cannot
clear a hold while its prior drain remains incomplete.

An operation admitted before the fence can still issue or finish its external
request. Abort cannot undo an issued GitHub or provider request. The controller
retains the expected head, request start, accepted/unknown outcome and recovery
observation separately from the fenced writer. A 202 or unchanged head is not
completed mutation. Restart retries accounting, never the stopped PUT or owner
work. It retains request evidence after settlement without advancing a stopped
owner obligation.

The inbox fences queued work immediately. Owned cold RPC activation drains
under its own cross-process lock; live and legacy turns retain their running
identity until their actual terminal event. Missing host/process evidence is
not a successful drain: an unresolved owned activation remains a diagnostic
after restart and blocks replacement activation. Its recorded lifecycle owner
must establish termination before recovery can clear that record. There is no
automatic fallback maintenance on failure. Stop also stops recorded old
services. Merge/close observations retain terminal evidence and leave the due
set. Registration and rollback preserve stops and holds.

A configured legacy currency watcher (`scripts/pr-keep-current.sh` with
`DAILY_DRIVER_PR_SUPERVISOR` set) uses the same accounting while the record is
in shadow. Its private `legacy-bind` entry point derives the identity from the
exact PR URL, verifies the registered task worktree and returns the current
shadow authority epoch. Each `legacy-currency` tick takes the per-PR mutation
guard, reads currency under it, and accounts for a retained request before any
new admission. It admits only for that epoch, unstopped and unheld. A conflict
on a retained head is reported as a conflict on every launch, and an unsettled
request older than 120 seconds is reported for diagnosis, never replayed. A
configured but unregistered PR is refused; it never falls back to the
in-memory route. Admission
commits before the PUT; the outcome is recorded in the same fields. The shell
has no PUT of its own on this route. A superseded epoch fences the watcher; a
new launch binds the current epoch but still honors an outstanding request.
An interrupted admission stays unresolved until positive evidence. Without the
configuration the script keeps its checkout-local route: its admitted expected
head is retained below the checkout's Git common directory under a per-PR
process lock, and a detach or restart observes that request without replaying
it until a changed head, current ancestry or terminal PR settles it.
Unavailable evidence and a conflict on the retained head neither settle the
request nor authorize replay. This local state does not coordinate independent
clones or retroactively account for requests made by older code; unreadable,
malformed or unsafe state exits 4 and permits no update.

After an authorized conflict resolution is pushed, release any explicit hold
and reconcile the same identity; do not create another actor.

The old Omp route still cannot cold-resume an owner after shutdown. Rollback
reports that limitation. No machine-reboot or deployed continuous-availability
claim follows from the transient restart proof; outages remain gaps.

## Opt-in mechanical conflict publication

Clean currency updates still use GitHub's expected-head request. The legacy
watch exits on conflict; it never publishes a resolution. Both legacy and
managed owners use the same `daily_driver_pr_conflict` tool. It does not
install a watch, move the task checkout, or replace selective commit.

Default off. An operator who administers the machine can create
`/etc/daily-driver/pr-conflicts.json` as root. The policy file, Git configuration
and their ancestor directories must not be writable by workers or symlinks.
Keys are lowercase base repository identities; values name the allowed GitHub
logins, allowed head repositories, and a separate trusted Git config file:

```json
{
  "github.com/example/project": {
    "owners": ["operator-login"],
    "heads": ["github.com/example/project"],
    "gitConfig": "/etc/daily-driver/project-merge.gitconfig"
  }
}
```

The Git configuration supplies the committer name and email and any required
signing, hooks and noninteractive, absolute credential helper. Do not copy
credentials into it or configure hooks that execute code from their checkout.
The publisher ignores task checkout Git configuration. Use a trusted executable
for each configured hook, signer and credential helper; hooks that need the
worker's checkout are not eligible. The tool uses the existing Omp execution
approval; a repository grant neither bypasses Omp approval nor overrules an
instruction that forbids this operation. Do not request it while such a
restriction is in effect. Remove the repository entry to revoke the grant.
Do not expect revocation to cancel an already admitted external request.

Only the exact recorded owner and task push destination can proceed. A legacy
owner without a managed record must have one active structured PR watch and
a matching uncancelled undertaking; absence of a provable binding is a refusal.
An owner can first inspect Git-derived stages, then supply every resolution
and inspect the exact patch, tree and ordered parents. Only safely reproducible
text resolutions are eligible. Overlapping edits, ambiguous resolutions and
unsupported conflict types need the existing owner decision route. The preview
is not permission to change the PR, and a stale preview is never republished.

If completion reports an unresolved push, retry completion for the same ID
only to reconcile the recorded commit. Its continued presence in the exact
head branch history also proves delivery. An unchanged tip by itself does not
prove refusal. Do not start a second publication. A
confirmed push returns the merge SHA; resume the current authority and review
and check CI on that head. A later base advance is new currency work. Do not
land or mark ready based on this result.

## Verification

The existing `make check-pr-keep-current` target covers the legacy, shadow,
inbox, active-controller and runtime-tool consumers. Coverage includes lease
expiry, concurrent registration, hints and missed deadlines, fresh acceptance
with in-flight observations, obligation transitions and quiet waits, turn
settlement and dead-owner reclaim, stop/hold races, head changes,
workflow-only CI, conflicts, terminal cleanup, bounded activation failures,
the offline store upgrade, handoff effects, legacy timer restoration and
retransfer. The Omp probes need an installed Omp and are run by hand.
Manual lifecycle proofs do not add recurring CI checks.

An identical deterministic trace compares the active consumer with an explicitly
configured 120-second legacy owner-timer/currency-poll model. The trace has
seven active reconciliations and three agent wakes, against five legacy polls
and five owner wakes. Two event-to-action latencies are 1/1 seconds for active
hint delivery and 119/109 seconds for the legacy timer. These are fixture
results, not production fleet metrics or a claim that every trace saves reads.

Current-head CI and independent review remain separate readiness requirements.
Claude Code and Codex retain their existing honest best-effort routes; this
implementation adds no cross-shutdown guarantee for them.
