---
name: specification
description: >-
  Use when an operator wants to draft, review, and publish a canonical
  specification collaboratively, or when an issue of kind `specification` is
  handed over. Interactive work, not an unattended implementation assignment.
---

# Specification

A specification is an agreed contract for intended behavior and acceptance,
not a project plan. Work interactively with the operator; do not use
`undertake` or `embark` to dispatch a specification issue unattended. A
`proposal` closes on a decision or handoff; a specification completes only
when the approved canonical document is merged and its handoff is recorded.

## Collaborate

1. Read the issue, its references and relevant repository context. Apply
   `issue-labels`, `issue-body` and `issue-deps` to its kind, body and edges.
   Use `issue` to create or update the interactive `specification` issue when
   needed. It carries no implementation model class. Keep questions, research
   references, alternatives, decisions and draft revisions on that issue;
   use research issues for bounded investigations where appropriate.
2. Investigate and answer questions the repository can answer. Apply
   `judgement-call`: choose ordinary engineering details, explain genuine
   tradeoffs, and ask the operator only for unresolved intent or product
   decisions. An agent can research, explain, draft and edit; the issue is not
   `human` merely because the operator must decide or approve.
3. Draft the document in an isolated task worktree under the repository's
   conventional `docs/specs/<feature>.md` path. Apply `task-worktree`,
   `provenance` and the repository's normal change and PR workflows. Iterate
   with the operator and record decisions on the issue. Do not pretend an
   omission is settled: a missing decision or research result that prevents
   implementation keeps the document unready.
4. Open a specification PR under `pr` and obtain independent review through
   `review-cycle`. Address findings and keep the PR current. Independent agent
   review is not product approval. Ask for explicit operator approval of the
   specification, and separately for approval of any proposed decomposition;
   neither approval implies the other. Record the decisions and their scope on
   the issue. Do not treat silence or a review as approval.
5. The operator merges the specification PR; the agent never merges it.
   Once approval and merge are observed, record their evidence on the issue,
   including the canonical path, exact merged commit and URL of explicit
   operator approval. A uniquely identifiable parent record may index these
   facts but is not required for execution. Complete the issue once the
   evidence and handoff are recorded. Decomposition is separately agreed,
   never implied by approval. Rejection or abandonment is not completion.

## Canonical document

Write a concise human brief describing the purpose and intended outcome. Add a
Mermaid diagram when it clarifies nontrivial structure. Textual requirements
are authoritative; summaries and diagrams explain them and never replace or
override them. When explaining the document contract, state that distinction.
State settled behavior, architecture, interfaces, constraints, edge cases,
acceptance criteria and product non-goals. Make requirements unambiguous and
independently verifiable.
Assign stable, meaningful IDs and anchors to requirements and acceptance
criteria so later work can cite an exact requirement at an immutable commit.
Preserve IDs across editorial changes; do not reuse an ID for different behavior.

The document is authoritative for intended behavior and acceptance. It must
not contain issue status, assignments, waves, progress checklists, unresolved
alternatives, TBDs, research requests or operator questions. Implementation
status and ordering stay outside it. Keep unresolved questions on the issue or
in research issues, not hidden in explanatory diagrams or deferred requirements.

### Provisional format

Use this starting format for all specifications. **The layout and ID
convention are provisional.** Adapt or replace them as the operator and
authors learn what works. They are not approval criteria. Keep existing
IDs and anchors when revising a document; a new convention is not a reason
to renumber it.

1. Open with the human brief. Put a concrete scenario under `## Example`,
   with the scenario name as a subheading. Use an overview diagram or a
   short vocabulary table where it helps readers understand the system.
2. Start `## Requirements and acceptance criteria` with a **Format key**.
   Explain the notation in a compact table like the one below, using a real
   pair from the document. Link each example ID to its anchor. For a long
   specification, follow the key with a linked guide organized by reader
   question.
3. Group requirements by subject. Give each a descriptive heading with its
   visible ID. Follow the requirement text with an **Acceptance criteria**
   subheading that includes the matching ID. List the observable checks
   beneath it. Reserve blockquotes for quoted material. Give both IDs
   explicit anchors independent of the heading text.

| Document element | ID pattern | Meaning | Example |
| --- | --- | --- | --- |
| Requirement heading | `<spec>-REQ-<topic>` | What the implementation must do | `RMB-REQ-CONTROL` |
| Acceptance subheading | `<spec>-CRIT-<topic>` | How to verify it | `RMB-CRIT-CONTROL` |

Choose a short uppercase prefix that distinguishes the specification in
its project (`RMB` for Remembrancer). Use the same meaningful topic for
both IDs in a pair and a different topic for each pair. The IDs let tasks
and reviews cite a specific rule and its checks within a document revision.

## Amendments

Classify an amendment before applying it. An editorial correction clarifies
wording without changing agreed behavior, scope or acceptance and needs no
renewed scope agreement. A substantive amendment changes any of those and
requires renewed operator scope agreement; do not infer it from prior approval.
Use the same reviewed PR and operator approval and merge boundaries for the
changed canonical document. Record the decision and new approval and merged
revision evidence on the issue. An optional new parent index must not
overwrite a record referenced by existing tasks. When the document governs
an epic, `epic` identifies and pauses only affected implementation; unrelated
work continues under its existing binding. After approval and merge, hand the
evidence to `epic` for affected allocations and authorized transitions.
Active tasks retain their original binding until an authorized transition.
An implementation PR must not silently amend its governing specification.
