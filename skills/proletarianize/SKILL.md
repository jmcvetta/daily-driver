---
name: proletarianize
description: >-
  Use for `/proletarianize` with one GitHub issue number to make a task
  routine-ready in place, propose an approved decomposition, or report why it
  cannot be proletarianized.
---

# Proletarianize a task

Prepare one task handoff for routine-class delivery without implementing or
starting the task. Accept exactly one GitHub issue number. Do not assign,
dispatch, create a worktree, or open a pull request.

Read the issue, its kind labels, class metadata, and direct parent before
assessment. Proceed only when it carries `task` as its sole issue-kind label.
For another kind, no kind label, or conflicting kind labels, report:

> This issue cannot be proletarianized.
>
> <reason>

Leave GitHub unchanged.

## Assess the handoff

Apply [`issue-body`](../issue-body/SKILL.md)'s assess-improve-reassess pass and
task-readiness test; do not define another test or copy its planning method.
Identify the discoveries, substantive choices, or verification gaps that raise
the provisional class above `routine`. Inspect repository context and resolve
every gap the author can answer without implementing the task. Reassess the
remaining work using [`issue-body`'s class rubric](../issue-body/references/model-classes.md).

Preserve the requested behavior, scope, acceptance evidence, authorization
limits, exclusions, valid existing content, and attribution. Do not hide
uncertainty, remove requirements, or weaken checks to lower the class.

## Improve one task in place

When the complete outcome fits one task and repository-answerable planning
makes it ready at `routine` or lower, revise that same issue through
[`issue`](../issue/SKILL.md). Retain the `task` label and record the lowest
grounded class with its rationale, following `issue-body`. Preserve all valid
requirements and existing attribution.

An existing `mechanical` task is already at or below the requested capability;
do not rewrite its class. If the improved handoff still requires a class above
`routine`, leave the issue unchanged and report that it cannot be
proletarianized with the reason.

## Propose a split

Use this outcome only when the complete work cannot become one routine-ready
task. First apply both [`epic`](../epic/SKILL.md)'s sizing gates: the outcome
must require multiple reviewable pull requests, and at least two parts must be
independently mergeable while leaving the repository better and CI green.
A task with an existing direct parent cannot be split here; if it needs a split,
report that it cannot be proletarianized and explain the parent constraint.

Every proposed child must pass `issue-body` task readiness at `routine`, or at
`mechanical` where the lowest-class rubric supports it. If either epic gate
fails or any child remains above `routine`, leave GitHub unchanged and report
why the issue cannot be proletarianized.

Present the complete plan for operator agreement before any write. Include:

- Every complete child task body, its class rationale, and acceptance checks.
- Every required dependency edge and the evidence for it.
- Conversion of the original issue to the epic and replacement of its body.

One agreement covers the whole plan, including all child bodies, classes,
checks, edges, and the original issue conversion. The operator may request a
revision. A declined plan or partial approval authorizes no writes. After full
agreement only, invoke [`epic`](../epic/SKILL.md) for the original-issue
conversion, child creation, and graph writes. Use [`issue-deps`](../issue-deps/SKILL.md)
for relationships. Do not create nested epics.

## No-change result

For an unresolved product decision, ineligible input, intrinsically higher-class
implementation, non-routine child, rejected split, or other case where neither
outcome preserves a complete and truthful handoff, report:

> This issue cannot be proletarianized.
>
> <reason>

Leave the issue body, class, labels, and relationships unchanged. Do not add an
issue comment unless the operator separately requests one. Do not modify
`issue-body`, `epic`, or `undertake`; their contracts remain authoritative.
