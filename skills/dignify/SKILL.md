---
name: dignify
description: >-
  Use for `/dignify` to prepare named GitHub bug reports for handoff, alone or
  in parallel, without starting implementation.
---

# Dignify bug reports

For one named report, prepare it for handoff using the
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

For both a single report and every batch conversion, read the issue back and
verify the expected title, complete body, preserved evidence and provenance,
and exactly one effective `task` kind before reporting success or dispatching.
Report any failed title write as a partial conversion and do not dispatch it.

Batches
=======

For a prompt naming multiple reports, normalize repeated references to the
same issue before doing any work. Read each distinct report and check for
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
