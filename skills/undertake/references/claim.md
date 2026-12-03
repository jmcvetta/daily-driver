# Claim the issue — detail

Read this before posting the claim at `Claim the issue`. The step's order,
title verification, once-per-session rule and collision handling are stated
in `SKILL.md`; this file carries the comment's full content contract.

One comment on the issue says that this session has taken the work. It goes up
after branch selection: after `Establish task worktree` for repository work,
or after selecting the read-only route for answer-only research. It goes up
before `Implement`, so another session can see that the work has started.

After `Read the issue and its edges` rather than before it, because the edges
decide whether there is anything to claim: a blocked issue stops there, and a
claim on work that is not starting is a false record.

**Before posting the claim, verify the session title where the harness exposes it.** Use the issue number and title with `session-title`'s shortening rules. If the title step was missed or the current title is wrong, set it now; do not post the claim first. Leave an already-correct title unchanged. If the harness has no available title surface, report that limitation and continue without inventing another route, as `Title the session` requires. The harness denies the claim until the title is set, as `session-title`'s `When to set it` says.

Beyond the claim itself the comment always carries:

- **The work identity.** For repository work, name the remote push branch
  established by `task-worktree`, linked as
  `[branch](https://github.com/OWNER/REPO/tree/BRANCH)`. `OWNER/REPO` is the
  repository the branch will be pushed to, which on a fork need not be the
  repository the issue is in. Read it from the harness's session call where
  that call supplies it, or from the remote `task-worktree` resolved. Built
  from the issue's repository instead, the link can point to the wrong fork.
  Until the first push or `Open the draft`, nothing else on GitHub ties the
  claim to this branch. The link can return 404 until that push; write it
  anyway, because the alternative is a branch name the reader must turn into
  a URL by hand.

  For branch-free answer-only research, use `Branch: none — answer-only
  research (no repository changes)`. This is not a branch link or permission
  to create or publish a branch.

  Where `task-worktree` established separate identities, add `Local execution
  branch: <name>` as a separate line. Never link the local-only execution
  branch as the branch GitHub will carry. Ordinary and resume paths have one
  branch identity, so the linked and local branch are the same.

- **`provenance`'s block.** Where the agent supplies it, place it immediately
  after the work identity lines. It names the serving model, provider,
  harness/version, and session under the exact `Model:`, `Provider:`,
  `Harness:`, and `Session:` shapes used by claim lookup;
  claim lookup also accepts historical blocks whose session field is
  lowercase. Where the serving model differs from the session's configured
  model, name both. For Omp body-bearing GitHub writes, the GitHub-write
  wrapper appends the block from live execution context at the end of the
  submitted body; do not read model/session identity or format it.
- **A brief poem, in the claiming agent's own style, last in the authored
  body** — after the work identity and, where the agent supplies it, the
  provenance block. On Omp, the wrapper appends its block after the poem. Each
  line is written in italics — wrapped in asterisks, line by line, as
  `HAIKU.md` at the repo root shows — because italics designate the verse as
  poetry, so a reader never mistakes it for claim data. The style is the
  agent's own: a pull request's salutation is classical and a task issue's
  opening verse is a haiku, but a claim is the agent's voice at the moment it
  takes the work.

Where the agent supplies a provenance block, model and session values come
from the harness's session call, where it has one. Omp's wrapper instead reads
live execution context for each body-bearing write; the session-info tool
remains available for separate purposes such as title handling. In branch-free
answer-only research, no branch is designated or established. Otherwise,
without a resume or a verified primary-held designation exception, a branch
designated by the relevant harness call must be the branch `task-worktree`
established; disagreement is a collision, not a choice between two branch
sources. With a resume, the remote push branch is the adopted branch and
outranks the designation. In the exception, the local execution branch may
differ from the designation only as `task-worktree` verified; the designated
branch remains the push/PR head. Other paths retain one branch identity.

**The comment never goes up with the work identity alone.** The active route
supplies provenance. On Omp, the wrapper appends it automatically, so the
authored claim contains the branch identity and poem but no new attribution
block. Other routes include the model and session lines under the rules above.

**Once per session, not once per run.** A sequence re-entered — its blocker
cleared, the issue handed over again — does not claim what it has claimed
already, and the comments read at `Read the issue and its edges` show it. A
claim from a different session is not suppressed: that collision is the thing
the claim exists to make visible, and it is worth a line to the user before
implementation begins.

**A prior claim is a resume, not a collision, in two cases:** a `stand-down`
handoff names the branch, or the user handed the issue over to continue it.
Otherwise a prior claim from another session stays a collision, reported as
above. On a resume this session still posts its own claim, naming the adopted
branch or the branch-free research route. A re-entry by the same session posts
nothing, as before.
