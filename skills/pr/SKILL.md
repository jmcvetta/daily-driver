---
name: pr
description: >-
  Read for `/pr` before PR operations and before proposing or changing CI
  enforcement. It applies with or without an issue; reading starts neither.
  For the current branch, triggers include opening, raising, or updating a PR,
  and agent-initiated calls before creating one or updating it beyond title or
  body. Supplies the branch guard, existing-PR check, draft state, ongoing base
  maintenance, and issue-reference call; title is `pr-title`, body is `pr-body`.
---

# PR Workflow

Open or update the pull request for the current feature branch and maintain it
against its live base. The active harness reference supplies the calls and
continuations: [`Claude Code`](references/claude.md), [`Omp`](references/omp.md),
[`Antigravity`](references/antigravity.md), or [`Codex`](references/codex.md).

## Branch and existing PR

If the current branch is the primary branch, such as `master` or `main`, stop,
emit an error and await input. For ordinary and resumed work, look up the
current remote push head. For a verified
primary-held designation mapping, resolve the designated push branch from the
local execution branch's upstream. Reuse an existing PR for that head.

## Metadata and draft

Follow [`pr-title`](../pr-title/SKILL.md) for the title and
[`pr-body`](../pr-body/SKILL.md) for the body. Reference the issue when the PR
implements or fixes one; `pr-body` owns the reference's format and placement.
For an existing PR, inspect both fields and update only stale or incorrect
metadata. Leave accurate fields untouched. Otherwise, open a new PR as a draft.

## Keep it current

For an Omp PR, use one Remembrancer run with `currency`, `ci`, `review` and
`landing` responsibilities. The active Omp route is in
[`references/omp.md`](references/omp.md); it owns registration, inspection,
controls and continuation. Do not start a detached currency service, separate
PR watcher, or duplicate CI watcher for the same run.

Remembrancer brackets currency evidence against the live base and uses an
expected-head update only when the assignment authorizes it. It can attempt
currency updates while CI is pending. Assess CI on the resulting head through
`review-cycle`. An unchanged clean base merge retains review evidence; conflict
resolution or other content changes require independent review. Currency alone
confers neither readiness nor landing authority.

A conflict stops automatic currency work. Resolve only a mechanical conflict
whose exact stages and destination are authorized; ask when resolution requires
a behavior decision. Continue the same Remembrancer run after resolution and
use `review-cycle` for changed content. Omp shutdown ends processing; resume
work through the same run, not a background replacement.

## Landing a pull request

When the invoking workflow and user authority permit landing, follow the shared
[`landing contract`](references/land-the-pull-request.md) for its gate and
exact-head squash. Base maintenance and readiness do not themselves authorize
landing.

## After the merge

Read CI for the resulting head through `review-cycle`'s wait rules. A head
change invalidates earlier CI evidence. Fix failed checks, report unavailable
logs as an evidence blocker and use the bounded wait for pending checks. A
process can merge without an agent turn but cannot assess review or readiness.
Take the harness's catch-up look before resuming PR work; answer direct user
questions first.

`undertake` retains its issue-specific review, readiness gate and first
readiness report. Direct PR work uses the shared maintenance path without
inheriting those steps.

## Validation and completion

This policy applies to ordinary repository work and PRs. Completion requires
observed success from applicable project gates: tests, linters, formatters and
validation. Prefer focused checks during iteration and broader local validation
at meaningful checkpoints when its cost is justified. A failure reproduction
or experiment is unnecessary. Read
[`docs/testing-standards.md`](../../docs/testing-standards.md) when writing,
changing or reviewing tests.

Push and read established CI. Preserve required validation and security. Only
explicit owner direction may reduce CI scope or spending; disclose lost
coverage and report failed or unrun checks accurately.

## Recurring CI costs

Read this policy before proposing or changing CI enforcement. Consider a new
check's value, runtime, trigger frequency and external cost, as well as its
recurring execution, review, triage and maintenance costs. Prefer established
validation and regression coverage, appropriate timeouts and change selection.
Routine tests, bug-fix regressions, typechecks, necessary builds and coverage
using existing project patterns are part of delivery.

Obtain owner approval before adding a material new paid service or other
clearly significant recurring spend. Avoid paid benchmarks merely to estimate
proposal cost and redundant enforcement already covered by existing checks.
Tests of testing machinery remain prohibited unless that machinery is the
shipped product. CI is the gate: use established project gates rather than
inventing a new gate for each task.
