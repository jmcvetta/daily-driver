---
name: undertake
description: >-
  Use for an assigned GitHub issue, an explicit undertaking invocation, or a PR
  branch update such as bringing it up to date. Owns the issue-to-result
  sequence, readiness and ongoing base currency; review rounds are
  `review-cycle`'s. An invocation without an issue opens one; ordinary coding
  requests without an issue or invocation do not start it, and reading or
  discussing an issue is not an assignment. Also read its execution policy
  before delegation, retrying an expensive failed check, or an unfinished stop;
  a policy-only read starts no issue.
---

# Undertake

Take an issue through a pull request ready for review, or record a completed
answer-only research result on the issue. Keep an open pull request current.
Use `undertake N`, `undertake merge N`, `undertake retain N`, or
`undertake retain merge N`. Plain undertaking stops at ready for review.
`retain` preserves the invoking model, provider and effort for initial
routing; `merge` continues from readiness to direct landing only when the
landing contract holds. `retain merge` applies both modifiers independently.
Both retain the review, CI, readiness, stop and explicit-hold rules.

Read the active harness route before claiming:
[`Claude Code`](references/claude.md), [`Omp`](references/omp.md),
[`Antigravity`](references/antigravity.md), or [`Codex`](references/codex.md).
Read `task-worktree`'s active harness route before establishing the worktree.
Read each shared reference at the step named below before taking its action.

## Execution policy outside the issue sequence

Read [`execution-policy.md`](references/execution-policy.md) before delegation,
an unfinished stop, or repeating an expensive failed check, including in work
without an issue.

## Open the issue

When an issue is already assigned, proceed to `Title the session`. Otherwise,
read [`issue-intake.md`](references/issue-intake.md) before searching and opening
an issue through `issue`.

## Title the session

Read the issue title, then read [`session-title`](../session-title/SKILL.md)
and its active harness route — [`Claude Code`](../session-title/references/claude.md),
[`Omp`](../session-title/references/omp.md),
[`Antigravity`](../session-title/references/antigravity.md), or
[`Codex`](../session-title/references/codex.md) — to set the session title
before reading the issue body or claiming. If the harness offers no title
surface, report that limitation.

## Read the issue and its edges

Read the body, parent, sub-issues, blockers and comments using the active
harness issue client and `issue-deps`. Read
[`readiness-and-identity.md`](references/readiness-and-identity.md) before
assessing readiness, selecting the initial class, or establishing the task
identity. Apply `issue-body` and `issue-labels` to the handoff.

## Establish task worktree

For repository-changing work, establish the task root with `task-worktree`
before repository research. Use the recorded resume branch where applicable:
fetch its exact remote ref and attach the task worktree to it rather than
recreating it from the base or using a fresh designation, keeping the
branch-selection and collision rules in
[`readiness-and-identity.md`](references/readiness-and-identity.md). For
answer-only research without a resume branch or existing PR, continue in the
current checkout without a worktree.

## Claim the issue

Read [`claim.md`](references/claim.md) before posting the claim, after task
identity and readiness are established and before implementation.

## Implement

Read [`implement.md`](references/implement.md) before implementation,
delegation, evaluation, deployment provisioning, or completing answer-only
research. After an expensive verification failure, isolate the failed stage
under [`execution-policy.md`](references/execution-policy.md)'s
expensive-failure rule before repeating unrelated setup and checks. Attribute
contributions through `provenance`.

## Open the draft

For repository changes, read
[`pull-request-stages.md`](references/pull-request-stages.md) before pushing,
opening or adopting a draft, review, readiness, currency maintenance, or landing.
Push the branch and open or adopt the draft through `pr`.

## Operational escalation

Read [`operational-escalation.md`](references/operational-escalation.md) before
classifying a blocked operation, requesting a contribution, transferring work,
or clearing a blocker.

## Review the head

Invoke `review-cycle` on the stable pushed head while CI runs.

## Fix, answer, resolve, push

Use `review-cycle` to handle findings and batch corrections.

## Verify the fix delta
Use `review-cycle` for independent verification of each applicable fix batch.

## The gate

Read [`readiness-gate.md`](references/readiness-gate.md) before a readiness
transition, returning a PR from draft after a later round, or applying
`Review evidence`. Apply its undertaking-specific checks and the shared
[`review-cycle` gate](../review-cycle/references/readiness.md). Then have
`review-cycle` perform the ready write.

## The first readiness report

Read [`the-milestone.md`](references/the-milestone.md) before publishing the
first readiness report: once the gate holds and while the PR is still a draft,
post the report on the pull request, then mark ready.

## Ready for review

Apply the gate, publish or find the first readiness report, then have
`review-cycle` mark the PR ready through its active harness route.

## Keep it current

Use `pr` to maintain the pull request against its base. Take its catch-up look
before resuming work on an open PR.

## Merge the pull request

In `merge` mode, apply `pr`'s landing contract after readiness.

## The wrap-up

Read [`stops-and-reporting.md`](references/stops-and-reporting.md) before a
stand-down wrap-up, direct stop, orchestrator report, or paused-condition
classification. Follow `The wrap-up` when the orchestrator relays stand-down.

## The stop

Follow `The stop` in `stops-and-reporting.md` when the user stops this
undertaking directly.

## Reporting to an orchestrator

Follow `Reporting to an orchestrator` in `stops-and-reporting.md` when this
undertaking is dispatched by `embark`.

## Where it stops and waits

Apply `Where it stops and waits` in `stops-and-reporting.md` to pauses and
unfinished conditions. Reading or discussing an issue alone starts no
undertaking. An epic is coordinated through `epic`; a noticed bug is reported,
not implemented here, except for the Daily Driver automatic-reporting route.
