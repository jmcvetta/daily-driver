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

Open the GitHub PR for the current feature branch, or update the one that is
already open.

This skill is the orchestrator. The title convention lives in `pr-title` and
the body structure in `pr-body`; invoke each rather than restating it, so that
a later edit to a title or a body follows the same rules whether or not it
arrived through here.

The GitHub calls behind each step below differ by harness.
[`references/claude.md`](references/claude.md),
[`references/omp.md`](references/omp.md),
[`references/antigravity.md`](references/antigravity.md),
and [`references/codex.md`](references/codex.md) name them, operation by
operation, in the order this file raises them.


Branch
------

- If the current branch is `master`:
  1. Stop working
  2. Emit an error
  3. Await input


Already Existing PR
-------------------

First check whether a PR already exists for the current remote push head — see
the reference files for the lookup. For ordinary and resume work, that is the
current task branch. For the verified primary-held designation mapping, it is
the designated branch resolved from the local execution branch's upstream.
If a PR exists, update that PR rather than creating another.

- Inspect the existing title and body, then update only stale or incorrect
  fields. Leave accurate metadata untouched; make no write when both fields are
  accurate. The title follows `pr-title`, and the body follows `pr-body`.


Title
-----

Follow `pr-title`.


Body
----

Follow `pr-body`.


Initial State
-------------

- Open the PR as a draft

Keep it current
---------------

**Every PR the agent opens gets ongoing base-branch maintenance**, including
drafts and direct PR work outside `undertake`. Start after opening the PR,
before ending this workflow. Updating an existing PR reuses its watch or
starts a missing one; reaching ready never starts a second watch. No issue,
claim, or undertaking milestone is required.

Omp's optional read-only shadow ledger does not satisfy this requirement or
replace the active harness route. Its observations and proposed actions are
not agent delivery or uninterrupted supervision.

Use the active harness reference's currency checkpoint and continuation route.
Read the PR's actual base ref, then compare the head with that branch's live
tip; `base.sha` is the PR's pinned base commit and does not prove current
branch currency. Bracket the compare with reads of
`branches/<URL-encoded base ref>` in the base repository. Only matching live
tips around a valid compare establish currency or staleness. Revalidate the
PR state, head, base ref and live tip, and repeat that bracket immediately
before a stale update. Changed, incomplete or inconsistent evidence never
authorizes a write. Draft, blocked and unknown merge-state labels do not
authorize an update. Merge a proven stale base with the server-side
expected-head update-branch call, never a rebase or force-push.

Check every two minutes where the harness supports durable continuation.
Reuse one pending wake or running watch per PR. Attempt currency updates even
when current-head CI is in flight; assess CI on the resulting head after an
update. A clean merge needs current-head CI, not another review of an unchanged
diff.

Stop automatic updates on a conflict. Resolve only a plain mechanical
conflict; ask when resolution requires a behavior decision. After resolution
is pushed, resume maintenance and use `review-cycle` for the changed content.
Never merge the PR itself or change its readiness just because currency is
settled.

The watch ends on merge, close, or the user's instruction to stop. Completing
implementation does not end supervision of its open PR. Before any stop-time
push, cancel the actor; a stale wake cannot clear a hold or restart a stopped
actor. Recover only a continuation with independently recorded internal
retirement, after reconciling current PR state and restrictions. Never infer a
legacy stop cause. An explicit stop remains controlling. Report a failed watch,
unsafe or unavailable recovery, or unavailable durable route with the actual
recovery or owner-resume requirement; do not claim unattended maintenance on a
harness that cannot provide it. Continue other permitted repair and readiness
work under the original assignment; ordinary recovery does not require a new
request.

Landing a pull request
----------------------

When an invoking workflow and user authority permit landing, read the shared
[`landing contract`](references/land-the-pull-request.md) before its gate or
merge. It supplies the ordered PR-level reads, exact-head squash procedure,
and active-harness routes. It grants no merge authority by itself; ordinary PR
maintenance and readiness never imply permission to merge.

After the merge
---------------

Read CI for the resulting head through `review-cycle`'s wait rules. A head
change invalidates earlier CI evidence. Fix failed checks; report unavailable
logs as an evidence blocker, never green. Pending checks use its bounded wait.
A process can merge without an agent turn but cannot assess review or
readiness. Before resuming PR work, take the harness's catch-up look. Answer
direct user questions first under the constitution; a catch-up look is not a
prerequisite for answering from known evidence.

`undertake` invokes this maintenance and retains its review, ready gate, and
first readiness report. Direct PR work does not inherit those issue-specific
steps. A clean base merge earns no review round; a conflict resolution or
other content change follows `review-cycle`.


Github Issues
-------------

If this PR was created to fix/implement a Github Issue, reference it. Deciding
that there is an issue to reference is this skill's call; the section's format
and placement in the body belong to `pr-body`.


Validation and completion
=========================

This policy applies to ordinary repository work as well as pull requests.
Reading it does not start PR creation.

Completion requires observed success from all remaining applicable project
gates: tests, linters, formatters, and validation. Expected success is not evidence.

Prefer the narrowest relevant local check that answers the current engineering
question. Use focused tests or checks during iteration, and avoid repeated
full-project runs after small changes when focused evidence covers the change.
Run broader local validation at meaningful checkpoints when its cost is
justified. A failure reproduction or experiment is not required. Read
[`docs/testing-standards.md`](../../docs/testing-standards.md) when writing,
changing, or reviewing tests.

Read this skill for PR operations and CI-enforcement changes, not before each
local test, linter or formatter.

Push and read CI. Never bypass or remove validation for cost or effort. Only
explicit owner direction may reduce CI scope or spending: disclose lost
coverage; never claim removed or unrun checks passed, hide failures, weaken
security, or skip required tests.


Recurring CI costs
==================

This policy applies before proposing or changing CI enforcement. Read it at
that action, not only when opening a PR. Reading the policy does not authorize
opening a PR.

New CI checks add recurring execution, review, failure-triage and maintenance
costs. Consider the check's value, runtime, trigger frequency and external
cost. Prefer established validation and regression coverage; avoid duplicate
checks and work that is gratuitously long or runs more often than needed.
Routine tests for approved code, bug-fix regressions, typechecks, necessary
builds and coverage integrated through existing project patterns are part of
delivery, not a separate approval process.

Obtain owner approval before adding a material new paid service or other
clearly significant recurring spend. Ordinary repository validation does not
need separate cost approval. Do not run paid benchmarks merely to estimate a
proposal's cost.

Use existing project patterns and appropriate timeouts and change selection.
Do not create redundant enforcement when existing checks cover the need. Keep
established project gates and required coverage intact: never disable or
weaken checks or security, hide failures, or treat unrun checks as passed.
Tests of testing machinery remain prohibited unless that machinery is the
shipped product.

**CI is the gate** means use established project gates. It does not instruct
you to invent a new gate for each task.
