---
name: undertake
description: >-
  Use for an assigned GitHub issue, an explicit undertaking invocation, or a PR
  branch update such as bringing it up to date. Owns the issue-to-result
  sequence, readiness and ongoing base currency; review rounds are
  `review-cycle`'s. An invocation without an issue opens one; ordinary coding
  requests without an issue or invocation do not start it, and reading or
  discussing an issue is not an assignment. Also read its execution policy
  before delegation or an unfinished stop; a policy-only read starts no issue.
---

# Undertake

An issue in, an evidenced result out — a pull request ready for review for
repository changes, or a completed answer recorded on the issue for
answer-only research — and any pull request kept current with its base.
Twelve steps, and this skill is the order they run in. `Open the issue` is
skipped where the work already has an issue; otherwise it supplies one —
untracked work is what running without an issue leaves behind.

Each user-facing blocked reply, including a reminder, names the stopped
operation, the concrete failure or restriction and its source, the smallest
contribution needed, and what action follows that contribution. Do not reduce
these facts to “consent pending” or imply unchanged work has progressed. Keep
private sources and secrets out of public replies.

It is an orchestrator, in the same shape as `pr`: **it invokes, it does not
restate**. `task-worktree` owns the task branch and execution root,
`pr-title` the title convention, `pr` the pull request, `review-cycle` the
review round, `provenance` the record every write carries, `judgement-call`
what is worth asking the user, and the constitution coding discipline. A
rule one of those owns is named as a pointer with its owner cited; a second
home is a copy that goes stale. There is no exception.

This skill owns the sequencing and the gates between the steps. Detailed
contracts live in shared reference files beside this one. **Read each named
reference before the action it governs, never after**; the outline carries
every trigger, stop and gate, and acting on it alone where a reference is
named is acting on a summary.

**The routes are per harness, and they live beside this file.** Every call the
steps below need is named in words here and resolved to a route there:
[`references/claude.md`](references/claude.md) for Claude Code,
[`references/omp.md`](references/omp.md) for Oh My Pi,
[`references/antigravity.md`](references/antigravity.md) for Antigravity CLI,
[`references/codex.md`](references/codex.md) for Codex. Read the one for the
harness in use before `Claim the issue`, and read `task-worktree`'s reference
for the harness before `Establish task worktree`.

**Every step has a name, and the name is how it is cited** — here and in
every other file that refers to one. The numbers order the sequence and do
nothing else: insert a step and all of them move, while a name stays where
it was put.
[`0005`](../../docs/notes/0005-steps-are-cited-by-name.md) is the decision and
`scripts/check-step-names.py` is what enforces it.


Execution policy outside the issue sequence
===========================================

Read [`references/execution-policy.md`](references/execution-policy.md)
before delegation or an unfinished stop, including ordinary work without an
issue; reading it starts no sequence. **Delegation**: prefer one bounded
`routine` worker for a coherent, settled implementation slice when its likely
reduction in execution and coordination cost exceeds handoff and review
overhead. Do not delegate isolated commands, tiny edits, or individual review
findings. Keep one writer per file, preserve authorization and limits, and
retain one owner accountable for the result.

**Errors and unfinished stops** are governed by the linked reference.


The sequence
============

| # | Step | Owner |
| - | ---- | ----- |
| 0 | `Open the issue` | this skill, `issue-deps`, `issue-labels` |
| 1 | `Title the session` | `session-title` |
| 2 | `Read the issue and its edges` | the harness's issue client, `issue-deps`, `issue-labels` |
| 3 | `Establish task worktree` | `task-worktree` |
| 4 | `Claim the issue` | this skill |
| 5 | `Implement` | `provenance` |
| 6 | `Open the draft` | `pr` |
| 7 | `Review the head` | `review-cycle` |
| 8 | `Fix, answer, resolve, push` | `review-cycle` |
| 9 | `Verify the fix delta` | `review-cycle` |
| 10 | `Ready for review` | the harness's pull request client |
| 11 | `Keep it current` | `pr`, `review-cycle` |

`Review the head`, `Fix, answer, resolve, push`, and `Verify the fix delta`
are `review-cycle` stages and carry the same names for that reason. `Ready for
review` is not among them — it is this skill's gate, and `review-cycle` says
what independent evidence it requires.

0 — Open the issue
------------------

Skipped where an issue is already in hand — the common case, whether or not
this skill was named. Otherwise read
[`references/issue-intake.md`](references/issue-intake.md) before writing the
issue; it carries the complete contract. The gates that bind here:

- **Search before writing**: where an open issue already covers the request,
  that is the issue — take it to `Title the session` and say which one it is.
- Author a new issue through `issue`. **Writing the issue must not start the
  implementation it describes.** No permission is asked — the invocation is
  the authorisation.
- **A request too vague to write an issue for is a stop**: the constitution
  forbids guessing at intent.
- **Every issue this step writes carries a label** (`issue-labels` picks it):
  `task`, `bug` or `research`, never `epic` or `proposal`.
- Edges are `issue-deps`' business: a parent or blocker is inferred, so its
  evidence test decides whether one is written.

1 — Title the session
---------------------

As soon as there is an issue, and before anything else is read of it. Read the
issue *title* — that is all this step needs — and title the session from it
before reading the body. A web session otherwise takes its name from the first
prompt it received, which is the prompt that invoked this skill.
`session-title` has the form and the budget.

`session-title` stops where its applicable reference names no title surface.
That stop is the step's, not the sequence's: say so in a line and go on to
`Read the issue and its edges`.

2 — Read the issue and its edges
--------------------------------

The body, and then the graph: parent, sub-issues, blocked-by. Read both
through the harness's issue client, which the reference file names. **An issue
blocked by an open one is a stop, not a start** — say which issue blocks it
and wait. Reading the graph is free and needs no confirmation; `issue-deps`
says so.

**An issue too big for one pull request is `epic`'s, not this sequence's**;
`epic` sizes and decomposes it, and each task issue it opens comes back here
as the issue this sequence takes in. **An epic itself is a stop**, under
`Where it stops and waits`. An issue labelled `discovery` also stops ordinary
undertaking; route its research orchestration and interactive specification
to `embark` and `epic`.

The label states the kind's agent eligibility; `issue-labels` says what each
one means. **A `proposal`, a `specification`, a `human`, an `epic`, or two
of the eight kinds on one issue is a stop**; `task`, `bug` and `research`,
one of them and no other, proceed subject to their body readiness tests.
**Eligibility is not body sufficiency**: apply `issue-body`'s readiness test
for the effective kind before claiming or starting work; repair only gaps
answerable from the repository, ask about unresolved intent, and never
silently relabel an underspecified issue `human`. An unready child is
reported, not claimed.

Then read
[`references/readiness-and-identity.md`](references/readiness-and-identity.md)
before the worktree or claim: the full label and readiness rules, the
specification-binding test (canonical revision at its exact merged SHA,
operator approval evidence, allocation under `issue-body`; missing or
mismatched evidence stops the task and routes to `epic`), the model-class
rules — one initial class-selection attempt; operator model changes are
never blocked or reversed — the unlabelled-issue repair, comment reading (a
comment may carry a correction or a stop the body does not; contradictions
are reported, not silently resolved), and the resume-branch discovery order.
**More than one distinct task branch on the issue's record is a stop: report
them and ask; a fork pull request the session cannot push to is a stop too.**
A resume branch applies only where the user handed the issue over to
continue it; otherwise another session's claim is `Claim the issue`'s
collision.

3 — Establish task worktree
---------------------------

Answer-only research with no resume branch, no existing pull request and no
repository artifact needed is repository-read-only: do not invoke
`task-worktree`, create a branch, or change repository content; continue
from the current checkout.

Otherwise invoke `task-worktree`: the issue supplies the task identity, and
no repository research has begun. That skill owns the feature branch, its
base, the dedicated non-primary worktree, and every later operation's root.
Do not select, create, rename, or check out another branch here. A resume
branch is handed to `task-worktree` — fetched and attached, never recreated
from the base — and outranks the harness's designation; otherwise the
harness route decides whether its designated branch is also the execution
branch. `Claim the issue` names the remote push branch and, where the
harness route permits separate identities, the local execution branch.

4 — Claim the issue
-------------------

One comment on the issue says this session has taken the work — after branch
selection, after `Read the issue and its edges` (a claim on work not starting
is a false record), and before `Implement`. Read
[`references/claim.md`](references/claim.md) before posting the claim; it
carries the full content contract.

**Before posting the claim, verify the session title where the harness
exposes it**, under `session-title`'s rules; the harness denies the claim
until the title is set. **The comment never goes up with the work identity
alone**: the active route supplies provenance.

**Once per session, not once per run.** A same-session re-entry posts
nothing. Another session's claim is a collision worth a line to the user,
except the two resume cases: a `stand-down` handoff names the branch, or the
user handed the issue over to continue it. On a resume this session still
posts its own claim, naming the adopted branch or the branch-free research
route.

5 — Implement
-------------

Read [`references/implement.md`](references/implement.md) before
implementation decisions, delegation, evaluation, deployment provisioning,
or answer-only research completion — the complete contract. What binds here:

- **A settled implementation slice may use one `routine` worker** when the reduction in execution and coordination cost exceeds handoff and review overhead. The owner retains requirements interpretation, design, decomposition, risky integration proof, scope and authorization control, integration, and final acceptance. The brief states behavior, acceptance, settled design, owned files, non-goals, authorization, test scenarios and commands, single-writer ownership, owner integration, and the requested result. The worker handles scoped code, tests, documentation, focused checks, and ordinary in-scope corrections; it returns on contradictions, unsettled choices, authorization boundaries, or out-of-scope failures. Use one coherent handoff; implement directly when judgment is dense, work is too small, or requirements are not precise. `intermediate` is for bounded local judgment beyond routine execution. The worker does not independently review its own behavior.

- **The undertaking owner remains accountable for the agreed result**, through
  a pause as well; the author of a behavioral change is not its sole verifier.
- **A direct request authorizes its scoped work and normal verification**,
  including an explicitly assigned bounded evaluation; no second grant for
  the same operation, target, route and bound. Higher-priority restrictions,
  explicit scope exclusions, and production and dangerous-operation
  prohibitions still apply.
- **Start with the smallest proof that can invalidate the route** before
  investing in an uncertain integration; record observed evidence before
  dependent work.
- **Issue-only research completion** stays repository-read-only, never creates
  or publishes a branch, and skips `Open the draft` through `Keep it current`.
  Close the research issue only when `issue-body`'s completion test holds and
  the answer was recorded; failed access or abandoned work stays open.
- **Architecture documentation is part of implementation** for
  repository-changing undertakings; keep affected documentation current on
  this branch.
- **Parallelism across issues is `embark`'s.** Within one undertaking the
  owner may delegate under the execution policy's `Delegation`.

The constitution governs coding and commit discipline; `pr` governs
validation and CI execution. This skill owns sequencing and operational
escalation.

6–11 — The pull-request stages
------------------------------

These steps run only on the repository-change route; the issue-only research
route closes at `Implement`. Read
[`references/pull-request-stages.md`](references/pull-request-stages.md)
before pushing the branch, opening or adopting the draft, invoking the
review round, marking ready, or maintaining currency — the complete
procedure, including `When it looks` and `After the merge`. What binds here:

- **`Open the draft`**: push the branch, then invoke `pr` — it owns the
  branch guard, the existing-PR check, draft state and currency. The body
  closes this issue; `issue-deps` treats that line as the graph write. **On
  a resume the pull request is adopted, not replaced.** Opening or reusing
  the draft starts supervision. The body is `pr-body`'s; a Tofu-stack diff
  carries its apply-and-state blocker and the pull request the `human` label
  while that action is outstanding.
- **Operational escalation is this skill's.** Before classifying a blocked
  operation, requesting a contribution, transferring work, or clearing a
  blocker, read
  [`references/operational-escalation.md`](references/operational-escalation.md).
  Check existing authority before requesting it; capability is not
  authorization; an explicit production prohibition or required human
  approval stops without a probe — never test a prohibited operation;
  escalate only an observed human dependency, asking for the smallest
  contribution, not takeover; finish independent permitted work before
  pausing unless safety requires an immediate stop.
- **The push runs the project's gates**; a red check returns to `Fix, answer,
  resolve, push`.
- **`Review the head`, `Fix, answer, resolve, push`, `Verify the fix delta`**:
  invoke `review-cycle`; review the stable pushed head while CI runs, batch
  all fixes and push them, and run one independent fix-delta pass per batch
  when content changed behavior, contracts, or workflow rules. Every
  correction earns the pass that confirms it; the loop ends on the first
  clean pass. Only a material scope change runs a new full round.
- **`Ready for review`**: the harness client takes the PR out of draft only
  after `The gate` holds. Report completion once through the available
  user-facing route; a failed write or unmet gate never produces a success
  report. Once ready, finish the Omp undertaking through its harness route
  before reusing the session. A genuine human dependency keeps the PR draft.
- **`Keep it current`**: invoke `pr`'s `Keep it current` and its harness
  route; it owns the base merge, cadence, CI assessment, conflicts and watch
  lifecycle. Take `pr`'s catch-up look before resuming work; answer direct
  user questions first. Currency is not proof of completion. After the
  merge, follow `pr`'s `After the merge`; failed checks return to `Fix,
  answer, resolve, push`.

**Return the pull request to draft before any push that changes
pull-request content** — a fix, a conflict resolution, a new commit — and so
before `Review the head` runs. Ready again through `The gate` when the round
closes: a ready pull request is liable to be merged without notice.
**A clean base merge at `Keep it current` is the exception**
([`0022`](../../docs/notes/0022-the-merge-is-mechanical.md)): it changes no
pull-request content and does not return the PR to draft. A merge resolved
by hand changes content and is not the exception.

The gate
========

**Ready is a gate, not a step, and the gate is a read, not a judgement.**
Read [`references/the-gate.md`](references/the-gate.md) before the ready
write, before any return from draft, and whenever its `Review evidence`
predicate is applied — `embark`'s `Land the pull request` shares it. It
carries every condition in full. The reads, in order, the first failure
stopping the sequence with a one-line reason:

- **The head carries the whole of the issue's work**: nothing uncommitted,
  nothing unpushed, every acceptance item evidenced, no further change
  planned. A failure returns to `Implement`.
- **The branch against its base**: `behind` runs `Keep it current`'s merge,
  `dirty` is that step's conflict, `unknown` is a wait. `draft`, `blocked`
  and `has_hooks` are not branch-currency failures; `clean` is not a gate
  condition.
- **CI on the head commit** is green, or `review-cycle` has established and
  recorded no applicable CI. Pending is not green.
- **Every review thread** is answered and resolved; every finding fixed,
  rejected with a reason, or deferred with the user's agreement.
- **The independent review evidence covers the head**, under the reference's
  `Review evidence` predicate.
- **The pull request waits on no human action**, including `pr-body`'s
  apply-and-state blocker.

**Continue from evidence, not from an old hold**: satisfied conditions stay
valid while their inputs hold; a changed head always needs current-head CI.
**When the reads agree and no explicit user hold applies, mark the pull
request ready in the same turn** — no summary, permission request or turn
boundary between the gate and that action. **The user is never asked to
certify the gate.** A direct user hold on the readiness transition remains
controlling; a status question does not release it, and an agent-authored
reminder is not a user hold. A gate that fails keeps the pull request draft
with a one-line reason; a draft that satisfies every condition is the same
false claim pointing the other way.
[`0021`](../../docs/notes/0021-the-gate-is-a-read.md) and
[`0031`](../../docs/notes/0031-ready-means-the-work-is-whole.md) are the
decisions.


The wrap-up
===========

A `stand-down` orchestrator's wrap-up message is **the user's stop, relayed
by the dispatching session, and it is obeyed, not weighed**. Read
[`references/stops-and-reporting.md`](references/stops-and-reporting.md)
before executing it — the full procedure, the address rules, and `A wake
after the stop does no work`. **It preempts the step that is running**:
abandoned, not finished; no CI wait runs out, no round completes, nothing
new starts, and a cut-off tool call is not retried. In this one turn, in
order: end the watch; commit and push what is in progress to the task branch
(named files staged, no hook or test skipped); end the turn without a report
to the orchestrator. It opens no pull request, marks nothing ready, and
writes no handoff — `stand-down` writes the one task-issue comment.


The stop
========

The user tells this undertaking to stop, stand down or wrap up. **The stop
preempts the step that is running**, the same as `The wrap-up`; it applies
at any point after `Establish task worktree`. Before it there is no branch:
say so in one line and stop. **A stop that arrives as `stand-down`'s wrap-up
message is `The wrap-up`'s, not this section's.** Read
[`references/stops-and-reporting.md`](references/stops-and-reporting.md)
before executing the stop — the full procedure and the idempotence test. In
order: end the watch (the harness reference names the calls); secure the
work under `stand-down`'s `Secure the work`; write the one handoff comment
headed `Handoff — undertaking stopped <UTC timestamp>` with observed
recovery facts — never infer the remote head from the local tip; stop
without marking ready, closing the issue, or calling the work complete. Read
the issue's comments before posting: an equivalent existing handoff is not
duplicated. An embark-dispatched implementor the user stops directly also
sends the stop to its orchestrator.


Reporting to an orchestrator
============================

An undertaking dispatched by `embark` may receive the orchestrator's session
address. Read
[`references/stops-and-reporting.md`](references/stops-and-reporting.md)
before reporting; it carries the full contract. Deliver the first readiness
report once through an available user-facing route; with an address, report
every stop, `Open the draft` once the draft exists, and `Ready for review`
once marked ready. **A report is sent, not a conversation**, and **a report
never replaces the record**: the question still goes on the pull request or
the issue. A failed delivery is reported once through the available
conversation; it never blocks or reverses a successful ready transition.


Where it stops and waits
========================

Read [`references/stops-and-reporting.md`](references/stops-and-reporting.md)
before classifying a pause or an unfinished stop, including outside an
undertaking — the complete classification and the notification rule.
Autonomy is the point, so each pause has to earn itself: ask only for
unresolved intent, an actual scope decision, a required confirmation not
already satisfied, or a contribution the agent cannot supply. An ordinary
failing approach requires diagnosis and a revised plan, not a turn boundary.
The stops:

- **A blocked issue, genuinely ambiguous intent, or a request too vague to
  write an issue for** — the constitution's rule against guessing at intent.
- **An epic**, at `Read the issue and its edges`: name the ready tasks and
  undertake one of those; `epic` owns the stop.
- **A label that does not clear the issue for work**: `proposal`,
  `specification`, `human`, an `epic`, or two kinds on one issue.
- **More than one distinct existing task branch**, or a fork pull request
  the session cannot push to: report and ask; never guess. **More than one
  designated branch** is a collision reported before claiming.
- **The approach failing mid-implementation** is not itself a stop:
  diagnose, revise the plan, continue; escalate only an evidenced dependency.
- **CI still running** is a wait, not a question; review runs on the stable
  pushed head.
- **A base merge that conflicts**, at `Keep it current`: resolve locally
  where the resolution is plain; where both sides changed the same logic,
  name the conflicting files and wait — picking either loses behaviour.
- **A genuine human dependency or capability gap**: apply the operational
  escalation contract; keep the PR draft and publish the required handoff.
- **Pending CI and other external waits** are not human actions; retain
  ownership and the existing continuation.

The round's own stops — a finding whose fix is a real trade-off
(`judgement-call`'s gate) and non-converging fixes (report, do not ask) — are
`review-cycle`'s. Everything else runs through: no permission is asked to
open the issue, claim it, commit, push, open the draft, or mark it ready.
Where an orchestrator's address was given, report the stop under `Reporting
to an orchestrator`.


Non-goals
=========

- **Does not merge the pull request.** `Keep it current` merges the base
  branch *into* the pull request and never the other way. Landing it is
  somebody else's.
- **Does not close the issue by hand.** The pull request body does that, and
  the merge does it.
- **Does not fire on reading an issue.** Discussing, summarising or assessing
  an issue is a question; answer it, and do not cut a branch.
- **Does not undertake an epic.** An epic carries no code, so there is no
  branch to cut and no pull request to open. `epic` owns that stop, and says
  to undertake one of the epic's ready tasks instead.
- **Does not fire on work it was not asked to undertake.** An ordinary coding
  request with neither an issue nor an invocation is ordinary work, not this
  sequence. An issue handed over, or this skill named — either fires it, and
  neither is ordinary work.
- **Does not open an issue for anything but the work in hand.** A bug noticed
  in passing is worth reporting to the user; it is not this run's second
  issue, except a confirmed Daily Driver component defect reported under
  `issue`'s automatic-reporting policy. That narrow report does not authorize
  undertaking unrelated fixes.
- **Does not review, and does not answer a review.** The round is
  `review-cycle`'s, and it is reachable without this sequence: a pull request
  opened by hand, or one a reviewer has come back to, gets the same round
  without an issue anywhere near it.
