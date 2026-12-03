# Land the pull request — detail

Read this at `Land the pull request`, before taking the landing reads or
merging. `SKILL.md` carries the outline; this file is the complete gate and
merge procedure.

6 — Land the pull request
-------------------------

Reached from `Watch the wave` on every wake, once for every story pull request
in the wave, and returns there. A story with no pull request by design, such as
answer-only research, has nothing to land here.

**The landing gate is a read, not a judgement.** It follows `undertake`'s
`Ready is a gate, not a step`: take the reads in order, record the head SHA
with the state read, and let the first condition that does not hold stop this
pull request.

1. **The pull request is not a draft.** `undertake` clears the draft at `Ready
   for review`; this skill never does.
2. **Its merge state is `clean`.** After `Ready for review` clears the
   draft, this field answers mergeability, and only `clean` is a yes here. `behind`, `dirty`,
   `unstable`, and `unknown` belong to the task session or to a wait.
   `blocked` means an unresolved merge gate, not proof that a person must
   approve. Read current-head CI through `review-cycle`'s checks and status
   routes (and workflow runs where supported), review requirements/decision,
   unresolved threads, and explicit human blockers through the active harness
   reference. Pending CI is an external wait; failed checks remain implementor
   work. Name a required human contribution only when that evidence establishes
   it. If the cause is unknown or a read is unavailable, record an unresolved
   merge gate, not an approval requirement. Keep the existing continuation
   while the gate is unresolved; do not merge or abandon the watch.
3. **No review thread is unresolved.** Use the thread read named by
   `review-cycle`'s reference for the active harness.
4. **The current head has complete review evidence.** Apply `undertake`'s
   `Review evidence` predicate without a separate author or head-coverage
   rule. Independent human or agent review must cover the relevant content,
   with durable substantive findings and dispositions. An update that leaves
   that content unchanged retains the evidence; a behavioral change needs
   relevant new review. Check CI and threads separately. Missing or stale
   evidence returns to the applicable review stage.
5. **No human action is owed.** The pull request carries neither the `human`
   label nor `pr-body`'s human-action blocker.

A failed read stops the merge. Record a material decision or exception where
it is recoverable; do not duplicate current PR gate state on the epic. A later
wake that finds the same state stays silent.
This stops the merge only. Return to `Watch the wave` to assess unfinished
work and steer permitted continuation; do not treat the failed read as a
whole-task pause.
The merge is conditional on the recorded head SHA. If the head moves after
the read, the merge call fails closed and the next wake repeats the whole gate.

If a landing record is written, post it only after the conditional merge call
returns success. A denied or failed merge must not be recorded as landed.


When all five reads hold and the roll says `Landing: by hand`, report the
merge-ready pull request once and return without merging. That is the whole
opt-out.

When all five reads hold and the roll says `Landing: orchestrator`, squash
merge the recorded head in the same turn. The repository is squash-only and
uses the pull request title as the squash subject, which is load-bearing for
release-please. No summary comes first, no permission is sought, and no turn
ends on an intention to merge later. This is a conditional direct merge call,
not GitHub auto-merge.

