# Remembrancer v1

Remembrancer (`rmb`, pronounced “rem-bee”) keeps track of unfinished work
for an Omp agent. It tells the agent when something needs attention. The
operator can see what is outstanding and whether the right agent received
the message.

**The obligation survives shutdown. The process does not.** `rmb` never
starts Omp.

## Table of contents

- [Example](#example)
  - [A missed CI notification](#a-missed-ci-notification)
- [How a live session works](#how-a-live-session-works)
- [Lexicon](#lexicon)
- [Requirements and acceptance criteria](#requirements-and-acceptance-criteria)
  - [Format key](#format-key)
  - [Find a requirement](#find-a-requirement)
- [Obligations and evidence](#obligations-and-evidence)
  - [Obligation identity and lifecycle](#rmb-req-obligation) · [Criteria](#rmb-crit-obligation)
  - [Live-owner deadlines and resume](#rmb-req-deadline) · [Criteria](#rmb-crit-deadline)
  - [Scheduling versus examination](#rmb-req-external) · [Criteria](#rmb-crit-external)
  - [Examination repertoire](#rmb-req-repertoire) · [Criteria](#rmb-crit-repertoire)
  - [Fresh evidence and quiet intervals](#rmb-req-evidence) · [Criteria](#rmb-crit-evidence)
  - [Epic child coverage](#rmb-req-epic) · [Criteria](#rmb-crit-epic)
- [Ownership and control](#ownership-and-control)
  - [Verified owner and receipts](#rmb-req-owner) · [Criteria](#rmb-crit-owner)
  - [Interruption and bounded retries](#rmb-req-interrupt) · [Criteria](#rmb-crit-interrupt)
  - [Holds, stops, handoff and discharge](#rmb-req-control) · [Criteria](#rmb-crit-control)
- [Interface, installation and migration](#interface-installation-and-migration)
  - [Command interface and inspection](#rmb-req-interface) · [Criteria](#rmb-crit-interface)
  - [Retirement, installation and transfer](#rmb-req-retirement) · [Criteria](#rmb-crit-retirement)
    - [What `rmb` replaces](#what-rmb-replaces)
    - [Storage and installation](#storage-and-installation)
    - [Transfer, upgrade and rollback](#transfer-upgrade-and-rollback)

## Example

### A missed CI notification

An agent is waiting for checks on a pull request. Omp closes, the checks
fail, and the notification never arrives. Three deadlines pass.

- **While Omp is closed**, `rmb` does nothing. It does not poll GitHub or
  start a session.
- **When the same owner returns**, `rmb` considers the obligation once,
  not once per missed deadline. In that single Considerance, it checks
  the current PR head and the CI results for that head.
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
    S -->|For each due obligation| C[Begin one Considerance]
    C -->|Examination| E[Check GitHub or Omp]
    E -->|Healthy wait| W
    E -->|Read incomplete| U[Record unknown state and retry time]
    U -->|Gap already reported| W
    U -->|New coverage gap| R[Create or reuse a message]
    E -->|Action needed| R
    R --> I[Omp delivers to the verified live owner]
```

## Lexicon

| Term | Meaning in the CI example |
| --- | --- |
| **Obligation** | The continuing responsibility to maintain the PR, stored across sessions. |
| **Scheduling** | Using the clock and local records to decide when an obligation is due for consideration. |
| **Considerance** | A single assessment of one obligation to decide whether anything needs attention. |
| **Examination** | A read-only action in which Remembrancer checks an external resource for current facts, such as the CI results on GitHub. |
| **Remembrance** | The message that brings the failure to the owner's attention. |
| **Intonation** | Communicating that message. One message can take several delivery attempts. |
| **Receipt** | Evidence that the intended owner received that particular message. |
| **Discharge** | Ending the obligation, for example after verifying that the PR merged. |

## Requirements and acceptance criteria

The requirements and their paired acceptance criteria below are authoritative.
The example and diagram illustrate them but do not replace them.

### Format key

| Document element | Stable ID | What it specifies | Example |
| --- | --- | --- | --- |
| Section heading | `RMB-REQ-<topic>` | **Requirement:** what the implementation must do. | [`RMB-REQ-CONTROL`](#rmb-req-control) |
| Acceptance subheading | `RMB-CRIT-<topic>` | **Acceptance criteria:** how to verify the requirement. | [`RMB-CRIT-CONTROL`](#rmb-crit-control) |

`RMB` identifies Remembrancer. A shared `<topic>` pairs each requirement
with its criteria. Tasks and reviews can cite these IDs even when headings change.

### Find a requirement

| Question | Go to |
| --- | --- |
| What survives shutdown? | [Obligation records](#rmb-req-obligation) · [Deadlines and resume](#rmb-req-deadline) |
| What can Remembrancer examine? | [Examination repertoire](#rmb-req-repertoire) |
| When is a check needed? | [Scheduling and examination](#rmb-req-external) · [PR evidence and intervals](#rmb-req-evidence) · [Epic children](#rmb-req-epic) |
| Who can act? | [Owner and receipts](#rmb-req-owner) · [Interrupted delivery](#rmb-req-interrupt) · [Holds, stops and discharge](#rmb-req-control) |
| How does Omp use `rmb`? | [Commands and inspection](#rmb-req-interface) · [Installation and transfer](#rmb-req-retirement) |

## Obligations and evidence

### <a name="obligation-identity-and-lifecycle-rmb-obligation"></a><a name="rmb-obligation"></a><a name="rmb-req-obligation"></a>Obligation identity and lifecycle (RMB-REQ-OBLIGATION)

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

#### <a name="ac-obligation"></a><a name="rmb-crit-obligation"></a>Acceptance criteria (RMB-CRIT-OBLIGATION)

- Register the same PR responsibility twice, acknowledge a remembrance and
  reopen the store. There is one outstanding obligation with the same owner.
- Another owner's registration cannot take it over.

### <a name="live-owner-deadlines-and-resume-rmb-deadline"></a><a name="rmb-deadline"></a><a name="rmb-req-deadline"></a>Live-owner deadlines and resume (RMB-REQ-DEADLINE)

**While connected.** Only a live Omp owner runs `rmb` for its obligations.
Omp supplies a single session timer for the earliest deadline `rmb` returns.
The timer carries no independent scheduling policy.

**On shutdown or loss of the owner connection.** End that owner's `rmb`
processing, including outstanding local probes. Leave no daemon, system timer,
detached examiner or intonation retry behind. Do not start or resume headless
Omp, directly or through another component, even to reach a child or for work
authorized to run unattended.

**On return.** Session exit is neither a stop instruction nor discharge.
When the same owner returns, consider each overdue obligation once
using current facts. Revalidate pending remembrances before intonation.
Do not replay missed intervals. A different live session continues its own
work only.

#### <a name="ac-deadline"></a><a name="rmb-crit-deadline"></a>Acceptance criteria (RMB-CRIT-DEADLINE)

- Close Omp during CI, drop the completion event and advance through three
  deadlines. There is no surviving `rmb` process for that owner, external
  poll, Omp launch or provider request from `rmb`. Repeat with abrupt owner loss.
- On owner resume, verify one Considerance of the obligation, not three.
  A still-relevant failure produces one remembrance; a resolved
  failure produces no stale message. Duplicate late hints do not create
  more copies.

### <a name="scheduling-versus-examination-rmb-external"></a><a name="rmb-external"></a><a name="rmb-req-external"></a>Scheduling versus examination (RMB-REQ-EXTERNAL)

- **Scheduling uses local data.** Reading the clock, selecting due obligations,
  inspecting stored results and calculating a retry time are not examinations.
- **A Considerance concerns one obligation.** Decide what it needs now.
  A Considerance can involve several examinations without producing a
  remembrance.
- **An examination is an action, not a stored object.** Check an external
  source for current evidence, such as GitHub for a PR or Omp for a worker.
  Persist the result and its time on the obligation, not a queue of examinations.

An event can bring a check forward but cannot postpone the deadline that
covers a lost event. Batch reads of shared facts. Keep remote reads outside
storage transactions. Before applying a result, check that the owner, scope,
revision and controls still match the request. Discard obsolete results.

#### <a name="ac-external"></a><a name="rmb-crit-external"></a>Acceptance criteria (RMB-CRIT-EXTERNAL)

1. Select three overdue obligations twice with external reads disabled.
   No examination has occurred, no last-success time has advanced and no
   owner has been contacted.
2. Now check the corresponding PR on GitHub. Only obligations covered by
   that evidence can record a successful examination.

### <a name="rmb-req-repertoire"></a>Examination repertoire (RMB-REQ-REPERTOIRE)

Remembrancer v1 supports **only these eight examinations**. Daily Driver
defines and ships them. Adding a variant requires a change to Daily Driver.
Neither a plugin nor a caller can register a variant or supply a command to run.

| Examination | External resource | Facts obtained |
| --- | --- | --- |
| PR status | GitHub pull request | Open, closed or merged; draft status, labels, head commit and target repository and branch. |
| Branch currency | GitHub branches and commit comparison | The live base tip and whether the current PR head includes it. |
| CI status | GitHub checks, commit statuses and workflow runs | Pending and completed results for the current head, including the latest run attempts and failure details. |
| Review status | GitHub pull request discussion and reviews | Requested reviewers, submitted reviews and their revisions, comments, replies and unresolved threads. |
| Issue status | GitHub issue | Open or closed, labels and assignees. |
| Epic graph | GitHub issue graph | The epic’s direct children, each child’s parent, which issues block each child and which PRs would close it. |
| Worker status | Omp worker jobs | Worker identity, job and child assignment, running or finished state, any reported result and available capacity. |
| Service status | Omp supervised services | Service identity, owner, associated work, running or exited state and any exit result. |

**One Considerance can use several variants.** For example, after a missed CI event,
check PR status to identify the current head, then CI status for that head.
Select only the variants needed for the obligation. Share a read across
obligations only when it covers the same facts and revision. Examining a
resource does not change it, spend a model turn or authorize an action.

**A successful examination can reveal a failure.** Distinguish the outcome
of the read from the state of the resource.

- **Success:** the evidence is complete and current for the question asked.
  This includes a failing test or a confirmed absence, such as no open blockers.
- **Failed read:** the source could not be reached, denied access or timed out.
- **Insufficient evidence:** the source replied, but a page or required
  result is missing, or the comparison spans a change to the base tip.

For a failed read or insufficient evidence, mark the affected fact **unknown**.
Do not advance the last successful examination time for an obligation that
still lacks required evidence. Apply the [retry and reporting rules](#rmb-req-evidence)
to that gap.

#### <a name="rmb-crit-repertoire"></a>Acceptance criteria (RMB-CRIT-REPERTOIRE)

- For each row, change a fact at the external source without changing the
  stored result. Examine the subject and verify the new fact, with no
  change to the source and no model request during the examination.
- A complete, empty blocker list establishes that GitHub records no blockers.
  An incomplete list with no visible blockers leaves that fact unknown.
- With two obligations waiting on the same PR head, share the CI read. A
  reported test failure is a successful examination of failing CI. Deny
  the read, then omit a required workflow result. Both cases leave CI
  unknown and the last successful examination time unchanged.
- Observe a service exit while GitHub is unavailable. Service status is
  known; the exit proves neither success nor failure of CI.
- Request an unlisted variant or supply a command as an examination.
  Refuse the request without running the command or contacting a source.

### <a name="fresh-evidence-and-quiet-intervals-rmb-evidence"></a><a name="rmb-evidence"></a><a name="rmb-req-evidence"></a>Fresh evidence and quiet intervals (RMB-REQ-EVIDENCE)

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

#### <a name="ac-evidence"></a><a name="rmb-crit-evidence"></a>Acceptance criteria (RMB-CRIT-EVIDENCE)

1. Keep CI pending and healthy for two intervals: zero provider requests.
2. Move the base during the next comparison, then deny the next read.
   Neither result counts as current or advances the last successful examination.
3. Restore access: check the new base and relevant head before reporting
   the current condition.

### <a name="epic-child-coverage-rmb-epic"></a><a name="rmb-epic"></a><a name="rmb-req-epic"></a>Epic child coverage (RMB-REQ-EPIC)

Track the coordinator's responsibility for the epic and **each open child**.
Check the current graph, worker identities, relevant PRs, capacity and holds.

- A live job covers only its own child. An open blocker delays the dependent child.
- A runnable child with neither an owner nor an evidenced constraint needs
  the coordinator's attention.
- A missing worker result is not authority to start a replacement. An absent
  PR alone does not prove a research child has stalled.

#### <a name="ac-epic"></a><a name="rmb-crit-epic"></a>Acceptance criteria (RMB-CRIT-EPIC)

- A is running, B depends on A and C is unassigned with capacity free.
  Intone about C without waiting for A.
- Drop A's completion event. At the deadline, check the graph and jobs;
  B remains blocked until its blocker actually closes.
- An empty child list alone does not discharge the epic.

## Ownership and control

### <a name="verified-owner-and-receipts-rmb-owner"></a><a name="rmb-owner"></a><a name="rmb-req-owner"></a>Verified owner and receipts (RMB-REQ-OWNER)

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

#### <a name="ac-owner"></a><a name="rmb-crit-owner"></a>Acceptance criteria (RMB-CRIT-OWNER)

- Try an unrelated session and a matching session ID in the wrong role.
  Neither receives the message or incurs a model turn.
- Return the correct owner while the condition still holds. Its receipt
  ends retries of that remembrance, not the obligation.
- A stale receipt cannot acknowledge a newer message.

### <a name="interruption-and-bounded-retries-rmb-interrupt"></a><a name="rmb-interrupt"></a><a name="rmb-req-interrupt"></a>Interruption and bounded retries (RMB-REQ-INTERRUPT)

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

#### <a name="ac-interrupt"></a><a name="rmb-crit-interrupt"></a>Acceptance criteria (RMB-CRIT-INTERRUPT)

- Lose a receipt, interrupt the owner during a request and deliver a late
  hint. No overlapping turn starts.
- After confirmed termination and owner return, a retry uses the same remembrance.
- Lose every receipt: the sixth attempt is refused, including after restart,
  and the operator can see the reason.

### <a name="holds-stops-handoff-and-discharge-rmb-control"></a><a name="rmb-control"></a><a name="rmb-req-control"></a>Holds, stops, handoff and discharge (RMB-REQ-CONTROL)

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

#### <a name="ac-control"></a><a name="rmb-crit-control"></a>Acceptance criteria (RMB-CRIT-CONTROL)

- Hold landing only: an unrelated CI failure still warrants attention.
- Stop before delivery: no request starts.
- Stop during a request: reject the late receipt and retain the unresolved effect.
- Release, re-registration, resume and rollback cannot revive the run or
  repeat the request.

## Interface, installation and migration

### <a name="command-interface-and-inspection-rmb-interface"></a><a name="rmb-interface"></a><a name="rmb-req-interface"></a>Command interface and inspection (RMB-REQ-INTERFACE)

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

#### <a name="ac-interface"></a><a name="rmb-crit-interface"></a>Acceptance criteria (RMB-CRIT-INTERFACE)

- Inspect a healthy wait, an overdue obligation, a failed read and an
  unreceived remembrance. The four states are distinguishable without
  external requests or state changes.
- With two changes to one obligation based on the same revision, only the
  first can commit.
- Reject an incompatible client without changing data.

### <a name="retirement-installation-and-transfer-rmb-retirement"></a><a name="rmb-retirement"></a><a name="rmb-req-retirement"></a>Retirement, installation and transfer (RMB-REQ-RETIREMENT)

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

#### <a name="ac-retirement"></a><a name="rmb-crit-retirement"></a>Acceptance criteria (RMB-CRIT-RETIREMENT)

Exercise an ordinary PR, a managed PR and an epic with disposable owners
and a local provider. No live work or credentials are required for these cases.

- Interrupt transfer before and after the switch. At no point can two
  schedulers intone for the same obligation.
- Verify that restarting or rolling back after a stop preserves it.
- An incompatible upgrade leaves the prior state readable.
