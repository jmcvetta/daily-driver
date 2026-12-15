---
name: issue-body
description: >-
  Use whenever a GitHub issue body is written or revised. Selects the contract
  by effective issue kind, with that kind's readiness and completion test, the
  grounded `task` handoff, the class section every assignable epic story
  carries, and the frontier research exception. Not for labels, issue
  relationships, or pull request bodies.
---

# Issue body

What a GitHub issue's body must carry, decided by the label the issue carries.
A body is written through `issue`, or by a session editing one directly —
both routes land here, which is the point: **there is no edit of an issue
body that bypasses this contract.**

The label decides which rules apply, and `issue-labels` owns the label. Work
from the **effective** label — the one the issue carries after the requested
change — not the one it carried before: relabelling `proposal` to `task`
makes it a task body from that edit onward.

Each of the eight managed kinds has a contract. `task`'s grounded handoff and
fixed opening are defined below. The `research`, `bug`, `proposal`,
`specification`, and `human` contracts are in
[`references/kind-contracts.md`](references/kind-contracts.md).
`epic` owns the parent contracts for both `epic` and `discovery`; invoke
[`epic/SKILL.md`](../epic/SKILL.md) rather than copying them here.
`issue-labels` owns kind selection. `story` and
unrelated labels add no body contract.

These are information requirements, not a quota of headings. Keep small
issues small, omit inapplicable fields, and do not invent facts. Separate
supplied observations, inspected evidence, assumptions, and open questions.
Kind eligibility and body sufficiency are separate: an eligible kind's body
can still fail its readiness test. A valid proposal remains non-executable,
and a complete human handoff remains human work.

When a body changes, use the effective kind after a requested relabel.
Preserve valid requirements, evidence, and provenance history. Remove obsolete
task-format scaffolding when it no longer applies, retaining its substantive
information in the selected contract. Do not migrate unrelated issues or
reflow a body for an unrelated label or state change.

**Class metadata is separate from the task template.** A `task` carries its
`## Model class` section in the fixed task shape. A `research` or `bug` issue
carries one only when it is an assignable epic story (see `Assignable stories`
below) or a frontier research assignment. It then carries just that section and
its rationale, and does not inherit the task template, haiku, implementation
map or fixed body shape. Every kind uses its own contract and gains no task
sections or generic template. Standalone bug filing and ordinary standalone
research stay unchanged and need no class.

**The routes are per harness, and they live beside this file.** The calls
that open an issue or replace its body are in
[`references/claude.md`](references/claude.md),
[`references/omp.md`](references/omp.md),
[`references/antigravity.md`](references/antigravity.md),
and [`references/codex.md`](references/codex.md). The selected non-task contracts
are in [`references/kind-contracts.md`](references/kind-contracts.md); the
epic format remains in
[`epic/SKILL.md`](../epic/SKILL.md#the-epic-body). The class definitions and
changeable routing guidance are in
[`references/model-classes.md`](references/model-classes.md). Read the
applicable route and shared contract before the first call.


The task body
=============

Six information requirements. **They are requirements on information, not a
quota of paragraphs** — a small task stays small, and inapplicable detail is
omitted rather than manufactured into boilerplate. The fixed shape below gives
each requirement its named section.

1. **Outcome and reason.** The observable change, current behaviour, and why
   the change is needed.
2. **Scope.** What changes, what remains unchanged, and explicit non-goals.
   One task is one reviewable pull request; use `epic` only where its gates
   hold.
3. **Grounded implementation map.** Scale repository investigation and
   pointers to the task's complexity and what the assigned worker needs.
   Cite relevant files, symbols, tests or gates when useful; never invent a
   path, API, command or detail.
4. **Settled design.** Resolve substantive contracts, invariants, edge cases,
   and compatibility or migration requirements. Routine local choices remain
   with the implementer.
5. **Acceptance and verification.** State observable pass/fail conditions,
   existing coverage, plausible regressions, and relevant project gates.
   Where integration uncertainty could invalidate the implementation route,
   name the bounded proof and the evidence that counts. For deployment work,
   record authoritative state and configuration, sensitive returned-state
   protection, recovery and resume requirements, and the approved resource
   lifecycle where they apply. Do not add mandatory headings or impose these
   details on unrelated work.
6. **Model class.** Choose the lowest class in
   [`references/model-classes.md`](references/model-classes.md) that can
   reliably implement the settled work. Before selecting a higher class,
   complete the planning pass below and reassess the improved handoff. Do not
   weaken scope or checks to choose a cheaper route. For research, frontier is
   the only class exception and does not add the task template.

**Assess, improve, reassess.** Make a provisional class assessment and name
the uncertainties, discoveries, or decisions that drive it above the cheapest
class. Resolve each one the author can answer without implementing the task:
inspect the relevant repository context, choose established patterns, settle
contracts and edge cases, and identify the applicable checks. Put the results
in the body, then assess the class again from the work that remains. Repeat
only while further planning can lower the class or materially reduce execution
risk. Stop when the remaining difficulty is intrinsic or additional detail
would not change the handoff. This planning is part of issue authoring; it
neither starts implementation nor requires an exhaustive specification.

**Write for the assigned worker, not for the author.** The planning agent is
ordinarily more capable than the worker its class selection routes to, and
nothing the author knows reaches that worker except through the body. A fact
the author read out of the repository, an inference drawn while planning, a
decision settled on the way to the issue: each goes in the body, or the
worker must reproduce it with less capability. Judge what counts as a routine
local choice against the assigned class, never against the author — a choice
that took the author reasoning is not routine for a cheaper worker. Settling
a decision in the issue spends nothing the author has not already spent;
leaving it open spends capability the worker may not have.

An issue body is a requirement source, not original user approval. Later issue
edits do not silently cancel agreed requirements for active work.

**Specification-backed task variant.** Each new task carries
`Canonical: <repository-relative document path>@<full merged commit SHA>`,
`Approval: <exact issue-comment or pull-request-review URL recording explicit
operator approval>`, allocated stable requirement IDs and explicit exclusions.
The task also owns its implementation map, verification and class. Read the
document at that exact commit; verify that the commit is the corresponding
specification's merged `master` revision, the approval belongs to its issue or
merged specification PR, the IDs exist, allocation and exclusions are clear,
and decomposition was separately agreed. Agent review or a silent merge is
not product approval. Missing, ambiguous, inaccessible, unmerged or mismatched
evidence blocks precisely and routes to `epic`; never select the latest revision.
A parent publication record is an optional index, not another permission source,
and cannot override accessible equivalent evidence. Existing parent-record
bindings and tasks pinned to a path and SHA remain valid under their original
contract. The document owns behavior and acceptance.

**A task body opens in a fixed shape.** Its parts appear in this order:

1. **A one-line summary.** The first line states the observable outcome.
2. **A haiku.** Immediately after the summary, separated by a blank line:
   three 5-7-5 lines, italicised line by line, as
   [`HAIKU.md`](../../HAIKU.md) shows.
3. **`## Problem`.** The current defect or unmet need, and the impact it has.
   A feature describes a capability gap here: `## Problem` does not claim that
   existing behavior is broken.
4. **`## Desired behavior`.** The requested observable outcome, stated
   independently of its implementation — what an operator or consumer can
   observe once the work lands, not a menu of candidate solutions.
5. **`## Model class`.** Immediately after `Desired behavior`, before
   `Evidence`. Its first paragraph is exactly one backtick-wrapped lowercase
   class token; one short rationale paragraph follows.
6. **`## Evidence`.** The grounded map the worker would otherwise rediscover
   with less capability: relevant files and symbols, current behavior,
   repository evidence, tests, gates, and compatibility constraints.
7. **`## Implementation`.** Settled decisions, required constraints and
   invariants, and concrete steps where they are known. Name the technical
   choices deliberately left to the executor, and the decision criteria or
   bounded proof those choices need.
8. **`## Acceptance`.** Observable pass/fail conditions and the exact
   applicable checks, including existing coverage the change must keep.
9. **`## Scope`.** What remains unchanged, the non-goals, and the
   authorization limits.

`Problem` and `Desired behavior` replace the older `Human brief`, and the
named sections replace its generic `Detail`: never carry both forms. A small
task stays small, in short paragraphs rather than manufactured boilerplate,
but the explicit sections are not collapsed back into a generic `Detail` —
the distinction between the defect or unmet need and the requested behavior is
what orients the worker.

Where the work has nontrivial components, flow, state, or data movement,
`## Problem` or `## Desired behavior` may include one Mermaid
diagram that reveals that structure. The diagram is optional, not a quota:
omit it when prose is clearer or the structure is trivial. A diagram replaces
prose that would otherwise explain the same structure — never acceptance
criteria, never an exact contract, and never the dependency graph, which
stays authoritative for execution ordering. Where a diagram and the text
disagree, the text wins and the diagram is corrected in the same turn. No
decorative or duplicate diagrams, no progress checklists, and no second
hand-maintained dependency record.

The class is implementation metadata, not authoring, review, judging, effort,
or concrete-model provenance. A task body has no trailing `Model:` or
`Effort:` line — that is class metadata's own shape, immediately below
`## Desired behavior`, and is a different thing from `provenance`'s block,
which sits below a `---` rule at the very end of the body and this rule does
not touch. This shape is `task`'s alone; an `epic` body is untouched.

Every complete issue-body draft follows the active harness route for
provenance. For Omp GitHub writes, keep the authored body free of a new block;
the wrapper attaches and deduplicates attribution. Other routes include the
block they will publish. Withholding a live write does not remove the
provenance requirement. Follow `provenance`'s placement, field, and
distinct-attribution rules on an edited issue.


**Relationships are edges, not prose.** What an issue waits on is
`issue-deps`' to record; the body states only what an edge cannot.


The readiness test
==================

Apply the selected kind's readiness test before unattended work starts.
Eligibility of a kind does not make an issue body sufficient. Resolve
repository-answerable gaps. Ask only for intent or another prerequisite that
cannot be answered from available evidence. Do not silently change a bug or
research issue to `human` because an agent is blocked.

Before an issue is presented as ready, ask: can the assigned route deliver the
settled work from the issue and referenced repository context without making
an unstated product or architecture decision?

- For `task`, ask whether an implementer at the issue's assigned class — not
  the author — can implement from the issue and referenced repository context
  without making an unstated product or architecture decision, and without
  rediscovering a fact or decision the author already reached.
- For `research`, ask whether an agent can investigate without guessing its
  purpose, evaluation criteria, permitted actions, or expected output. The
  unknown answer is not itself a defect.
- For `bug`, ask whether the incorrect behavior and expected contract are
  clear enough to begin bounded diagnosis. A reproduction is not mandatory.
- For `proposal`, readiness is for discussion only, never unattended
  implementation.
- For `specification`, readiness is for interactive collaboration, not
  unattended execution; unresolved decisions are expected on the issue.
- For `human`, readiness is for the responsible person to act without
  reconstructing the request. It is never agent-execution readiness.
- For `epic`, use both decomposition gates and the current graph, respecting
  explicit scheduling constraints not represented by edges.

Before presenting a task as ready or dispatching it, challenge the handoff from
the assigned worker's perspective using the question above. Ask what that
worker would still need to discover or decide, whether the remaining work fits
its class, which findings or decisions from planning are absent, and whether
the worker can verify completion without inventing the test strategy. Resolve
repository-answerable gaps, record actual decisions and constraints, and
reassess the class after improving the body. Where the remaining difficulty is
intrinsic, retain the necessary higher class and explain it rather than hiding
the gap. Name relevant files, symbols, tests and gates where needed for the
worker; do not manufacture detail for a simple task. Meaningful acceptance and
verification remain required. Routine local choices stay with the implementer.

For an executable evaluation command, resolve the subject and semantic judge
independently from the actual target, experiment, task defaults and explicit
overrides. A subject selector alone does not establish a non-default judge:
when `JUDGE` is unset, the task-pinned `agent_judge` remains in effect. Check
the selected judge's execution session and authorization boundary as well as
route compatibility. When the default route is not authorized, do not present
an unqualified command as executable. The issue body must either use a
supported validated alternative `JUDGE=<id>` in the execution, recording and
rerun paths, or include this exact sentence: “Not ready for unattended
execution; the operator must select an authorized judge before any run.”
Omit the unqualified command or mark it explicitly as non-executable until
selection. A warning outside the body does not make an unsafe command ready.
Do not infer a judge from the subject, invent a selector, alter grading
criteria, disable semantic grading, or treat the handoff itself as approval.
Preserve a caller-supplied valid judge, subject selection, bounds,
rerun restrictions, provenance, approval conditions and required record
fields, including the run identifier, requested and observed identities, and
case outcomes when assigned; carry these through recording and reruns. Keep
explicit completeness checks as acceptance criteria: listing required record
fields does not substitute for checking that each required outcome is present.
An authorized judge remains valid through its supported execution session. This
does not change the default judge or add an approval checkpoint.

When a genuine gap remains, state it precisely and do not present or dispatch
the issue as ready. A truthful parent edge may still be recorded under
`issue-deps`. Do not invent intent, weaken checks or raise the class to hide
the gap. A readiness certificate, checklist or narrated review is not required.

The detailed contracts for research, bug, proposal, specification, and human are in
[`references/kind-contracts.md`](references/kind-contracts.md). The epic
contract remains in [`epic/SKILL.md`](../epic/SKILL.md#the-epic-body).

A repository-answerable question is answered now by the author. An unresolved
user decision makes the issue unready at every class. Missing, duplicate or
invalid class metadata is not a product-readiness defect: assess the grounded
handoff and record the lowest reasonable class and rationale before or during
dispatch. Preserve an explicit recognized class even when its rationale is
missing, and record a grounded rationale without changing its capability
requirement; never default to `routine` without evidence. A `frontier`
assignment needs its rationale, not a separate approval record. Frontier
research remains `research` and carries no task template.

Preserve supplied execution bounds and applicable authority in a handoff.
Do not add an approval checkpoint for a requested operation merely because
it is disabled, unfamiliar, or covered by generic third-party permission
language. Do not invent a separate paid-run approval prerequisite for work
the assignment itself authorizes under `undertake`'s direct-request rule.
Name the applicable authority for a real checkpoint. Preserve genuine
exclusions, required bounds, and fresh-confirmation conditions.
An agent-written handoff is not user approval and cannot waive a restriction.

Assignable stories
==================

Before dispatch, a story must be assignable. Membership does not itself make a
story assignable. **Assignable is not the `task` kind.** It means:

1. An agent-eligible kind — `task`, `research` or `bug`. `proposal`,
   `specification`, `human` and `epic` are never assignable stories.
2. Ready under its own kind's readiness test above, with the kind's contract
   and completion test unchanged. A research story's unknown answer is not a
   defect. A bug story states the incorrect behavior, the expected contract,
   the bounded diagnosis and correction scope, and the completion evidence,
   without inventing an undiagnosed cause or a predetermined fix.
3. Its capability need is assessed from the grounded handoff. Record one valid
   `## Model class` section with a lowercase class token and short rationale
   before or during dispatch, including for research and bug stories. Place
   their section after the kind's opening content and before `provenance`'s
   trailing block. Preserve a supplied valid class.

Missing or malformed metadata does not itself make a substantively ready story
unready. Repair it from the handoff without blindly choosing `routine`. If the
capability requirement cannot be determined, report that uncertainty and use
an available route rather than inventing a class; record the assessment when
grounded. A `story` marker, parent edge or kind label alone proves no readiness.

Resolve repository-answerable gaps before presenting a story as ready, and
preserve valid existing content under the update rule below. Do not invent
scope, silently relabel a kind, or manufacture a replacement issue; report
unresolved intent or an unavailable prerequisite precisely. An open
legitimate blocker does not make a story unassignable.
A GitHub assignee and an available concrete model are not required.

Task completion
===============

A task completes when its specified observable change is delivered and its
required verification passes. A commit or pull request being opened is not
completion by itself. The acceptance criteria and verification in the task
body define the evidence.


Updating a body
===============

An update preserves valid content. The user's content and requirements that
still hold stay; the affected specification changes; and readiness runs again.
Unrelated text is not reflowed and existing issues are not swept. Preserve the
entire original provenance block, including all fields and values, exactly
below the body's closing rule. A `Model:` inside that block is provenance, not
task metadata; never move its fields into the task sections.

When asked to show a revised body, include the complete body and its unchanged
provenance block; attribution is part of the delivered revision, not optional
reporting.

A deliberately revised task emits the new sections and drops the old
scaffolding the revision replaces: the legacy `Human brief`, `Detail` or
`Summary` headings, and the legacy class-metadata `Model:` field that sat below
`Human brief`. None of those is the `provenance` block below the closing `---`
rule, which follows `provenance`'s distinct-attribution rule and stays. An
older body in those legacy forms remains readable and valid; when selecting
one for work, assess it against the class rubric and migrate only that issue
before or during dispatch. Use the grounded handoff to assess legacy
`standard` or `advanced` metadata; preserve its rationale and capability
requirement rather than inferring a class from the old identifier. A valid
`## Model class` section is authoritative when both forms exist.


The model class section
=======================

The section is immediately below `## Desired behavior` and before `## Evidence`:

```markdown
## Model class

`routine`

The API contract and edge cases are fixed; implementation follows the existing
adapter pattern.
```

`undertake` assesses class and, where grounded, records missing or legacy
metadata before or during dispatch for a classed `task`, `research` or `bug`.
When the class is grounded, it attempts the initial class selection once
through the active harness's configuration authority before worktree creation
or claim. Omp uses its effective class role, including model/provider and
effort; Claude Code retains
its supported class-appropriate route. Failure is informational: name the
attempted target, failure and actual route, then continue ordinary work without
confirmation or repair. Later operator choices and resume never reselect.
Claim comments and execution records retain the observed model.

Reassessing after creation
==========================

After GitHub creates a new issue whose `Model class` section names
`intermediate`, `complex`, or `frontier`, and before reporting or handing it
off, the authoring agent asks itself:

> Can we improve the specification of this issue such that it can be worked by
> a cheaper class of model?

Use the class on the issue as created, not a provisional class. The check is
internal, not a question for the operator or a comment on the issue. A new
issue assigned `routine`, `mechanical`, or no model class does not trigger it,
and an ordinary edit or dispatch of an existing issue does not trigger it.

If the answer is yes, revise the same issue through `Updating a body` and
rerun `The readiness test`: settle the missing decisions without removing
requirements or weakening checks, preserve the issue's kind, scope, attribution,
and operator approval constraints, and record the lowest class that can
reliably deliver the complete handoff with its rationale. A lower class can
still be above `routine`; do not split the issue or start implementation. If
the answer is no, retain the necessary class and its rationale. Intrinsic
difficulty leaves the necessary class in place. Report the class actually on
the issue after the check.
