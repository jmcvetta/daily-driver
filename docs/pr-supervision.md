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
admitted, and PR supervision tools other than `status` are blocked. A refused
check ends the wait, leaves the owner unbound and notifies; a transient
failure is retried. A missing file is never accepted for an owner that already
has a row.

A delivery's `running` evidence clears only on the run's final extension
`agent_end`. A paused loop (`willContinue`) keeps it. Omp writes the RPC
`agent_end` frame before it runs extension `agent_end` handlers, so
`probe-pr-inbox.py` waits a bounded time for that drain after the frame.
Shutdown never drains it: Omp emits `session_shutdown` before it aborts a
running turn, so shutdown cannot prove the turn ended. A run Omp disposes
without a final `agent_end` therefore leaves its delivery fenced. A stop
drain then reports its timeout, and the delivery is not redelivered on its own.

The bounded `python3 scripts/probe-pr-inbox.py` proof uses an actual transient
systemd user service with `Restart=on-failure`, not an installed watch. It
delivered generation 1 to the already-live owner, then automatically restarted
the controller and resumed the same saved owner for generations 2 and 3.
Duplicate/older generations retained their receipt; generation 4 was stopped
before delivery and caused no provider request. Only the localhost scripted
model ran. The probe also exercises dropped-receipt redelivery.

This resolves the basic host/live-owner delivery primitive, not active PR
supervision. `daily_driver_pr_inbox_receipt` records transport receipt only;
it is not the accepted fresh-GitHub work acknowledgment, readiness, or CI.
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
performs one bounded pass. It holds an exclusive file lock across host work.
The extension registers owner metadata, refreshes its route/heartbeat, admits
one generation, and retries an unreceived delivery at most five times with
bounded exponential backoff. Duplicate and older generations do not reset
that budget. A newer generation fences the old admission. `stop`, `hold` and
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
supersede their older history.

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

## Active controller and owner tools

`scripts/pr-active-supervisor.py` shares the ledger and inbox database.
`run` holds one controller file lease, reconciles due records, and dispatches
cold owner work through a bounded worker pool. A service manager must own its
restart policy; the command does not install or enable a live service.
The configured reconciliation interval is 120 seconds. Event hints can move
the next read earlier, but cannot move the periodic outage deadline.
Missed deadlines and access failures remain durable degraded evidence.

Set `DAILY_DRIVER_PR_SUPERVISOR` to an absolute owner-only database path in an
authorized owner profile. The runtime registers PR creation/body-update results
through `daily_driver_gh_write`. For adoption or another creation route, call
`daily_driver_pr_supervisor_register` with the exact PR URL and task worktree.
Registration retains the original owner, actual task worktree, branch and task
context; another session cannot take control by registering the same identity.
It starts in shadow mode and does not replace existing maintenance.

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

Changed actionable observations coalesce into one generation. The owner tool
`daily_driver_pr_supervisor_acknowledge` makes a complete authoritative GitHub
read and rechecks admission transactionally before it accepts the current
generation. Its returned `observed` evidence is the work input: the owner must
not inventory GitHub first, or act and acknowledge afterward. Each accepted
read also gets an immutable private row in `accepted_observations`, and the
ACK returns its `observationId`. The internal
`ActiveSupervisor.accepted_observation` lookup resolves that reference, for
the same PR identity only, to the exact snapshot with its authority epoch,
generation and read/accept times after later polling, acceptances or restart;
no owner tool or CLI command reads it yet. Rows are kept; this slice adds no
retention rule. `ack_evidence` keeps only the latest accepted read. Rejection
grants no authority and stores no evidence. An accepted read is not
completion, independent review, green CI or readiness; a later decision or
mutation boundary still needs applicable fresh evidence. Changed heads,
stopped/held actors and superseded admissions reject stale work. Delivery
attempts and failures before admission share a bounded retry budget; missing
context or activation failures cannot spawn a new process forever.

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
The bounded `scripts/probe-omp-child-resumption.py` proof also exercises
legacy authorization on the inbox's real SQLite connection. A current queued
or running token allows its next tool; a separate connection that stops or
holds the record, transfers the authority, removes its row, or changes its
token or epoch denies the next tool boundary. A tool call in a session without
a supervised legacy token receives no guard.

### Deliberate recovery rebinding

The recorded live owner uses `daily_driver_pr_supervisor_control` with
operation `rebind`, the exact PR identity and a nonempty reason. The control
verifies the saved session header, agent binding and live process before
updating execution metadata. A parent carrier must also prove the full saved
parent/child chain; it updates its own route, not the child's identity or route.
While degraded, the inbox retains its process heartbeat but admits no work.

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
retirement belongs only to the transfer/rollback procedure below, not generic
recovery. If recovery is unsafe or unavailable, report the exact state or
capability gap; continue any independent repair or readiness work permitted by
the original assignment and existing current-head CI/review gate.

Runtime timers still stop at session shutdown; this recovery rule adds no
cross-shutdown agent guarantee. A service cannot resume an agent by itself.
Active-supervisor transfer remains explicit and per-PR: retain old maintenance
until the authorized transfer completes, and use its control, drain and
rollback route rather than legacy recovery. Holds and stops remain fenced.

### Transfer, rollback and stop

After the authorized controller is running, use
`daily_driver_pr_supervisor_control` with operation `transfer`, the exact
identity, every owned legacy service name and the live owner-reminder IDs.
Drain queued owner work first. The tool persists rollback identity before
cancelling timers, fences old pending wakes, verifies/stops the old services,
takes fresh GitHub state and activates the new authority. A missing controller,
unknown timer, stop, hold or running admitted legacy wake prevents activation.
An incomplete transfer retains the recovery record; do not start a second owner.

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

Use operation `stop` before any stop-time push. Accepted stop/hold commits the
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
configuration the script keeps its in-memory route and that route's limits.

After an authorized conflict resolution is pushed, release any explicit hold
and reconcile the same identity; do not create another actor.

The old Omp route still cannot cold-resume an owner after shutdown. Rollback
reports that limitation. No machine-reboot or deployed continuous-availability
claim follows from the transient restart proof; outages remain gaps.

## Verification

The existing `make check-pr-keep-current` target covers the legacy, shadow,
inbox, active-controller and runtime-tool consumers. Coverage includes lease
expiry, concurrent registration, hints and missed deadlines, fresh ACKs,
stop/hold races, head changes, workflow-only CI, conflicts, terminal cleanup,
bounded activation failures, legacy timer restoration and retransfer.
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
