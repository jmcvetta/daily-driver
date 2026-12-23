# Remembrancer v1

## Purpose

Remembrancer (`rmb`, pronounced “rem-bee”) helps an Omp agent remember work
it owns. If a CI notification never arrives, the agent still learns about a
failure that needs its attention. An unchanged, healthy wait costs no model
turn. The operator can see what is outstanding and whether the right agent
received the message.

**The obligation survives Omp shutdown. The process does not.** Nothing in
`rmb` starts Omp. On return the owner needs today's facts, not a replay of
yesterday's timers.

The requirement text in this document is authoritative for intended behavior
and acceptance. This brief and the overview diagram explain structure only;
they never replace or override the requirements.

## Overview

```mermaid
flowchart TD
    T[Timer, event or owner resume] --> S[Select obligations from local data]
    S -->|Nothing due| W[Wait in Omp]
    S -->|Check needed| E[Examine external state]
    E -->|Unavailable| U[Record the gap and retry time]
    E -->|Healthy wait| W
    E -->|Attention needed| R[Create or reuse a remembrance]
    U -->|New loss of coverage| R
    U -->|Already reported| W
    R --> I[Intone to the live owner]
    I --> W
```

The diagram shows a normal wait. The requirements below govern decisions,
including interruptions, controls and discharge. Each requirement has a
stable `RMB-…` identifier and ends with its own **Acceptance criteria** block
carrying the matching `AC-…` identifier. Both identifiers stay stable across
editorial changes; descriptive titles may improve.

## Vocabulary

| Term | Meaning |
| --- | --- |
| **Obligation** | A continuing responsibility represented by persisted data ([RMB-OBLIGATION](#obligation-identity-and-lifecycle-rmb-obligation)). |
| **Examination** | The act of checking something external to `rmb` ([RMB-EXTERNAL](#scheduling-versus-examination-rmb-external)). |
| **Remembrance** | A message bringing an obligation to its owner's attention. |
| **Intonation** | Communicating a remembrance. |
| **Discharge** | Ending an obligation ([RMB-CONTROL](#holds-stops-handoff-and-discharge-rmb-control)). |
| **Scheduling** | Reading the clock, selecting due obligations, inspecting stored results and calculating a retry time — local work, not examination ([RMB-EXTERNAL](#scheduling-versus-examination-rmb-external)). |

## Obligations and evidence

### Obligation identity and lifecycle (RMB-OBLIGATION)

Identify an obligation by workflow, repository, subject, responsibility and
run. Record its owner, scope, authority references, next action or wait
condition, next due time, relevant evidence and controls. For a child owner
include the parent binding and role, not just the session ID. Repeated
registration of the same work must not create another owner or erase a stop.

An examination need not produce a remembrance. The same remembrance can be
intoned more than once. Neither intonation nor receipt discharges the
obligation or grants permission to act.

**Acceptance criteria (AC-OBLIGATION)**

- Register the same PR responsibility twice, acknowledge a remembrance and reopen the store. There is one outstanding obligation with the same owner.
- Another owner's registration cannot take it over.

### Scheduling versus examination (RMB-EXTERNAL)

Reading the clock, selecting due obligations, inspecting stored results and
calculating a retry time are **scheduling, not examination**. An examination
reads current evidence from an external source, such as GitHub for a PR or
Omp for a worker. It is an action, not a stored object. Persist the result
and its time on the obligation, not a queue of examinations.

An event can bring a check forward but cannot postpone the deadline that
covers a lost event. Batch reads of shared facts. Keep remote reads outside
storage transactions. Before applying a result, check that the owner, scope,
revision and controls still match the request. Discard obsolete results.

**Acceptance criteria (AC-EXTERNAL)**

- Select three overdue obligations twice with external reads disabled. No examination has occurred, no last-success time has advanced and no owner has been contacted.
- Now check the corresponding PR on GitHub. Only obligations covered by that evidence can record a successful examination.

### Live-owner deadlines and resume (RMB-DEADLINE)

Only a live Omp owner runs `rmb` for its obligations. Omp supplies a single
session timer for the earliest deadline `rmb` returns. The timer carries no
independent scheduling policy. On shutdown or loss of the owner connection,
end its `rmb` processing, including outstanding local probes. Leave no daemon,
system timer, detached examiner or intonation retry behind. Do not start or
resume headless Omp, directly or through another component, even to reach a
child or for work authorized to run unattended.

Session exit is neither a stop instruction nor discharge. When the same owner
returns, select overdue obligations and check each once against current facts.
Revalidate pending remembrances before intonation. Do not replay missed
intervals. A different live session continues its own work only.

**Acceptance criteria (AC-DEADLINE)**

- Close Omp during CI, drop the completion event and advance through three deadlines. There is no surviving `rmb` process for that owner, external poll, Omp launch or provider request from `rmb`. Repeat with abrupt owner loss.
- On owner resume, one current examination suffices. A still-relevant failure produces one remembrance; a resolved failure produces no stale message. Duplicate late hints do not create more copies.

### Fresh evidence and quiet intervals (RMB-EVIDENCE)

For a PR distinguish branch currency, review and landing. Check the current
head and actual live base tip, not only the base recorded on the PR. Reject
a comparison if the base moves during the read. Evaluate check runs, commit
statuses and workflow runs for the relevant head. Service exit, timeout,
missing checks and old green results cannot prove success. A head or base
change invalidates evidence that depended on it. An unavailable or incomplete
read means **unknown**, not unchanged. Show the failure separately from the
last successful result and retry with bounded backoff.

Keep healthy CI waits at 120 seconds and epic waits at 600 seconds. For other
unchanged PR waits double the interval from 120 seconds up to 1,800 seconds.
Honor earlier deadlines. Reset on material change. An unchanged healthy wait
requires no intonation. Report a new loss of coverage once, without repeated
model turns for the same unresolved condition.

**Acceptance criteria (AC-EVIDENCE)**

- Keep CI pending and healthy for two intervals: zero provider requests.
- Move the base during the next comparison, then deny the next read. Neither result counts as current or advances the last successful examination.
- Restore access: check the new base and relevant head before reporting the current condition.

### Epic child coverage (RMB-EPIC)

Track the coordinator's responsibility for the epic and each open child.
Check the current graph, worker identities, relevant PRs, capacity and holds.
A live job covers only its own child. An open blocker delays the dependent
child. A runnable child with neither an owner nor an evidenced constraint
needs the coordinator's attention. A missing worker result is not authority
to start a replacement. An absent PR alone does not prove a research child
has stalled.

**Acceptance criteria (AC-EPIC)**

- A is running, B depends on A and C is unassigned with capacity free. Intone about C without waiting for A.
- Drop A's completion event. At the deadline, check the graph and jobs; B remains blocked until its blocker actually closes.
- An empty child list alone does not discharge the epic.

## Ownership and control

### Verified owner and receipts (RMB-OWNER)

Omp verifies the live session, role, parent binding and lease. It owns native
message delivery and cancellation. `rmb` supplies the remembrance, its identity
and the obligation revision. Recheck them against current ownership and controls
at delivery. Coalesce duplicate hints and give pending user input priority.

A queue entry, process heartbeat or acknowledgment by the parent is not a
receipt from the child. Record receipt only for the matching remembrance and
admitted owner. The authorized agent decides and performs the substantive
work under its existing instructions.

**Acceptance criteria (AC-OWNER)**

- Try an unrelated session and a matching session ID in the wrong role. Neither receives the message or incurs a model turn.
- Return the correct owner while the condition still holds. Its receipt ends retries of that remembrance, not the obligation.
- A stale receipt cannot acknowledge a newer message.

### Interruption and bounded retries (RMB-INTERRUPT)

Persist the attempt and running state before admitting work. After interruption,
resolve whether the prior turn is still running before retrying. Silence,
shutdown and a stale heartbeat are insufficient proof of termination. While
execution is uncertain, retain the diagnostic and do not start a competing
turn.

Retry an unreceived, still-relevant remembrance only with the live owner,
with bounded backoff and at most five attempts in all. Duplicate hints and
restart do not replenish that budget. Exhaustion is visible, not discharge.
Never repeat an uncertain external mutation to recover a lost receipt.

**Acceptance criteria (AC-INTERRUPT)**

- Lose a receipt, interrupt the owner during a request and deliver a late hint. No overlapping turn starts.
- After confirmed termination and owner return, a retry uses the same remembrance.
- Lose every receipt: the sixth attempt is refused, including after restart, and the operator can see the reason.

### Holds, stops, handoff and discharge (RMB-CONTROL)

A hold suspends only the affected scope. Release rechecks current facts and
cannot clear a stop. Stop immediately prevents new work for that run; retain
any action already in flight until its outcome is known. Ignore callbacks
from an earlier owner or stopped run.

A verified handoff changes the owner without losing the obligation.
Discharge requires evidence of completion or explicit termination. A PR
ready for review is still open; verified merge or closure ends PR maintenance.
Epic completion requires the coordinated outcome.

**Acceptance criteria (AC-CONTROL)**

- Hold landing only: an unrelated CI failure still warrants attention.
- Stop before delivery: no request starts.
- Stop during a request: reject the late receipt and retain the unresolved effect.
- Release, re-registration, resume and rollback cannot revive the run or repeat the request.

## Interface, installation and migration

### Command interface and inspection (RMB-INTERFACE)

Use one Rust executable and crate named `rmb`. The Omp extension invokes it
through a private, versioned standard-input/output interface. The extension
binds the caller; agents cannot supply their own proof of identity. Requests
identify the operation and scope. Changes to existing obligations name the
expected revision. Return the resulting revision, next due time, any required
intonation and a diagnostic for a refused or incomplete operation.

Support registration, changes to the owner's action or wait, examination,
receipt, scoped hold and release, stop, transfer, discharge and read-only
inspection. Omp provides live job and service facts; GitHub is authoritative
for remote facts.

Inspection shows:

- owner
- scope
- coverage
- last successful examination
- next due time
- reason for attention
- latest attempt and receipt
- evidenced action
- controls
- failures

Distinguish unknown from absent. Inspection neither examines nor schedules work.

**Acceptance criteria (AC-INTERFACE)**

- Inspect a healthy wait, an overdue obligation, a failed read and an unreceived remembrance. The four states are distinguishable without external requests or state changes.
- With two changes to one obligation based on the same revision, only the first can commit.
- Reject an incompatible client without changing data.

### Retirement, installation and transfer (RMB-RETIREMENT)

**Retirement boundary**

For each adopted obligation, `rmb` replaces journal-based scheduling, PR and
review reminders, independent CI and epic backstops, and the managed
controller's scheduling and intonation retry decisions. Keep Omp's session
journal for native evidence, not as another source of due times. Native
results may signal a change but cannot independently intone for the same work.
Keep branch updates with the authorized executor.

`rmb` does not update branches, decide readiness, dispatch workers, merge PRs
or close issues. Unrelated reminders, other harnesses and work not transferred
are unaffected.

**Storage, build and installation**

- Store obligations in an owner-only SQLite store outside Git and the plugin cache.
- Store references, not credentials or protected instructions.
- Ship the Rust source with Daily Driver.
- Build from the locked release at installation, not during session startup.
- Install the versioned binary outside the replaceable cache.
- Check compatibility before switching versions.
- A missing binary or unreadable store must surface a coverage gap, not start another scheduler.

**Transfer, upgrade and rollback**

- Compare the old and new decisions read-only before an authorized transfer.
- Inventory the old actors, prevent new admissions, account for in-flight work, then switch authority once.
- Preserve identity, deadlines, holds, stops, retry budgets, receipts and unresolved effects.
- An incomplete inventory prevents the switch.

Upgrade state under exclusive access with a recoverable backup. On
rollback preserve newer controls and outcomes; never restore a stale snapshot
as live authority or enable headless recovery through `rmb`.

**Acceptance criteria (AC-RETIREMENT)**

- Exercise an ordinary PR, a managed PR and an epic with disposable owners and a local provider. Interrupt transfer before and after the switch. At no point can two schedulers intone for the same obligation.
- Verify that restarting or rolling back after a stop preserves it.
- An incompatible upgrade leaves the prior state readable.
- No live work or credentials are required for these cases.
