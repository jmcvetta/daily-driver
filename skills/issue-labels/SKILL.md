---
name: issue-labels
description: >-
  Use for `/issue-labels` when a GitHub issue is labelled, or a label is read
  as a statement about the work: which of the eight kinds it is, its agent
  eligibility, or the story marker. The kind decides eligibility; body
  readiness is `issue-body`'s. Not for pull request labels or graph writes
  (`issue-deps`).
---

# Issue labels

A label is read by a person scanning a list and by an agent deciding what kind
of work the issue describes. The eight issue-kind labels answer:

> **What kind of issue is this, and is work by an agent eligible by kind?**

Kind eligibility does not prove the issue body is sufficient. `issue-body`
separately applies the selected kind's readiness test; task, bug, and research
work may be eligible but still underspecified.

Every issue carries **exactly one** of them. A second answer to one question is
a disagreement, and nothing resolves it.

`story` is a supplemental marker. It makes a confirmed direct child of an epic
or discovery visible in a list. It is not an issue kind or readiness proof.

**The routes are per harness, and they live beside this file.** Reading a
label and writing one are named in words here and resolved to a route there:
[`references/claude.md`](references/claude.md) for Claude Code,
[`references/omp.md`](references/omp.md) for Oh My Pi,
[`references/antigravity.md`](references/antigravity.md) for Antigravity CLI,
[`references/codex.md`](references/codex.md) for Codex. Read the one for the
harness in use before writing a label.

<!-- issue-kind-labels-table -->

| Label | Description | Agent work eligible by kind |
| ----- | ----------- | --------------------------- |
| `epic` | Coordinates a sequence of other issues | Only through `embark` |
| `discovery` | Coordinates research and specification before implementation | Research through `embark`; specification interactively |
| `task` | Discrete work, specified and ready for an agent | Yes; body must pass task readiness |
| `bug` | Bug report | Yes; body must pass bug diagnosis readiness |
| `proposal` | Proposed feature | No — discussion, not implementation |
| `specification` | Interactive drafting of a canonical specification | Yes, interactively through `specification`; never unattended |
| `research` | A question to settle | Yes; body must pass research readiness |
| `human` | Work only a person can do | No — the action belongs to a person |

<!-- supplemental-labels-table -->

| Label | Description | Meaning |
| ----- | ----------- | ------- |
| `story` | A focused piece of work within an epic or discovery | Visual marker only; no readiness effect |

The descriptions are the ones GitHub shows, verbatim. They live twice — here
and in `infra/github/labels.tf` — and `scripts/check-labels.py` fails
`make check` when either table disagrees.


Picking one
===========

Classify an unspecified issue request by its purpose, not by the act of filing it.
A request to report observed broken behavior, with no correction supplied or
requested, selects `bug`, even when the report does not specify a cause or fix.
A request to implement a settled outcome selects `task`; an evidence-seeking
question selects `research`; an open capability selects `proposal`. A request
that states the change to make — "skip unchanged artifacts" — is an
implementation request even when it also describes the fault; the fault does
not turn it into a bug report. Use the existing ordered questions below to
distinguish these purposes. Do not ask which kind the user wants when the
supplied purpose answers it, and do not infer implementation authorization
from filing a report.

An explicitly requested kind takes precedence. Automatic Daily Driver bug
reports retain `issue`'s separate bug-report route. This purpose-based
classification does not change existing issues or explicit epic workflows.

Ask the question in this order. The first answer that holds is the label.

1. **Does the issue describe work, or coordinate it?** A parent coordinating
   research and interactive specification before implementation is `discovery`.
   A parent coordinating implementation-ready children is `epic`. `epic` owns
   both parent contracts and their promotion and demotion; the parent identity
   and graph remain intact.
2. **Can an agent do the work at all?** Where the work itself is only a
   person's action — credentials no agent holds, a decision reserved to the
   user, or an action outside the repository — it is `human`. An interactive
   `specification` is not human-only merely because the operator decides
   product questions and merges: the agent can investigate and draft it.
   A `proposal` is also discussion rather than a reserved person-only action.
   This question precedes `bug`, `research` and `task`, which promise an agent
   may start the work.
3. **Is the request to report broken behavior, with no correction supplied or
   requested?** Then `bug`. Where the request also tells the agent what change
   to make, its purpose is implementation and this question does not hold.
4. **Does it close on an answer rather than on a change?** A question to
   settle, an option to compare, a spike to run — `research`. What the answer
   produces is not fixed: a note under `docs/`, a set of task issues and an
   epic over them, or a decision not to do the thing at all. **A no is a
   finished `research` issue, not an abandoned one** — the question was
   settled, which is what the label promised.

   Where the answer is issues, writing them is `epic`'s, and they are the
   deliverable rather than a separate follow-up. Where it is code, that is a
   separate issue: the research closes, and a `task` opens.
5. **Is the deliverable a collaboratively settled canonical specification?**
   Use `specification` for interactive drafting through an approved, merged
   document. It is not `human`: agents investigate and draft alongside the
   operator. A `proposal` instead closes on a decision or handoff.
6. **Is the intent settled?** Where what "done" means is written down and
   needs no further decision, it is a `task`. Where it is not — a capability
   somebody wants, with the shape of it still open — it is a `proposal`.

`proposal` and `task` are the same wish at two stages, and the line between
them is the constitution's rule against guessing at intent. A `proposal`
becomes one or more `task` issues when somebody decides what the work is; it
is not relabelled in place unless the whole of it fits one task.


What the label decides
======================

**Eligibility by kind, and nothing else.** `undertake` reads it at `Read the
issue and its edges`; `issue-body` separately checks whether the body is
sufficient for unattended work. The following kinds stop unattended execution:

- An `epic` is a stop **for `undertake`**, which needs an individual work item
  and an epic coordinates children. It is not a stop for every reader of the
  label: `embark` takes an epic directly and dispatches eligible child issues.
  So the answer is `embark`, or the name of the child to work instead — not a
  refusal.
- A `discovery` also stops ordinary `undertake`. `embark` dispatches only its
  eligible research children; interactive specification work goes to
  `specification`, and staged implementation tasks are never dispatched.
- A `proposal` is a stop for implementation. Its body can be ready for
  discussion, but its shape is still open; deciding it is the user's and
  decomposing accepted work is `epic`'s.
- A `specification` is interactive work, not an unattended assignment.
  `undertake` routes it to `specification` and `embark` does not dispatch it.
  The agent can research and draft; the operator settles product decisions.
- A `human` is a stop, and the only one that is a stop for every reader of
  the label rather than for one skill. There is no agent route to the reserved
  action, so `undertake` does not cut a branch and `embark` does not dispatch
  an agent for it: it waits for the person.

Two kind labels are also a stop, with the remedy below.
`task` and a corrected `bug` can produce pull requests when a verified change
is the deliverable. **`research` runs through and need not**: an answer may be
follow-on issues, or a supported no, with no code to put on a branch. The issue
closes on the agreed answer; it does not require an empty pull request.

The invariant at the top of this file breaks two ways, and they are answered
differently.

**No label at all is not a stop.** The issue is unlabelled rather than
blocked, and the answer is to label it: `Picking one` returns the label and
the issue client applies it, in passing, before the work goes on. `undertake`
labels every issue it opens and so does `epic`, so an unlabelled issue is one
a person opened. Naming the label without writing it leaves the next session to name
it again.

**Two of the eight on one issue is a stop.** They are two answers to a single
question, and nothing here ranks them — a `proposal` that is also a `task`
says the shape is both open and settled, and picking either reading is
guessing at intent. Say which two are on it, say which one `Picking one`
returns, and wait. Adding rather than replacing is how it happens by
accident, so the reference file for a harness whose label write *adds* says
that a swap is one call carrying both the add and the remove. On a harness
whose write *replaces*, the swap is free and the read-first rule is what
bites instead: see `Where the standard is declared`.

Maintaining the story marker
============================

`issue-deps` owns parent edges. A parent-relationship read never invokes this
policy and never writes a label. After a confirmed membership change, read the
child's direct parent and that parent's labels, then reconcile: add `story`
only when the confirmed parent carries `epic` or `discovery`; remove it when
the parent is absent or neither kind. Closing a child does not change its
qualifying edge.

Check implementation candidates at dispatch, not when maintaining the marker.
Unready children and closed specification or research lineage remain visible.
A discovery may contain its one active interactive `specification` child and,
after specification merge, staged implementation tasks; neither is
dispatchable research. Preserve markers on all confirmed children and report
readiness defects without hiding edges or changing the child's kind.

A confirmed change to a parent's kind requires reading its direct children and
reconciling their markers. A swap between `epic` and `discovery` preserves the
marker because both qualify. A failed child read preserves labels and is
reported.

A failed or unavailable graph read is not evidence that a parent is absent.
Preserve the marker and report the limitation. Never create, change, or remove
an edge to justify a marker. Preserve the issue kind, stock labels, bot labels,
and unrelated labels on every marker write.


What a label is not
===================

- **Not a priority.** Nothing here reads one, and a priority nobody reads
  rots into a claim about what mattered last quarter.
- **Not a status.** An issue is open or closed, and what is happening to it
  in between is on the issue: `undertake` comments its claim at `Claim the
  issue`, and the pull request references it. A `in progress` label is a
  third copy of that, updated by hand, wrong first. **`human` is not the
  exception.** It says what the work is, so an issue does not become `human`
  because an agent got stuck on it this afternoon; that belongs in a comment,
  and the issue keeps the label its work earns.
- **Not a size.** An estimate is not a kind, and it does not change whether
  an agent may start.
- **Not a relationship authority.** Blocked-by, parent and sub-issue are edges
  in a graph GitHub keeps, and `issue-deps` owns reading and writing them.
  `story` is the sole derived visual cue: it repeats a confirmed direct parent
  edge for lists, never replaces it, and cannot prove a relationship.

A repository wanting another relationship view wants a field or project board,
not another issue kind.


Labels outside the standard
===========================

A repository carries labels this standard does not define, and they are left
alone:

- **GitHub's stock set** — `enhancement`, `documentation`, `question`,
  `good first issue`, `help wanted`, `duplicate`, `invalid`, `wontfix`.
  Created with every repository, and none of them is read here. An issue
  carrying one still needs a label from the table above.
- **Labels a bot owns.** Dependabot applies `dependencies` and
  `github_actions`; release-please applies `autorelease: pending` and
  `autorelease: tagged`. These are machine state, they arrive on pull
  requests, and editing them breaks the tool that wrote them.

The standard governs what is *applied to an issue by a skill in this plugin*.
It does not claim the namespace, and it deletes nothing.

What the body carries
=====================

`issue-body` defines the task handoff and fixed format, plus distinct
information, readiness, and completion contracts for all eight managed kinds.
It does not change the taxonomy or make kind eligibility a substitute for
checking the body. Read it whenever an issue body is written or revised,
alongside the kind picked here.


Where the standard is declared
==============================

`infra/github/labels.tf` declares eight issue kinds and the supplemental `story`
`github_issue_label` resource. The names, colours and descriptions
come from a file under review rather than from whoever clicked last. OpenTofu
owns only what it declares, so stock labels survive an apply untouched.

Three consequences worth knowing:

- **A label that already exists must be imported before the first apply.**
  Creating one GitHub already has fails the apply rather than adopting it.
  `infra/github/import.sh` carries the import for `bug`, which every
  repository ships with. If somebody created `story` before the managed apply,
  import it too.
- **Applying is a person's job.** `make check-infra` validates the stack
  without credentials, and CI runs it; the apply needs a token with admin
  rights and is not something a session does on its own.
- **A label applied to an issue before that apply creates itself.** GitHub
  makes a missing label the moment one is set on an issue, with a colour
  nobody chose — and the label then exists, so the first apply fails on it
  exactly as it would on `bug`. Import it rather than reading the failure as a
  broken stack.

Applying the standard to a repository that does not run this Tofu stack means
copying `labels.tf`, or creating the eight kinds and `story` by hand with the
descriptions in the tables above. The descriptions are what a person hovering
a label reads.
