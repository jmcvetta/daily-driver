# Remembrancer v1

An Omp agent places an obligation with Remembrancer (`rmb`, pronounced
“rem-bee”). We call that agent the **obligee agent**. Remembrancer checks
what needs attention and can keep a PR branch current without a model
turn. It reports a successful update directly to the operator.
When judgment is needed, it calls the matter to the obligee agent’s attention.

**The obligation survives shutdown. The process does not.** `rmb` never
starts Omp.

## Table of contents

- [Example](#example)
  - [A missed CI notification](#a-missed-ci-notification)
  - [A branch falls behind](#a-branch-falls-behind)
- [How a live session works](#how-a-live-session-works)
- [Lexicon](#lexicon)
- [Requirements and acceptance criteria](#requirements-and-acceptance-criteria)
  - [Format key](#format-key)
  - [Find a requirement](#find-a-requirement)
- [Obligations and evidence](#obligations-and-evidence)
  - [Obligation identity and lifecycle](#rmb-req-obligation) · [Criteria](#rmb-crit-obligation)
  - [Deadlines and resume](#rmb-req-deadline) · [Criteria](#rmb-crit-deadline)
  - [What happens during a Considerance](#rmb-req-considerance) · [Criteria](#rmb-crit-considerance)
  - [Examination variants and results](#rmb-req-examination) · [Criteria](#rmb-crit-examination)
  - [Caching GitHub reads](#rmb-req-cache) · [Criteria](#rmb-crit-cache)
  - [Batching GitHub reads](#rmb-req-batch) · [Criteria](#rmb-crit-batch)
  - [Fresh evidence and quiet intervals](#rmb-req-evidence) · [Criteria](#rmb-crit-evidence)
  - [Ministrations and branch updates](#rmb-req-ministration) · [Criteria](#rmb-crit-ministration)
  - [Operator Notices](#rmb-req-opnote) · [Criteria](#rmb-crit-opnote)
  - [Epic child coverage](#rmb-req-epic) · [Criteria](#rmb-crit-epic)
- [Ownership and control](#ownership-and-control)
  - [Intonation](#rmb-req-intonation) · [Criteria](#rmb-crit-intonation)
  - [Interruption and bounded retries](#rmb-req-interrupt) · [Criteria](#rmb-crit-interrupt)
  - [Holds, stops and discharge](#rmb-req-control) · [Criteria](#rmb-crit-control)
- [Interface, installation and transfer](#interface-installation-and-transfer)
  - [Command interface and inspection](#rmb-req-interface) · [Criteria](#rmb-crit-interface)
  - [What `rmb` replaces](#rmb-req-retirement) · [Criteria](#rmb-crit-retirement)
  - [Storage and installation](#rmb-req-installation) · [Criteria](#rmb-crit-installation)
  - [Transfer, upgrade and rollback](#rmb-req-transfer) · [Criteria](#rmb-crit-transfer)

## Example

### A missed CI notification

The obligee agent asks Remembrancer to watch a pull request. Omp closes,
the checks fail, and the notification never arrives. Three deadlines pass.

- **While Omp is closed**, `rmb` does nothing. It does not poll GitHub or
  start a session.
- **When Omp resumes this work**, `rmb` considers all outstanding
  obligations once, not once per missed deadline. For this PR it checks
  the current head and the CI results for that head.
- **If the failure still needs attention**, `rmb` intones a Remembrance
  to the obligee agent. If the failure has cleared, there is no stale
  message. An unchanged, healthy wait costs no model turn.

### A branch falls behind

The obligation includes keeping the PR branch current. GitHub reports
that the branch is behind `master` and can merge cleanly. Remembrancer
requests the update and verifies that the new head includes the base.
Omp shows the operator **#42 — Branch updated from `master`.** The obligee
agent gets no message and spends no model turn on the update.

If the branches conflict, Remembrancer leaves the resolution to the
obligee agent. An Operator Notice cannot substitute for a Remembrance.

## How a live session works

Solid arrows show the flow of work. Dotted arrows show one-way messages.
After processing all due work, `rmb` returns the earliest remaining
deadline to Omp.

```mermaid
flowchart TD
    T[Deadline, event or resume] --> C[Begin one Considerance]
    C --> S[Select due work across all obligations]
    S -->|Work due| D[Determine what each obligation needs]
    D -->|Need facts or verification| E[Examination]
    E -->|Evidence or gap| D
    D -->|Intent and authority clear| M[Ministration]
    M -->|Outcome| D
    D -.->|Inform the operator| N[Display an Operator Notice in Omp]
    D -.->|Need agent attention| R[Intone a Remembrance to the obligee agent]
    S -->|Nothing due| W[Schedule the next Considerance]
    D -->|No more work due| W
```

## Lexicon

| Term | Meaning |
| --- | --- |
| **Obligation** | A continuing responsibility placed with Remembrancer, such as keeping a PR branch current. |
| **Obligee agent** | The agent that placed the Obligation with Remembrancer. |
| **Scheduling** | Using the clock and local records to determine when the next Considerance is due. |
| **Considerance** | One occasion on which the Remembrancer considers all outstanding Obligations and determines what, if anything, needs doing now. |
| **Examination** | A read-only check of an external resource for current facts. |
| **Ministration** | An authorized act on behalf of the obligee agent when the Obligation makes the intended action unambiguous. |
| **Operator Notice** (`opnote`) | Information displayed directly to the operator, outside the agent’s context. |
| **Remembrance** | A message calling a matter to the obligee agent’s attention. |
| **Intonation** | Communicating a Remembrance to the obligee agent. One Remembrance may take several delivery attempts. |
| **Discharge** | Ending an Obligation on evidence of completion or explicit termination. |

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
| What can Remembrancer examine? | [Examination variants and results](#rmb-req-examination) |
| Which GitHub reads can Omp sessions share? | [Caching](#rmb-req-cache) · [Batching](#rmb-req-batch) · [Fresh evidence](#rmb-req-evidence) |
| When is a check needed? | [Considerance](#rmb-req-considerance) · [PR evidence and intervals](#rmb-req-evidence) · [Epic children](#rmb-req-epic) |
| When can `rmb` act without a model turn? | [Ministrations](#rmb-req-ministration) · [Operator Notices](#rmb-req-opnote) |
| Who receives a Remembrance? | [Intonation](#rmb-req-intonation) · [Interrupted delivery](#rmb-req-interrupt) · [Holds, stops and discharge](#rmb-req-control) |
| How does Omp use `rmb`? | [Commands and inspection](#rmb-req-interface) · [Storage and installation](#rmb-req-installation) |
| What changes when `rmb` takes over? | [What `rmb` replaces](#rmb-req-retirement) · [Transfer, upgrade and rollback](#rmb-req-transfer) |

## Obligations and evidence

### <a name="obligation-identity-and-lifecycle-rmb-obligation"></a><a name="rmb-obligation"></a><a name="rmb-req-obligation"></a>Obligation identity and lifecycle (RMB-REQ-OBLIGATION)

| Part of the record | What to store |
| --- | --- |
| Identity | Workflow, repository, subject, responsibility and run. |
| Scope | The responsibility accepted from the obligee agent and the authority and limits that apply to it. |
| Next step | Next action or wait condition, and next due time. |
| Basis for decisions | Relevant evidence and controls. |

One Remembrancer serves **one obligee agent at a time**. Omp supplies
that agent’s obligations. `rmb` neither selects among agents nor tracks
which Omp session serves the agent. Repeated registration must not duplicate
work or erase a stop. **Intonation neither discharges an Obligation nor
grants permission to act.**

#### <a name="ac-obligation"></a><a name="rmb-crit-obligation"></a>Acceptance criteria (RMB-CRIT-OBLIGATION)

- Register the same PR responsibility twice, intone a Remembrance and
  reopen the store. There is one outstanding obligation for the obligee agent.
- Switch Omp sessions for the same work. The obligation, its deadlines,
  controls, pending effects and retry budget are unchanged. Omp must not
  expose it to an unrelated agent.

### <a name="live-owner-deadlines-and-resume-rmb-deadline"></a><a name="rmb-deadline"></a><a name="rmb-req-deadline"></a>Deadlines and resume (RMB-REQ-DEADLINE)

**While connected.** `rmb` runs only within live Omp work for the obligee agent.
Omp supplies a single session timer for the earliest deadline `rmb` returns.
The timer carries no independent scheduling policy.

**When Omp disconnects.** End `rmb` processing, including local probes.
Leave no daemon, timer, branch updater or delivery retry behind. Do not
start or resume headless Omp, even for work authorized to run unattended.
An update already submitted to GitHub may still complete.

**On return.** Session exit is neither a stop instruction nor discharge.
When Omp resumes the work, run one Considerance covering all outstanding
obligations. Use current facts for overdue work. Reconcile outstanding
requests and revalidate pending Remembrances before delivery. Do not
replay missed intervals.

#### <a name="ac-deadline"></a><a name="rmb-crit-deadline"></a>Acceptance criteria (RMB-CRIT-DEADLINE)

- Close Omp during CI, drop the completion event and advance through three
  deadlines. There is no surviving `rmb` process, external poll, branch
  update request, Omp launch or provider call from `rmb` during the absence.
  Repeat with abrupt disconnection.
- On resume, verify one Considerance, not three. Repeat with several
  overdue obligations: the same Considerance covers them all.
  A still-relevant failure produces one remembrance; a resolved
  failure produces no stale message. Duplicate late hints do not create
  more copies.

### <a name="scheduling-versus-examination-rmb-external"></a><a name="rmb-external"></a><a name="rmb-req-external"></a><a name="rmb-req-considerance"></a>What happens during a Considerance (RMB-REQ-CONSIDERANCE)

A deadline, an event or resumption of work can trigger a **Considerance**.
Several triggers can lead to one Considerance. All outstanding obligations
are in scope, but only those with work due need processing. Selecting due
work from local records does not require scanning every record or examining
every external resource.

For each obligation with work due, `rmb` decides what it needs. It can
combine the following actions or take none.

| Action | What informs the next decision? |
| --- | --- |
| Conduct an **Examination** | Current evidence from GitHub or Omp, or a gap in that evidence. |
| Perform a **Ministration** | The outcome of acting on the obligee agent’s behalf, which may still be pending or unknown. |
| Issue an **Operator Notice** | No input. Omp displays the message directly to the operator. |
| **Intone a Remembrance** | No input. The message calls the matter to the obligee agent’s attention. |

After each Examination or Ministration, reassess the obligation in light
of the result. Persist the evidence and its time on the obligation, not a
queue of Examinations.

Both messages are **one-way outputs**. Neither requires a reply, supplies
evidence of action or ends the Considerance. Continue processing due work
without waiting for the operator or the obligee agent. Only Intonation
can request a model turn.

Share reads, not decisions. Before applying a result to each obligation,
check that its scope, revision and controls still match. Discard obsolete
decisions without losing evidence of an outstanding write. Keep remote
reads outside storage transactions.

At the end of the Considerance return the earliest remaining deadline
to Omp. An event can bring work forward but cannot postpone the deadline
that covers a lost event. Reading the clock, selecting due work and
calculating retry times are not Examinations.

#### <a name="ac-external"></a><a name="rmb-crit-external"></a><a name="rmb-crit-considerance"></a>Acceptance criteria (RMB-CRIT-CONSIDERANCE)

1. Select three overdue obligations twice with external reads disabled.
   No examination has occurred, no last-success time has advanced and no
   agent has been contacted.
2. Now check the corresponding PR on GitHub. Only obligations covered by
   that evidence can record a successful examination.
3. Trigger a Considerance with nothing due. Repeat with the only due
   action on hold. No external read, write, notice or agent turn occurs.
   Preserve the earliest applicable deadline.
4. Of three outstanding obligations, make two due and leave one for later.
   In one Considerance, process both due obligations, leave the third
   untouched and return the earliest resulting deadline.
5. Repeat with an Operator Notice for the first due obligation, then in
   a separate run with a Remembrance. Give no reply in either run. Verify
   that `rmb` processes the second obligation and returns the earliest
   remaining deadline without treating either message as evidence of action.

### <a name="rmb-req-repertoire"></a><a name="rmb-req-examination"></a>Examination variants and results (RMB-REQ-EXAMINATION)

Remembrancer v1 supports **only these eight examinations**. Daily Driver
defines and ships them. Adding a variant requires a change to Daily Driver.
Neither a plugin nor a caller can register a variant or supply a command to run.

| Examination | External resource | Facts obtained |
| --- | --- | --- |
| PR status | GitHub pull requests | The PR for a known repository and branch, if any; open, closed or merged; draft status, labels, head commit, source and target repositories and branches. |
| Branch currency | GitHub branches and commit comparison | The live base tip, whether the PR head includes it and whether GitHub reports a merge conflict. |
| CI status | GitHub checks, commit statuses and workflow runs | Pending and completed results for the current head, including the latest run attempts and failure details. |
| PR feedback | GitHub pull request discussion and reviews | Requested reviewers, submitted reviews and the commits they cover, changes to comments and replies, and unresolved threads. |
| Issue status | GitHub issue | Open or closed, reason for closure, issue kind and changes to the description or comments, including claims, handoffs and reported outcomes. |
| Epic graph | GitHub issue graph | The epic’s direct children, each child’s parent, which issues block each child and which PRs would close it. |
| Worker status | Omp worker jobs | Worker identity, job and child assignment, whether the job is running or confirmed terminated, any reported result and available capacity. |
| Service status | Omp services explicitly named by the obligation | Whether the matching service is running, ready or confirmed to have exited, and any exit result. |

**One Considerance can use several variants.** For example, after a missed CI event,
check PR status to identify the current head, then CI status for that head.
Select only the variants needed for the obligation. Reuse a result across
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

#### <a name="rmb-crit-repertoire"></a><a name="rmb-crit-examination"></a>Acceptance criteria (RMB-CRIT-EXAMINATION)

- For each row, change a fact at the external source without changing the
  stored result. Examine the subject and verify the new fact, with no
  change to the source and no model request during the examination.
- A complete, empty blocker list establishes that GitHub records no blockers.
  An incomplete list with no visible blockers leaves that fact unknown.
- With two obligations waiting on the same PR head, share the CI read. A
  reported test failure is a successful examination of failing CI. Deny
  the read, then omit a required workflow result. Both cases leave CI
  unknown and the last successful examination time unchanged.
- Remove a worker from a running-job listing without evidence of termination.
  Its state is unknown. Do not start a replacement on that basis.
- Observe a named service exit while GitHub is unavailable. The exit proves
  neither success nor failure of CI. An unrelated service exit has no effect.
- Request an unlisted variant or supply a command as an examination.
  Refuse the request without running the command or contacting a source.

### <a name="rmb-req-cache"></a>Caching GitHub reads (RMB-REQ-CACHE)

**Omp sessions share a disk cache, not a running service.** Each session
can examine GitHub independently, even if another session exits or the
cache is unavailable. Do not start a daemon or a separate cleanup process.

| Scope | What the GitHub client can reuse |
| --- | --- |
| One Considerance | For REST and GraphQL, share identical in-flight reads and reuse successful results in memory. Discard them at the end of the Considerance. |
| Across Considerances and local Omp sessions for the same OS user | Share a bounded, private disk cache of eligible REST `GET` results. Revalidate each with GitHub before reuse. |

Keep [batching](#rmb-req-batch) and in-flight requests local to the
Considerance. Do not persist GraphQL results for reuse or assemble a
current GraphQL answer from fields observed in different Considerances.
An obligation’s record of past evidence cannot substitute for a fresh read.

**Store only what the Examination needs.** Keep the request identity,
`ETag`, matching facts and pagination information together. For example,
keep a branch tip or a comment’s ID and modification time, not the full
response. Exclude comment bodies, issue descriptions, diffs and CI logs.
If a later question needs more than the entry contains, fetch it normally.
Keep decisions, authority and pending writes out of this disposable cache.

**Use existing free and open-source libraries** for HTTP, caching,
batching, pagination and rate-limit handling where they meet this
contract. All GitHub Examinations use one client interface. Remembrancer
decides which reads are equivalent, which results are complete and fresh,
and what action is authorized.

**Match the request.** Keep different hosts, repositories, authorization
identities and permission scopes separate. Match the method, URL, query
parameters, page or cursor, API version and representation headers. For
GraphQL reads also match the operation, query and variables. If equivalence
is uncertain, do not share. Never cache a write or store credentials.
Respect response cache restrictions and the [storage rules](#rmb-req-installation).

**Revalidate stored data.** Use GitHub’s [conditional GET](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api#use-conditional-requests)
with the saved `ETag` in `If-None-Match`. A `304 Not Modified` validates
only the facts paired with the validator sent, not a replacement another
session wrote during the request. A complete `200 OK` replaces the entry
atomically. Without a usable entry or validator, fetch normally.
A `304` without matching data cannot establish a fact; fetch it again
without the validator.
A validated page says nothing about later pages. Follow current pagination
links and verify completeness before treating a collection as complete.

**Preserve freshness.** A Considerance is not an atomic snapshot of
GitHub. A required second observation must reach GitHub
after the intervening operation. It cannot reuse the first observation
or join a request started too early. A new conditional request can satisfy
this rule. Before submitting a Ministration, invalidate affected reads,
including dependent lists and comparisons. Do not let a late response
from before the write restore them. While the outcome is pending or
unknown, each verification must contact GitHub again. Invalidate affected
reads again when the outcome is established, including reads started
while the request was pending.

**Never use age as proof.** A timeout, denied request, rate limit or
incomplete read leaves the affected fact unknown. Do not substitute a
cached success or advance the last successful Examination. Respect
GitHub’s retry and rate-limit deadlines. Cache loss costs a fresh read,
not the obligation or the record of a pending write.

#### <a name="rmb-crit-cache"></a>Acceptance criteria (RMB-CRIT-CACHE)

Use a controlled GitHub endpoint and count requests, not just results.

- Have session A cache a branch tip. In session B, with the same access,
  verify a conditional request using A’s `ETag`. Close A, change the tip
  and verify that B sees the change. Close B: no cache process remains.
- Replace or evict an entry from B while A awaits a `304`. A must use
  the facts matching the validator it sent or fetch again. Interrupt a
  writer: readers never see a new validator paired with old facts.
- Request the same single-page GraphQL result twice in one Considerance.
  Repeat in a later Considerance and in another session. Observe three
  network queries in total and no GraphQL response in the disk cache.
- Include distinctive text in a comment, issue description, diff and CI log.
  None appears in the cache. Exceed its capacity, then make it unavailable.
  Verify eviction and continued fresh reads without loss of obligations
  or replay of a pending write.
- Inspect the GitHub client and its dependencies. Verify that all variants
  use the same rules for validation and that a library’s stale-on-error
  option cannot turn a failed read into current evidence.
- Ten PRs share a base. In one Considerance, request its initial tip
  concurrently and again after the first reply. Observe one request for
  that tip, distinct comparisons for distinct heads and a fresh tip read
  after the comparisons. Move the base between reads: reject the comparisons.
- Change the authorization scope, repository, filter, page or GraphQL
  variables. Neither an in-flight nor a completed read for the original
  question satisfies the changed one.
- Start a new Considerance with a saved `ETag`. Verify a network request
  with `If-None-Match`, reuse on `304` and replacement on `200`. Evict
  the entry and verify a normal fetch. A `304` for page one cannot hide
  a changed or missing page two.
- With a cached success, deny the next read, time it out and rate-limit
  it in separate runs. None establishes current evidence. No request
  precedes the applicable retry time.
- Delay a pre-update reply until after a branch update. Repeat with a
  read started while the update was pending. Verify the new head through
  GitHub; neither late reply nor old CI evidence can satisfy verification.
- Change one obligation’s revision during a shared read. Discard its
  obsolete decision but use the result for the other eligible obligations.

### <a name="rmb-req-batch"></a>Batching GitHub reads (RMB-REQ-BATCH)

**Caching answers the same question once. Batching asks different questions
in one request.** During a Considerance, collect the GitHub reads due now
across obligations. After removing duplicates, combine compatible reads
into bounded requests. For example, ask for the blockers of several epic
children at once. Do not wait for more obligations to become due.

Reads are compatible when they use the same host, authorization identity
and permission scope, and GitHub can return the required evidence for each
in one request. Split batches to respect GitHub’s query cost, size and
rate limits. Keep reads separate when combining them would lose evidence
or violate [freshness or ordering](#rmb-req-cache). Never batch writes.

**Assess each result separately.** Match each answer to its subject and
follow that subject’s pagination. A missing page or error leaves the
affected fact and any conclusion that needs it unknown. Use complete,
independent answers from the same response. If the failure cannot be
isolated, treat the whole batch as unknown.

#### <a name="rmb-crit-batch"></a>Acceptance criteria (RMB-CRIT-BATCH)

- At a controlled endpoint that accepts two children per request, ask for
  the blockers of A, B, C and A again in one Considerance. With single-page
  answers, observe two requests, each child queried once and the correct
  blockers for both callers asking about A.
- Batch A and B. Return a complete list for A and omit B’s second page.
  A’s list is usable; B’s list and the full epic graph remain incomplete.
  Fail the initial request instead: neither list is established.
- Repeat with different permission scopes for A and B. Send separate
  requests. For an accepted branch update, observe a separate write and
  a fresh verification request, never a result from the pre-update batch.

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

### <a name="rmb-req-ministration"></a>Ministrations and branch updates (RMB-REQ-MINISTRATION)

**The test is certainty of intent, not simplicity of execution.** A
Ministration is permitted only when the obligation unambiguously determines
what the obligee agent wants done and the action is within its existing
authority. A choice that requires judgment belongs to the obligee agent.
Uncertainty about the outcome of a request is not permission to repeat it.

**When to examine again.** A Ministration does not automatically require
an Examination. If the response proves success or failure, use that
result without a redundant read. If the outcome is pending or uncertain,
use a fresh Examination to establish what happened. A separate decision,
such as whether to retry, may need new facts even when the previous
outcome is known.

The only v1 Ministration is **updating a PR branch from its base**.
An obligation to keep that branch current establishes the intent to try
a clean update. Merely examining the PR for CI or review does not.
Updating the branch is not merging the PR into its base.

| Condition | What `rmb` does |
| --- | --- |
| Branch already current | No write, Operator Notice or Remembrance for branch currency. |
| Behind, clean and authorized | Request a server-side update. If accepted, verify completion without a model turn. |
| Update verified | Issue one Operator Notice. Reassess CI and review against the new head. |
| Conflict or a choice requiring judgment | Do not resolve it. Intone a Remembrance for the obligee agent. |
| Outcome unknown | Retain the request and check again. Do not report success or repeat the write. |
| Persistent failure or unresolved uncertainty | Intone a Remembrance with the evidence and outstanding action. Do not repeat it on unchanged checks. |

**Before the write.** Recheck the open PR, source and target branches,
head and conflict state. Read the live base tip before and after comparing
it with the head. Both reads must agree. If any input changed or is unknown,
obtain fresh evidence before acting. Check the obligation revision,
authority, holds and stop immediately before admitting the request.
Record the attempt durably and exclude competing attempts for the same PR.
A hold on landing alone does not suspend branch maintenance.

**The fast path.** Use one GitHub `update-branch` request with
`expected_head_sha` set to the verified head. No local checkout, separate
watcher, agent turn or model request is needed. This is one **write**;
the precondition checks and any subsequent verification are reads.

**After the write.** GitHub’s `202 Accepted` means pending, not success.
This response requires a fresh Examination of the PR and branch.
Verify that the updated head incorporates the previous head and the
examined base tip. A different head alone proves neither
success nor who changed it. Report only what the evidence establishes.
If the base advanced again, consider the new gap separately. Invalidate
old head-dependent evidence; a routine update alone does not warrant
Intonation. New CI failures or review findings still can.

Reconcile an outstanding attempt before admitting another, including
after interruption or restart. Use bounded backoff and finite budgets
for verification and for retries after confirmed failures. Neither restart
nor duplicate hints reset these budgets. Retry a write only
when the previous attempt is known not to have taken effect and the
fresh checks still permit it. Exhaustion requires agent attention.
A stopped run may account for prior effects but cannot initiate new work.

#### <a name="rmb-crit-ministration"></a>Acceptance criteria (RMB-CRIT-MINISTRATION)

- With a current branch, observe zero writes and no message. Advance
  the base without a conflict. Observe one expected-head write, fresh
  verification, one Operator Notice and zero model requests. A duplicate
  event causes no second write or notice. Old green CI does not cover the new head.
- Repeat with review-only scope, a branch-update hold, a stop before
  admission or missing authority. No update is requested. With only landing
  held, an otherwise authorized clean update still proceeds.
- Return a definitive rejection that establishes no update was made.
  Observe no read solely to confirm the rejection. Return `202 Accepted`
  instead: verify that `rmb` reads the PR and branch again and withholds
  the success notice until the update is verified.
- Move the base during comparison or change the head before the write.
  Discard the stale decision or handle GitHub’s rejection; never overwrite
  the new head. A conflict requires a Remembrance, not a local merge.
- Accept a request, lose its response and disconnect. After resume, leave
  the head unchanged, then show an unrelated push. Neither proves success
  or permits replay. Supply evidence of the update and verify one notice.
- Keep the outcome unknown through the verification budget, then separately
  exhaust retries on confirmed failures. Each case produces one outstanding
  Remembrance, no success notice and no further automatic write for that attempt.

### <a name="rmb-req-opnote"></a>Operator Notices (RMB-REQ-OPNOTE)

An **Operator Notice** (`opnote`) is for the operator alone. Display it
directly through Omp, not as agent input. For a verified branch update,
identify the PR and base branch. Do not claim a commit count or attribute
the change to `rmb` without evidence.

A notice never starts or extends a model turn. Exclude it from subsequent
model context, including after resume, compaction and branching. Merely
suppressing the immediate turn is insufficient. The updated branch remains
a fact that later Examinations can observe.

An Operator Notice is not a Remembrance. It requires no action or delivery
retry. If no UI is available, retain the verified outcome for inspection;
do not wake the agent or replay the notice. Display failure does not undo
the update or authorize a retry.

#### <a name="rmb-crit-opnote"></a>Acceptance criteria (RMB-CRIT-OPNOTE)

- Display a uniquely marked notice both while idle and during an agent
  turn. The operator can see it. No additional provider request occurs,
  and the marker is absent from the next request and from requests after
  resume, compaction and branching.
- Suppress the UI or interrupt display. The verified update remains
  visible on inspection. There is no delivery retry or duplicate write.
- Present a conflict instead of a successful update. Verify that the
  obligee agent receives a Remembrance, not just an Operator Notice.

### <a name="epic-child-coverage-rmb-epic"></a><a name="rmb-epic"></a><a name="rmb-req-epic"></a>Epic child coverage (RMB-REQ-EPIC)

Track the coordinator's responsibility for the epic and **each open child**.
Check the current graph, worker identities, relevant PRs, capacity and holds.

- A live job covers only its own child. An open blocker delays the dependent child.
- A runnable child with neither a worker nor an evidenced constraint needs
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

### <a name="verified-owner-and-receipts-rmb-owner"></a><a name="rmb-owner"></a><a name="rmb-req-owner"></a><a name="rmb-req-intonation"></a>Intonation (RMB-REQ-INTONATION)

| Actor | Responsibility |
| --- | --- |
| `rmb` | Supply the Remembrance, its identity and the obligation revision. |
| Omp | Route it to the obligee agent. Verify the live session, role, parent binding and lease. Handle delivery and cancellation. |
| Obligee agent | Exercise judgment and perform substantive work under its existing instructions. |

At delivery, `rmb` rechecks the Remembrance, obligation revision and
controls. Omp prevents overlapping delivery across session changes.
Coalesce duplicate hints and give pending user input priority.

Omp tracks when a Remembrance enters the obligee agent’s conversation.
Queuing it is not enough. This tracking is automatic and stays outside
model input. **The obligee agent never has to acknowledge a Remembrance.**
Admission to the conversation does not prove that the model saw the message
or that the agent acted on it.

#### <a name="ac-owner"></a><a name="rmb-crit-owner"></a><a name="rmb-crit-intonation"></a>Acceptance criteria (RMB-CRIT-INTONATION)

- Try an unrelated session and a matching session ID in the wrong role.
  Neither receives the message or incurs a model turn.
- Reconnect the obligee agent through a different Omp session while
  the condition still holds. Delivery resumes without an `rmb` handoff.
- Queue a Remembrance, then admit it to the conversation. Only the second
  step counts as admission. Inspect the model input: it contains the
  Remembrance but no tracking ID or request for acknowledgment.
- Let the turn finish normally without a reply or tool call about the
  Remembrance. There is no delivery retry. The obligation remains active.

### <a name="interruption-and-bounded-retries-rmb-interrupt"></a><a name="rmb-interrupt"></a><a name="rmb-req-interrupt"></a>Interruption and bounded retries (RMB-REQ-INTERRUPT)

**Before Intonation**, persist the delivery attempt and running state.

**After interruption**, establish that the prior turn has ended before
retrying. Silence, shutdown and a stale heartbeat are insufficient.
While execution is uncertain, retain the diagnostic and do not start a
competing turn. Reconcile any outstanding request. Never repeat an
uncertain external action to recover a message.

**Retry Intonation** only after failed admission or an interrupted turn.
When the obligee agent is reachable, re-examine the obligation. Retry only
if the same matter still needs attention and no copy is pending in Omp.
An interruption after admission can lead to a duplicate Remembrance.
Silence after a normal turn is not a reason to retry.

Use bounded backoff and **at most five delivery attempts in all** for
one Remembrance. Duplicate hints and restart do not replenish that budget.
Exhaustion is visible, not discharge.

#### <a name="ac-interrupt"></a><a name="rmb-crit-interrupt"></a>Acceptance criteria (RMB-CRIT-INTERRUPT)

- Interrupt a turn during an external request and deliver a late hint.
  No overlapping turn starts and the request is not repeated.
- Interrupt after admission but before the model call. On reconnection
  after confirmed termination, check the current facts. A cleared failure
  produces no message. A persistent failure warrants another attempt with
  the same Remembrance, unless Omp still has it queued.
- Fail admission five times. Even after restart, the sixth attempt is
  refused and the operator can see why.

### <a name="holds-stops-handoff-and-discharge-rmb-control"></a><a name="rmb-control"></a><a name="rmb-req-control"></a>Holds, stops and discharge (RMB-REQ-CONTROL)

| Control | Effect |
| --- | --- |
| Hold | Suspend only the affected scope. |
| Release | Recheck current facts. Release cannot clear a stop. |
| Stop | Immediately prevent new work for that run. Retain any action already in flight until its outcome is known. |
| Discharge | End the obligation only with evidence of completion or explicit termination. |

Reject stale callbacks and callbacks that would revive a stopped run.
A PR ready for review is still open; verified merge or closure ends PR
maintenance. Epic completion requires the coordinated outcome.

#### <a name="ac-control"></a><a name="rmb-crit-control"></a>Acceptance criteria (RMB-CRIT-CONTROL)

- Hold landing only: an unrelated CI failure still warrants attention.
- Stop before delivery: no request starts.
- Stop during a request: a late delivery callback cannot restart work or
  erase the unresolved effect.
- Release, re-registration, resume and rollback cannot revive the run or
  repeat the request.

## <a name="interface-installation-and-migration"></a>Interface, installation and transfer

### <a name="command-interface-and-inspection-rmb-interface"></a><a name="rmb-interface"></a><a name="rmb-req-interface"></a>Command interface and inspection (RMB-REQ-INTERFACE)

Use one Rust executable and crate named `rmb`. The Omp extension invokes it
through a private, versioned standard-input/output interface. Omp provides
live job and service facts; GitHub is authoritative for remote facts.

- **Caller.** Omp binds the obligee agent and scopes access to its work.
  Agents cannot supply their own proof of identity. Session IDs are not
  part of the obligation key.
- **Request.** Identify the operation and scope. Changes to existing
  obligations name the expected revision.
- **Response.** Return the resulting revision, next due time, separate
  Operator Notices and Remembrances, and any diagnostic. Omp must not
  forward notice content to the model through a tool result or summary.

Support registration, changes to the obligee agent’s action or wait,
Considerance, Examination, scoped hold and release, stop,
transfer, discharge and read-only inspection. A caller cannot supply
arbitrary commands or turn an Examination into a write.

**Inspection neither examines nor schedules work.** Distinguish unknown
from absent. Show the following information:

| Operator question | Inspection fields |
| --- | --- |
| Whose work is this? | Obligee agent as identified by Omp, scope and controls |
| What did `rmb` do? | Last Ministration, evidence of its outcome and any unresolved request |
| Is it being checked? | Coverage, last successful examination and next due time |
| Why does it need attention? | Reason for attention and failures |
| What happened after Intonation? | Latest delivery attempt, any interruption and separate evidence of action |

#### <a name="ac-interface"></a><a name="rmb-crit-interface"></a>Acceptance criteria (RMB-CRIT-INTERFACE)

- Inspect a healthy wait, an overdue obligation, a failed read and an
  interrupted delivery. The four states are distinguishable without
  external requests or state changes.
- With two changes to one obligation based on the same revision, only the
  first can commit.
- Reject an incompatible client without changing data.

### <a name="retirement-installation-and-transfer-rmb-retirement"></a><a name="rmb-retirement"></a><a name="what-rmb-replaces"></a><a name="rmb-req-retirement"></a>What `rmb` replaces (RMB-REQ-RETIREMENT)

For each adopted obligation, `rmb` replaces journal-based scheduling, PR and
review reminders, independent CI and epic backstops, and the managed
controller's scheduling and Intonation retry decisions. For adopted branch
maintenance, it replaces the separate periodic branch updater, including
the authorized clean update request. No independent branch or CI watcher
is required for that work.

Keep Omp's session journal for native evidence, not as another source of due
times. Native results may signal a change but cannot independently intone
for the same work.

`rmb` does not resolve conflicts, decide readiness, dispatch workers, merge
PRs into their base or close issues. Unrelated reminders, other harnesses
and work not transferred are unaffected.

#### <a name="ac-retirement"></a><a name="rmb-crit-retirement"></a>Acceptance criteria (RMB-CRIT-RETIREMENT)

- With disposable obligee agents and a local provider, adopt an ordinary
  PR, a managed PR and an epic. Trigger the old reminders and deadlines.
  Only `rmb` schedules the next check, initiates branch updates or decides
  when to intone for the adopted work.
- Deliver a native CI result. It can inform the next Considerance but
  cannot independently wake the agent for the same obligation.
- Leave a second PR under its original watcher and set an unrelated
  reminder. Both still run as before.

### <a name="storage-and-installation"></a><a name="rmb-req-installation"></a>Storage and installation (RMB-REQ-INSTALLATION)

- **Storage.** Store obligations in an owner-only SQLite store outside Git
  and the plugin cache. Keep the [shared GitHub cache](#rmb-req-cache)
  separate, under the same privacy and location restrictions. The cache
  need not use SQLite. Do not persist credentials or protected instructions;
  skip persistent caching when the data cannot be retained safely.
- **Build.** Ship the Rust source with Daily Driver. Build from the locked
  release at installation, not during session startup.
- **Installation.** Install the versioned binary outside the replaceable
  cache. Check compatibility before switching versions.
- **Failure.** A missing binary or unreadable obligation store must surface
  a coverage gap, not start another scheduler. An unreadable cache is a miss.

#### <a name="rmb-crit-installation"></a>Acceptance criteria (RMB-CRIT-INSTALLATION)

- Install from the locked release in a clean environment. Replace the
  plugin cache and start Omp twice. The installed version still runs
  without rebuilding. An incompatible version cannot replace it.
- Store an obligation and cache a GitHub read. Verify that both stores
  are owner-only, separate and outside Git and the plugin cache. Delete
  the cache: the obligation survives and the next read fetches fresh data.
- Make the cache unreadable. The read proceeds without it. Separately
  remove the binary or deny access to the obligation store. Each failure
  exposes a coverage gap without starting another scheduler.

### <a name="transfer-upgrade-and-rollback"></a><a name="rmb-req-transfer"></a>Transfer, upgrade and rollback (RMB-REQ-TRANSFER)

**Transfer applies only to work already under watch.** It means `rmb`
takes over an existing Daily Driver watch for the same obligee agent.
A new obligation placed directly with `rmb` needs no transfer.

For an authorized transfer:

1. Compare what the existing watcher and `rmb` would do without letting
   either act on the comparison.
2. Identify every reminder, scheduler and updater for that work.
   **An incomplete inventory prevents the switch.**
3. Stop the old mechanisms from starting new work. Account for requests
   already in flight. For example, if the old updater has asked GitHub to
   update a branch, `rmb` must check the outcome, not repeat the request.
4. Switch authority once. Preserve identity, deadlines, holds, stops, retry
   budgets and unresolved effects.

Upgrade state under exclusive access with a recoverable backup. On rollback
preserve newer controls and outcomes; never restore a stale snapshot as live
authority or enable headless recovery through `rmb`.

#### <a name="rmb-crit-transfer"></a>Acceptance criteria (RMB-CRIT-TRANSFER)

Exercise an ordinary PR, a managed PR and an epic with disposable obligee agents
and a local provider. No live work or credentials are required for these cases.

- Compare decisions without changing either system. Omit an existing
  watcher from the inventory. Authority stays with the original system.
- Interrupt transfer before and after the switch. At no point can two
  schedulers intone or two updaters submit requests for the same obligation.
  Carry an outstanding branch update across transfer and rollback without replay.
- Verify that restarting or rolling back after a stop preserves it.
- An incompatible upgrade leaves the prior state readable.
