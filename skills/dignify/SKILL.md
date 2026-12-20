---
name: dignify
description: >-
  Use for `/dignify` to prepare one named GitHub bug report or proposal for
  handoff or a decision, and bug reports in parallel, without starting
  implementation.
---

# Dignify issues

For one named issue, read its current kind and use that kind's contract. A
`bug` follows the existing behavior below. A `proposal` follows the proposal
decision flow; it never enters the bug readiness or auto-filed-title path.
Do not accept, defer, or reject a proposal for the operator.

## Bug reports

Prepare one report for handoff using the
[`task` body contract](../issue-body/SKILL.md). Only after the task readiness
test passes, publish the revised body on the same issue and replace its `bug`
label with `task`. For an auto-filed report, preserve its exact original title
in the task's Evidence section as `Original bug report title: <title>`, without
duplicating an existing equivalent record. When the title begins with
`[auto-filed]` followed by whitespace and a nonempty description, remove that
marker and its following whitespace from the live title only after the body and
label writes succeed. Keep manual titles unchanged.

If a gap prevents readiness, report it and leave the issue unchanged. Do not
assign, dispatch, or implement the task. A report that remains a bug keeps its
exact original title.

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
  task-ready pull request. Rewrite the body under the task contract, swap
  `proposal` for `task` in one label operation, then read the issue back.
  Verify the unchanged title, complete body, preserved evidence and provenance,
  and exactly one effective `task` kind before reporting conversion. If
  acceptance requires research or decomposition, report the existing research
  or epic handoff instead; do not force a task conversion.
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

For both a single bug report and every bug batch conversion, read the issue
back and verify the expected title, complete body, preserved evidence and
provenance, and exactly one effective `task` kind before reporting success or
dispatching. Report any failed title write as a partial conversion and do not
dispatch it.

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
only its assigned report's readiness assessment and any in-place body, label,
and title writes; it returns the issue reference and either the confirmed ready
task, the duplicate target, or the exact readiness or write gap. For a ready
conversion with a leading `[auto-filed]` marker, retain the exact original
title in the body and remove the marker from the live title only after the body
and label writes succeed. Manual titles remain unchanged. Workers do not create
tasks, assign or dispatch work, implement fixes, or create the epic.

Each worker reads the original issue title and, for an auto-filed report,
retains that exact title in the task's Evidence section as `Original bug report
title: <title>`, without duplicating an existing equivalent record. After the
body write and successful `bug`-to-`task` label swap, the worker removes a
leading `[auto-filed]` marker and following whitespace from the live title only
when a nonempty description follows. Manual titles are unchanged.

If workers find overlapping defects after launch, pause all affected writes.
The orchestrator resolves the overlap first, names one canonical task and
writer, and leaves duplicate reports unchanged. Do not let competing reports
both become tasks. Resume unaffected workers and retain successful independent
conversions.

The orchestrator waits for every worker to settle. If any distinct report
remains unresolved, unready, or failed to convert, report each result and do
not create an epic; keep successful in-place conversions. Reuse a canonical
ready task in the batch rather than creating a replacement. Once every
distinct bug has a ready handoff, apply [`epic`](../epic/SKILL.md)'s sizing,
plan-agreement, issue reuse, and body rules. Search for a matching epic before
creating one. Create or reuse an epic only when at least two independently
deliverable ready tasks remain after deduplication. The child issues already
exist: do not create replacements. After the plan is agreed, use
[`issue-deps`](../issue-deps/SKILL.md) to attach and verify each child and
reconcile its `story` marker. Preserve unrelated existing parent edges and
report conflicts; do not silently reparent a child. Do not invent blocker
edges or list child membership in the epic body.

If deduplication leaves fewer than two independently deliverable ready tasks,
create no epic. Report the ready task or tasks and any duplicate references.
