# Remembrancer v1

Remembrancer (`rmb`, pronounced “rem-bee”) keeps track of unfinished work
for an Omp agent. It tells the agent when something needs attention. The
operator can see what is outstanding and whether the right agent received
the message.

**The obligation survives shutdown. The process does not.** `rmb` never
starts Omp.

## A missed CI notification

An agent is waiting for checks on a pull request. Omp closes, the checks
fail, and the notification never arrives. Three deadlines pass.

- **While Omp is closed**, `rmb` does nothing. It does not poll GitHub or
  start a session.
- **When the same owner returns**, `rmb` checks the current pull request
  once. It does not replay the three missed deadlines.
- **If the failure still needs attention**, the owner gets one message.
  If the failure has cleared, the owner gets no stale message. An unchanged,
  healthy wait costs no model turn.

Receiving the message is not the same as finishing the work. The agent
still owns the pull request and acts only under its existing authority.

## How a live session works

```mermaid
flowchart TD
    T[Deadline, event or owner return] --> S[Select due work from local records]
    S -->|Nothing due| W[Wait in Omp]
    S -->|Check due| E[Check GitHub or Omp]
    E -->|Healthy wait| W
    E -->|Read incomplete| U[Record unknown state and retry time]
    U -->|Gap already reported| W
    U -->|New coverage gap| R[Create or reuse a message]
    E -->|Action needed| R
    R --> I[Omp delivers to the verified live owner]
```

| Term | Meaning in the CI example |
| --- | --- |
| **Obligation** | The continuing responsibility to maintain the PR, stored across sessions. |
| **Scheduling** | Using the clock and local records to decide when a check is due. |
| **Examination** | Checking the PR on GitHub. The check is an action; its result is data. |
| **Remembrance** | The message that brings the failure to the owner's attention. |
| **Intonation** | Communicating that message. One message can take several delivery attempts. |
| **Receipt** | Evidence that the intended owner received that particular message. |
| **Discharge** | Ending the obligation, for example after verifying that the PR merged. |

## Requirements and acceptance criteria

The requirements and their paired acceptance criteria below are authoritative.
The example and diagram illustrate them but do not replace them.

### How to read the identifiers

Labels such as `RMB-CONTROL` are **reference IDs for this specification**,
not commands or terms used by the application. They work like section
numbers that stay the same when a section moves or its title changes.

- **`RMB` stands for Remembrancer.** An implementation task cites a requirement
  such as [`RMB-CONTROL`](#rmb-control) to say what the software must do.
  For example, a stop must prevent new work for that run.
- **`AC` stands for acceptance criteria.** A reviewer uses the matching
  [`AC-CONTROL`](#ac-control) to check the behavior. For example, stop the
  run before delivery and verify that no request starts.

The shared suffix (`CONTROL` here) pairs the rule with its checks.

### Find a requirement

| Question | Go to |
| --- | --- |
| What survives shutdown? | [Obligation records](#rmb-obligation) · [Deadlines and resume](#rmb-deadline) |
| When is a check needed? | [Scheduling and examination](#rmb-external) · [PR evidence and intervals](#rmb-evidence) · [Epic children](#rmb-epic) |
| Who can act? | [Owner and receipts](#rmb-owner) · [Interrupted delivery](#rmb-interrupt) · [Holds, stops and discharge](#rmb-control) |
| How does Omp use `rmb`? | [Commands and inspection](#rmb-interface) · [Installation and transfer](#rmb-retirement) |

## Obligations and evidence

### <a name="rmb-obligation"></a>Obligation identity and lifecycle (RMB-OBLIGATION)

| Part of the record | What to store |
| --- | --- |
| Identity | Workflow, repository, subject, responsibility and run. |
| Ownership | Owner, scope and authority references. For a child owner, include the parent binding and role, not just the session ID. |
| Next step | Next action or wait condition, and next due time. |
| Basis for decisions | Relevant evidence and controls. |

Repeated registration of the same work must not create another owner or
erase a stop. An examination need not produce a remembrance. The same
remembrance can be intoned more than once. **Neither intonation nor receipt
discharges the obligation or grants permission to act.**

> **<a name="ac-obligation"></a>Acceptance criteria (AC-OBLIGATION)**
>
> - Register the same PR responsibility twice, acknowledge a remembrance and
>   reopen the store. There is one outstanding obligation with the same owner.
> - Another owner's registration cannot take it over.

### <a name="rmb-deadline"></a>Live-owner deadlines and resume (RMB-DEADLINE)

**While connected.** Only a live Omp owner runs `rmb` for its obligations.
Omp supplies a single session timer for the earliest deadline `rmb` returns.
The timer carries no independent scheduling policy.

**On shutdown or loss of the owner connection.** End that owner's `rmb`
processing, including outstanding local probes. Leave no daemon, system timer,
detached examiner or intonation retry behind. Do not start or resume headless
Omp, directly or through another component, even to reach a child or for work
authorized to run unattended.

**On return.** Session exit is neither a stop instruction nor discharge.
When the same owner returns, select overdue obligations and check each once
against current facts. Revalidate pending remembrances before intonation.
Do not replay missed intervals. A different live session continues its own
work only.

> **<a name="ac-deadline"></a>Acceptance criteria (AC-DEADLINE)**
>
> - Close Omp during CI, drop the completion event and advance through three
>   deadlines. There is no surviving `rmb` process for that owner, external
>   poll, Omp launch or provider request from `rmb`. Repeat with abrupt owner loss.
> - On owner resume, one current examination suffices. A still-relevant failure
>   produces one remembrance; a resolved failure produces no stale message.
>   Duplicate late hints do not create more copies.

### <a name="rmb-external"></a>Scheduling versus examination (RMB-EXTERNAL)

- **Scheduling uses local data.** Reading the clock, selecting due obligations,
  inspecting stored results and calculating a retry time are not examinations.
- **An examination is an action, not a stored object.** Check an external
  source for current evidence, such as GitHub for a PR or Omp for a worker.
  Persist the result and its time on the obligation, not a queue of examinations.

An event can bring a check forward but cannot postpone the deadline that
covers a lost event. Batch reads of shared facts. Keep remote reads outside
storage transactions. Before applying a result, check that the owner, scope,
revision and controls still match the request. Discard obsolete results.

> **<a name="ac-external"></a>Acceptance criteria (AC-EXTERNAL)**
>
> 1. Select three overdue obligations twice with external reads disabled.
>    No examination has occurred, no last-success time has advanced and no
>    owner has been contacted.
> 2. Now check the corresponding PR on GitHub. Only obligations covered by
>    that evidence can record a successful examination.

### <a name="rmb-evidence"></a>Fresh evidence and quiet intervals (RMB-EVIDENCE)

For a PR, distinguish branch currency, review and landing.

- **Branch comparison.** Check the current head and actual live base tip,
  not only the base recorded on the PR. Reject a comparison if the base moves
  during the read. A head or base change invalidates evidence that depended on it.
- **CI result.** Evaluate check runs, commit statuses and workflow runs for
  the relevant head. Service exit, timeout, missing checks and old green
  results cannot prove success.
- **Missing evidence.** An unavailable or incomplete read means **unknown**,
  not unchanged. Show the failure separately from the last successful result
  and retry with bounded backoff.

| Wait | Interval |
| --- | --- |
| Healthy CI | 120 seconds |
| Epic | 600 seconds |
| Other unchanged PR waits | Start at 120 seconds. Double up to 1,800 seconds. |

Honor earlier deadlines. Reset on material change. An unchanged healthy wait
requires no intonation. Report a new loss of coverage once, without repeated
model turns for the same unresolved condition.

> **<a name="ac-evidence"></a>Acceptance criteria (AC-EVIDENCE)**
>
> 1. Keep CI pending and healthy for two intervals: zero provider requests.
> 2. Move the base during the next comparison, then deny the next read.
>    Neither result counts as current or advances the last successful examination.
> 3. Restore access: check the new base and relevant head before reporting
>    the current condition.

### <a name="rmb-epic"></a>Epic child coverage (RMB-EPIC)

Track the coordinator's responsibility for the epic and **each open child**.
Check the current graph, worker identities, relevant PRs, capacity and holds.

- A live job covers only its own child. An open blocker delays the dependent child.
- A runnable child with neither an owner nor an evidenced constraint needs
  the coordinator's attention.
- A missing worker result is not authority to start a replacement. An absent
  PR alone does not prove a research child has stalled.

> **<a name="ac-epic"></a>Acceptance criteria (AC-EPIC)**
>
> - A is running, B depends on A and C is unassigned with capacity free.
>   Intone about C without waiting for A.
> - Drop A's completion event. At the deadline, check the graph and jobs;
>   B remains blocked until its blocker actually closes.
> - An empty child list alone does not discharge the epic.

## Ownership and control

### <a name="rmb-owner"></a>Verified owner and receipts (RMB-OWNER)

| Actor | Responsibility |
| --- | --- |
| `rmb` | Supply the remembrance, its identity and the obligation revision. |
| Omp | Verify the live session, role, parent binding and lease. Handle native delivery and cancellation. |
| Authorized agent | Decide and perform the substantive work under its existing instructions. |

At delivery, recheck the remembrance, its identity and the obligation revision
against current ownership and controls. Coalesce duplicate hints and give
pending user input priority.

Record receipt only for the matching remembrance and admitted owner.
A queue entry, process heartbeat or acknowledgment by the parent is **not a
receipt from the child**.

> **<a name="ac-owner"></a>Acceptance criteria (AC-OWNER)**
>
> - Try an unrelated session and a matching session ID in the wrong role.
>   Neither receives the message or incurs a model turn.
> - Return the correct owner while the condition still holds. Its receipt
>   ends retries of that remembrance, not the obligation.
> - A stale receipt cannot acknowledge a newer message.

### <a name="rmb-interrupt"></a>Interruption and bounded retries (RMB-INTERRUPT)

**Before admitting work**, persist the attempt and running state.

**After interruption**, resolve whether the prior turn is still running
before retrying. Silence, shutdown and a stale heartbeat are insufficient
proof of termination. While execution is uncertain, retain the diagnostic
and do not start a competing turn. Never repeat an uncertain external
mutation to recover a lost receipt.

**Retry** only if the owner is live and the remembrance is still relevant
and unreceived. Use bounded backoff and **at most five attempts in all**. Duplicate
hints and restart do not replenish that budget. Exhaustion is visible, not
discharge.

> **<a name="ac-interrupt"></a>Acceptance criteria (AC-INTERRUPT)**
>
> - Lose a receipt, interrupt the owner during a request and deliver a late
>   hint. No overlapping turn starts.
> - After confirmed termination and owner return, a retry uses the same remembrance.
> - Lose every receipt: the sixth attempt is refused, including after restart,
>   and the operator can see the reason.

### <a name="rmb-control"></a>Holds, stops, handoff and discharge (RMB-CONTROL)

| Control | Effect |
| --- | --- |
| Hold | Suspend only the affected scope. |
| Release | Recheck current facts. Release cannot clear a stop. |
| Stop | Immediately prevent new work for that run. Retain any action already in flight until its outcome is known. |
| Verified handoff | Change the owner without losing the obligation. |
| Discharge | End the obligation only with evidence of completion or explicit termination. |

Ignore callbacks from an earlier owner or stopped run. A PR ready for review
is still open; verified merge or closure ends PR maintenance. Epic completion
requires the coordinated outcome.

> **<a name="ac-control"></a>Acceptance criteria (AC-CONTROL)**
>
> - Hold landing only: an unrelated CI failure still warrants attention.
> - Stop before delivery: no request starts.
> - Stop during a request: reject the late receipt and retain the unresolved effect.
> - Release, re-registration, resume and rollback cannot revive the run or
>   repeat the request.

## Interface, installation and migration

### <a name="rmb-interface"></a>Command interface and inspection (RMB-INTERFACE)

Use one Rust executable and crate named `rmb`. The Omp extension invokes it
through a private, versioned standard-input/output interface. Omp provides
live job and service facts; GitHub is authoritative for remote facts.

- **Caller.** The extension binds the caller; agents cannot supply their own
  proof of identity.
- **Request.** Identify the operation and scope. Changes to existing
  obligations name the expected revision.
- **Response.** Return the resulting revision, next due time, any required
  intonation and a diagnostic for a refused or incomplete operation.

Support registration, changes to the owner's action or wait, examination,
receipt, scoped hold and release, stop, transfer, discharge and read-only
inspection.

**Inspection neither examines nor schedules work.** Distinguish unknown
from absent. Show the following information:

| Operator question | Inspection fields |
| --- | --- |
| Who owns the work? | Owner, scope and controls |
| Is it being checked? | Coverage, last successful examination and next due time |
| Why does it need attention? | Reason for attention and failures |
| What happened after notification? | Latest attempt and receipt, and evidenced action |

> **<a name="ac-interface"></a>Acceptance criteria (AC-INTERFACE)**
>
> - Inspect a healthy wait, an overdue obligation, a failed read and an
>   unreceived remembrance. The four states are distinguishable without
>   external requests or state changes.
> - With two changes to one obligation based on the same revision, only the
>   first can commit.
> - Reject an incompatible client without changing data.

### <a name="rmb-retirement"></a>Retirement, installation and transfer (RMB-RETIREMENT)

#### What `rmb` replaces

For each adopted obligation, `rmb` replaces journal-based scheduling, PR and
review reminders, independent CI and epic backstops, and the managed
controller's scheduling and intonation retry decisions.

Keep Omp's session journal for native evidence, not as another source of due
times. Native results may signal a change but cannot independently intone for
the same work. Keep branch updates with the authorized executor.

`rmb` does not update branches, decide readiness, dispatch workers, merge PRs
or close issues. Unrelated reminders, other harnesses and work not transferred
are unaffected.

#### Storage and installation

- **Storage.** Store obligations in an owner-only SQLite store outside Git
  and the plugin cache. Store references, not credentials or protected instructions.
- **Build.** Ship the Rust source with Daily Driver. Build from the locked
  release at installation, not during session startup.
- **Installation.** Install the versioned binary outside the replaceable
  cache. Check compatibility before switching versions.
- **Failure.** A missing binary or unreadable store must surface a coverage
  gap, not start another scheduler.

#### Transfer, upgrade and rollback

1. Compare the old and new decisions read-only before an authorized transfer.
2. Inventory the old actors. **An incomplete inventory prevents the switch.**
3. Prevent new admissions and account for in-flight work.
4. Switch authority once. Preserve identity, deadlines, holds, stops, retry
   budgets, receipts and unresolved effects.

Upgrade state under exclusive access with a recoverable backup. On rollback
preserve newer controls and outcomes; never restore a stale snapshot as live
authority or enable headless recovery through `rmb`.

> **<a name="ac-retirement"></a>Acceptance criteria (AC-RETIREMENT)**
>
> Exercise an ordinary PR, a managed PR and an epic with disposable owners
> and a local provider. No live work or credentials are required for these cases.
>
> - Interrupt transfer before and after the switch. At no point can two
>   schedulers intone for the same obligation.
> - Verify that restarting or rolling back after a stop preserves it.
> - An incompatible upgrade leaves the prior state readable.
