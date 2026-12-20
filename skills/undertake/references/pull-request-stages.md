# Pull-request stages — detail

These stages apply to repository changes. Answer-only research completes at
`Implement`.

## Open the draft

Push the task branch and invoke `pr` to open a draft whose closing reference
lets the PR merge close the assigned issue; do not close that issue by hand.
On resume, adopt the existing PR carried by the adopted resume branch, reusing
it with no second pull request opened. Opening or reusing the draft starts
common currency supervision. Follow `pr-body` for any human-action blocker and
`human` label. The push runs the project's CI gates.

## Review the head

Invoke `review-cycle` on the stable pushed head while CI runs. Read the durable
review record on initial execution and resume, and record the reviewed SHA and
finding dispositions.

## Fix, answer, resolve, push

Batch fixes, including CI and bot findings, and push them through
`review-cycle`. A red check returns here. Apply the draft rule below before a
content-changing push.

## Verify the fix delta

Use `review-cycle` for one independent pass per batch that changes behavior,
contracts, or workflow rules. A defective pass returns to fixes; verify each
correction until a clean pass. Follow `review-cycle` for non-convergence,
unavailable reviewers, and incomplete passes. Only a material scope change
requires a new full review round; compare content rather than commit ancestry.

## Ready for review

Apply `The gate` and publish or find the first readiness report under
[`the-milestone.md`](the-milestone.md). Then `review-cycle` performs the ready
write through its active harness route. Report
an ordinary undertaking once ready and finish it through the active harness
route. In `merge` mode, continue to the landing contract and finish only after
observed merge. Supervision continues without a second owner. Report checks,
attributed judgments, failures, risks and unknowns accurately.

## Keep it current

Invoke `pr`'s `Keep it current` and its active harness route for base merges,
cadence, CI assessment, conflicts and watch lifecycle. Reuse the supervision
started at draft opening.

### When it looks

Take `pr`'s catch-up look before resuming work on an open PR. After currency
settles, assess CI on the resulting head through `review-cycle`. A missing log,
non-converging correction, human action or incomplete evidence needs a
concrete resume path; pending CI uses the existing continuation. Report a
harness limitation when owner continuation is unavailable.

## Merge the pull request

Only explicit `merge` mode reaches this step. Read `pr`'s shared landing
contract and use its active harness route. Re-read the complete landing gate
after readiness, then conditionally squash the recorded head in the same turn.
Use direct merge rather than auto-merge. Retain the continuation on an unmet
gate or failed merge.

### After the merge

Follow `pr`'s `After the merge` for current-head CI and continuation. Failed
checks return to fixes. An unchanged-content merge retains applicable review
evidence under `review-cycle`'s comparison.

## A round after ready goes back to draft

Return a ready PR to draft before a content-changing push, including a fix,
new commit or hand-resolved conflict. A clean base merge at `Keep it current`
changes no PR content and is the exception. Apply the same gate before the
next ready transition; the existing first readiness report is reused, never
duplicated or rewritten.
