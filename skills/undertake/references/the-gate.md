# The gate — the complete reads

Read this before `Ready for review`, before any return from draft after a
later round, and whenever `embark`'s `Land the pull request` applies the
`Review evidence` predicate. `SKILL.md` states that ready is a gate, not a
step; this file carries every condition, its order, and the evidence rules.

The hand-typed prompt this skill replaces got three things wrong. Two of them
were about the round rather than the sequence and left with it — `review-cycle`
carries *review once per diff* and *a briefed reviewer with a publication
contract, not a bare dispatch*. The third is this skill's, and it is the one
`Ready for review` turns on.

Ready is a gate, not a step
---------------------------

"After fixing, set the PR to ready" reads as unconditional. It is not. It is
also not a judgement: **the gate is a read**. The harness reference names the
calls that answer its conditions.

Take the reads in this order. The first that does not hold is where the
sequence stops, and the reason is stated in one line. Cite a read by its
condition, never by its position: a read inserted ahead of it moves every
number.

**Continue from evidence, not from an old hold.** Keep each satisfied
condition with the inputs it covers. Completed acceptance or runtime
verification remains valid while its relevant artifact, head, configuration
and validity conditions hold. A later turn or an old "keep draft" reminder
does not invalidate it. Recheck dynamic PR state on return, but reuse reads
already obtained for the same state in this turn. Changed inputs, incomplete
evidence or a new contradictory result invalidate only the affected
conditions; a changed head always needs current-head CI under `review-cycle`.
Do not rerun a deployment or runtime wait solely to repeat a passed gate.

When the last unmet condition clears, finish the remaining reads and execute
the report and ready writes below. "Final gate pending" without a named unmet
condition is not a blocker, and an earlier agent-authored hold is not user
approval that must be renewed.

- **The head carries the whole of the issue's work.** Four parts, each a call
   or a comparison of two texts the session already holds:
   - The task worktree has no uncommitted change: `git status --porcelain`
     in the task worktree prints nothing.
   - The branch has nothing unpushed: `git log @{upstream}..HEAD --oneline`
     in the task worktree prints nothing.
   - Every acceptance item is satisfied by concrete evidence, such as the
     diff, tests, runtime results, or another observation; an unmet item is
     identified. An acceptance-to-file matrix is not required.
   - The session has no further change planned for this branch. A planned
     change is work at `Implement` now, before the gate; never after ready.

   Where the read does not hold, the sequence returns to `Implement`, and
   comes back through the push, the round and the gate. The pull request stays
   a draft, and the reason is one line naming the unmet item. This is not a
   stop and not a question: it is the sequence not yet at the gate. This read
   comes first because every later read is about the head a reviewer will
   read and a person will merge. A head that is not whole is not that head,
   so reads taken on it answer about a commit that will not be the one
   merged — the same reasoning the merge read gives for its own place.
- **The branch against its base**, for the condition that it is current and
   merges cleanly. GitHub's merge state answers it, and only three of its
   values are this read's: `behind` is a base the branch does not carry, so
   `Keep it current` runs its merge and this read is taken again; `dirty` is
   that step's conflict; `unknown` is GitHub saying it cannot answer yet,
   which is a wait under `review-cycle`'s `How to wait` rather than either
   answer. This read comes first because the merge moves the head: every
   condition below is about the head a reviewer will actually read, and a
   merge run after them would leave them answered about a commit nobody sees.

   **The other values are not this gate's business, and reading them as
   stops is what jams it shut.** A draft reports `draft` or, where the
   repository requires a review, `blocked` — measured on a draft of this
   toolkit with every check green and the branch current, 2026-09-18, which
   answered `blocked`. Neither establishes a branch-currency failure:
   `draft` is the state this gate exists to change, and `blocked` does not
   identify its cause. Read CI and actual review requirements separately;
   do not infer required approval from the enum. Holding a draft until approval
   can stall the transition that requests that review. `has_hooks` is a
   passing state with a hook configured.
   **`clean` is not a gate condition**: the gate's independent reads establish
   currency and CI evidence while the PR is draft. Do not wait for a post-ready
   merge-state read.
- **CI on the head commit** must be green, or `review-cycle` must establish
   and record that no remote CI applies. Read checks rather than inferring
   them from merge state; the union of check runs and commit statuses that
   `review-cycle` reads is the same union here. Its harness route supplies the
   observation and absence evidence. **Pending is not green**, and an
   unreported expected check is not a no-CI result. Retain the continuation
   when the evidence remains incomplete.
- **Every review thread**, from any reviewer and not only from the round at
  `Review the head`: no thread is unanswered or unresolved, and every finding
  is fixed, rejected with a reason on its thread, or deferred with the user's
  agreement. An open thread returns to `Fix, answer, resolve, push`.
- **The independent review evidence covers the head.** Apply `Review evidence`
  below. Missing or stale evidence returns to the applicable `review-cycle`
  stage and keeps the PR draft.
- **The pull request waits on no human action.** The `Blockers` section's human-action
   bullet marks a pull request whose Tofu changes must be applied, and the
   updated state committed, before it merges — a bar only a person clears,
   and unlike a pending check nothing will ever report it. `Ready for review`
   pauses on it; this condition is what the sequence returns to once the
   branch carries the result.

Review evidence
---------------

This predicate is shared by this gate and `embark`'s `Land the pull request`.
CI, finding dispositions and resolved threads are separate conditions.

Credible review by an independent human or a suitable independent agent
must cover the relevant changes. A submitted review or another durable record
may establish this; neither the claiming account nor a particular GitHub
review event is required. Read enough current review history and dispositions
to establish coverage and avoid losing or duplicating findings. Reconstruct
the complete history when resuming without incremental state, resolving a
dispute, or when the available record is insufficient.

Identify the reviewed content and compare it with the current head. A
merge-only base update retains evidence when the relevant reviewed content is
unchanged. A behavioral change, including conflict resolution or a fix,
requires independent review of the affected changes under `review-cycle`;
a material change of scope requires the applicable full review. Do not infer
freshness from commit ancestry alone. If the content or review coverage cannot
be established, obtain the missing review rather than treating it as current.

Keep actionable findings durable. Each substantive finding must be fixed,
rejected with a reason, or explicitly deferred by the owner. Verification
records state the result concisely and identify the content checked; no fixed
set of empty fields or literal state tokens is required. Missing, stale, or
defective evidence returns to the applicable review stage.

When the reads agree
--------------------

**When the reads agree and no explicit user hold applies, mark the pull request
ready in the same turn.** The reference file names the harness call; no summary,
permission request or turn boundary comes between the gate and that action. If
marking ready fails, revalidate the gate before retrying.

**The user is never asked to certify the gate.** A direct user hold on the
readiness transition remains controlling: do not mark ready while the hold
applies. A status question does not release it. An agent-authored reminder is
not a user hold and does not outlive the condition it records.

A branch behind its base, red CI, an open thread, or a human action still
owed, or an issue item the diff does not carry, means it **stays a draft**,
and the reason is stated in one line. A red pull request marked ready is a
claim about the work that is not true, and so is a ready one that does not
merge. **A partial pull request marked ready is that false claim in its
plainest form.** It says the work is done, and a person merges a ready pull
request without reading the round's record, so the claim is acted on: #558
passed every other read, was marked ready at 16:29 UTC on 2026-10-06 and was
merged two minutes later without the fixture #555 required. **So is a draft that satisfies every
condition**: it tells a reviewer there is nothing to read yet, which is the
same false claim pointing the other way, and "left in draft to be safe" is
the sentence it gets written in.

The gate is also what a round at `Keep it current` returns through. That round
sends the pull request back to draft, and these conditions are what let it out
again — the same ones, read again, rather than a second gate written for the
second round.

[`0021`](../../../docs/notes/0021-the-gate-is-a-read.md) is the decision, and the
two stalls that prompted it.
[`0031`](../../../docs/notes/0031-ready-means-the-work-is-whole.md) adds the
completeness read, and the draft before a content push.
