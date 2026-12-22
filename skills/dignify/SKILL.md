---
name: dignify
description: >-
  Use for `/dignify` to prepare one named GitHub bug report or proposal for
  handoff or a decision, and bug reports in parallel, without starting
  implementation.
---

# Dignify issues

When the source issue is known, set the
[temple-prefixed dignify title](../session-title/SKILL.md#dignifying-an-issue)
before the first GitHub write or worker dispatch. Keep it for the entire
dignify session, including after creating a separate task.

For a bug batch, normalize repeated references first, then use the distinct
source issue count in the
[bug-batch title](../session-title/SKILL.md#dignifying-an-issue). Do not change
that count when overlap analysis or handoff changes the resulting task count.

For one named issue, read its current kind and use that kind's contract.
*** End Patch Patch A
`bug` follows the existing behavior below. A `proposal` follows the proposal
decision flow; it never enters the bug readiness or auto-filed-title path.
Do not accept, defer, or reject a proposal for the operator.

## Bug reports

Prepare one report for handoff using the
[`task` body contract](../issue-body/SKILL.md). Only after the task readiness
test passes, open a separate `task` issue with the report's task-ready content
and a reference back to the source. Keep the source issue's title, body, and
`bug` label unchanged. For an auto-filed report, preserve its exact original
title in the task's Evidence section as `Original bug report title: <title>`,
without duplicating an existing equivalent record. Remove a leading
`[auto-filed]` marker and following whitespace from the new task title only
when a nonempty description follows. Keep manual titles unchanged. Verify the
new task and its source reference before commenting on and closing the source;
closure records handoff, not a fix or delivery. If task creation, title update,
or verification fails, leave the source open. If a task exists but the source
comment or closure fails, report both issues and reuse that task through its
source reference on retry rather than creating a duplicate.

If a bug report is not task-ready, report the specific gap and leave its title,
body, and `bug` label unchanged. Do not assign, dispatch, or implement it.

## Proposal decisions

Investigate repository-answerable questions first. Preserve useful existing
content, evidence, constraints, and provenance; proposals retain their title.
Update any proposal body under the
[`proposal` contract](../issue-body/references/kind-contracts.md#proposal),
and keep unresolved decisions explicit. Ask the operator only for remaining
acceptance, product, architecture, scope, or owner trade-off decisions. Give a
recommendation when repository evidence supports one. The `/dignify` request
and technical completeness are not acceptance.

Finish with one explicit outcome:

- **Ready:** Use this only when acceptance is already recorded or the operator
  accepts during the interaction, and the complete proposal fits one settled,
  task-ready pull request. Open a separate `task` issue under the task body
  contract, with a reference to the proposal and its relevant evidence. Preserve
  the proposal title on the new task and keep the source title, body, and
  `proposal` label unchanged. Verify the new task and source reference, comment
  on the proposal with the task link,
  then close the proposal to record handoff, not implementation or delivery.
  Verify the source state and link. If task creation, title update, or
  verification fails, leave the proposal open. If a task exists but the source
  comment or closure fails, report both issues and reuse that task through its
  source reference on retry rather than creating a duplicate. If acceptance
  requires research or decomposition, report the existing research or epic
  handoff instead; do not force a task conversion.
- **Needs decisions:** Ask precise questions for unresolved operator-owned
  choices. Keep the issue a `proposal`; if its body changed, verify the
  recorded proposal contract and exactly one `proposal` kind. Report this as
  a completed dignification outcome, not a failed conversion.
- **Deferred:** Only on an explicit operator deferral, record the rationale
  under the proposal contract and retain the `proposal` kind. Verify the body
  and kind. Deferral is not delivery.
- **Declined:** Only on an explicit operator rejection, record its rationale
  and use `issue`'s existing `not_planned` disposition route. Verify the
  recorded disposition; do not represent rejection as implementation.

Never create proposal or mixed-kind batches. Do not implement, assign, or
dispatch the resulting work.

For a single bug report and every bug batch handoff, read back each new task
and verify its title, complete body, preserved evidence and provenance, exactly
one effective `task` kind, and reference to its source before closing the
source. Verify the source comment, task link, unchanged title and body, retained
original kind label, and closed state before reporting the handoff.

Bug batches
===========

For a prompt naming multiple bug reports, normalize repeated references to
the same issue before doing any work. Read each distinct report and check for
overlap with the other reports and existing canonical work. Group reports
describing the same defect under one canonical task: reuse an existing
canonical ready task when it covers the requested work; otherwise designate
one report as the canonical candidate and leave its duplicates unchanged.
Report each duplicate and the canonical issue reference.

After this preflight, delegate one worker per distinct bug. Each worker owns
only its assigned report's readiness assessment and new task handoff; it
returns both issue references or the duplicate target, or the exact readiness
or write gap. For a ready handoff with a leading `[auto-filed]` marker, retain
the exact source title in the task body and remove the marker from the new task
title only after creating the task. Manual titles remain unchanged. Workers do
not assign or dispatch tasks, implement fixes, or create the epic.

Each worker reads the source title and preserves it in the task's Evidence
section for an auto-filed report, without duplicating an existing equivalent
record. The worker never renames or relabels the source issue.

If workers find overlapping defects after launch, pause all affected writes.
The orchestrator resolves the overlap first, names one canonical task and
writer, and leaves duplicate reports unchanged. Do not let competing reports
both become tasks. Resume unaffected workers and retain successful independent
handoffs.

The orchestrator waits for every worker to settle. If any distinct report
remains unresolved, unready, or failed to hand off, report each result and do
not create an epic; keep successful independent handoffs. Reuse a canonical
ready task in the batch rather than creating a replacement. Once every
distinct bug has a ready handoff, apply [`epic`](../epic/SKILL.md)'s sizing,
plan-agreement, issue reuse, and body rules. Search for a matching epic before
creating one. Create or reuse an epic only when at least two independently
deliverable ready tasks remain after deduplication. Use the new ready task issue
numbers as epic children, never the closed source report numbers; do not create
replacement children. After the plan is agreed, use
[`issue-deps`](../issue-deps/SKILL.md) to attach and verify each child and
reconcile its `story` marker. Preserve unrelated existing parent edges and
report conflicts; do not silently reparent a child. Do not invent blocker
edges or list child membership in the epic body.

If deduplication leaves fewer than two independently deliverable ready tasks,
create no epic. Report the ready task or tasks and any duplicate references.
