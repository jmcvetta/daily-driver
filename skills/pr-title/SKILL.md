---
name: pr-title
description: >-
  Use whenever a GitHub pull request title is written or revised, including on
  the agent's own initiative while opening or updating one. Supplies the
  Conventional Commits convention; the type comes from
  `conventional-commits-type`. Not for commit messages, the PR body
  (`pr-body`), or the session name (`session-title`).
---

# PR Title

The title of a pull request, whether it is being opened or corrected.

    type(scope)!: subject

- **Concise**: _Just enough_ detail. The subject is imperative, lower-case
  after the colon, and carries no trailing period — `fix: retry the S3
  upload on a stale token`.
- **Conventional Commits**: the title MUST conform, and MUST carry the type
  the contents warrant.

**The call that sets the title is per harness, and it lives beside this
file.** [`references/claude.md`](references/claude.md) is the route for
Claude Code, [`references/omp.md`](references/omp.md) for Oh My Pi,
[`references/antigravity.md`](references/antigravity.md) for Antigravity CLI,
and [`references/codex.md`](references/codex.md) for Codex. Read the one for
the harness in use before the first call.


The type
--------

Before proposing or writing a title, read the whole diff and follow
`conventional-commits-type`. Apply its
[shipped-consumer boundary](../conventional-commits-type/SKILL.md#the-shipped-consumer-boundary)
before considering `feat` or `fix`. The type comes from what the change
**does**, not the branch name, issue label, scope, or shape of the diff. The
classification rules stay in that skill.

When revising an existing title, use `conventional-commits-type` to establish
whether the current type is protected by a known user decision or can be
corrected. The author may be identified from available title history and
handoff evidence; an inherited title or session boundary alone does not make
it user-set. Do not change an accurate title just to refresh PR metadata.

The type is not decoration. Releases are cut from it: the type in a merged
PR's title becomes the squashed commit subject, and that subject is what
decides the next version. A `feat:` that was really a `fix:` ships a minor
release nobody asked for, and a `fix:` that was really a `feat:` hides one
somebody needed. Where a *Projected Releases* comment exists on the pull
request, read it after the title is set; `conventional-commits-type` says
what to compare it against.


The scope
---------

Optional, and nothing routes on it. Name one when the pull request is
confined to a single nameable component — a skill, `agents`, `ci`, `infra`,
`deps` — as `feat(judgement-call):` and `fix(agents):` do; leave it out when
the change is not so confined. A scope invented to fill the parentheses says
less than none.


Opening a pull request
----------------------

Opening a pull request is the `pr` skill's job. When the title is being written
as part of opening one, follow `pr` as well, for the branch guard, the
existing-PR check and draft state.
