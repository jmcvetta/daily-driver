# Claim the issue — detail

Post one claim per session after readiness and branch selection, before
implementation. Verify the session title with `session-title` first where the
harness exposes it; set a missing or incorrect title. If no title surface is
available, report that limitation.

Include:

- The remote push branch as `[branch](https://github.com/OWNER/REPO/tree/BRANCH)`,
  using the remote resolved by `task-worktree` for the repository. For
  branch-free answer-only research use `Branch: none — answer-only research
  (no repository changes)`. If the harness establishes separate branch
  identities, add `Local execution branch: <name>` separately.
- Attribution supplied through `provenance` and the active harness route.
- A brief poem in the claiming agent's own style, each line italicised, last
  in the authored body. The Omp wrapper appends provenance after the poem.

A same-session re-entry posts no second claim. Report another session's claim
as a collision, except when a stand-down handoff names the branch or the user
handed the issue over to continue it. In either resume case, post this session's
claim naming the adopted branch as the remote push branch.

**The claim's timestamp is the undertaking's clock start.** Its `created_at` is
what [`the-milestone.md`](the-milestone.md) reads back off the issue when the
pull request first passes the ready-for-review gate, through resumes and later
draft states. The durable start is the post, not a timestamp written into the
claim. Where more than one comment carries the claim's shape, the earliest
claim for the pull request's head branch is the start; an older claim for
another branch does not start its clock. A later claim on the same branch does
not restart that clock. If valid claims exist only for other branches, publication
is refused; if no valid claim exists, the report states the timing as
unavailable.
