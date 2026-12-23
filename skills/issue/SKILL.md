---
name: issue
description: >-
  Use for `/issue` when a GitHub issue is opened or updated, or its body,
  label, or state changes. Reads existing state before any edit; body content
  is `issue-body`'s, labels `issue-labels`'s, graph edges `issue-deps`'s. Not
  for read-only discussion of an issue, a comment alone, or taking an issue to
  a pull request (`undertake`).
---

# Issue authoring
Open a GitHub issue, or change one that exists. This skill is the entry
point for every issue write a session makes directly — its own, and
`undertake`'s at `Open the issue`. `epic`'s writes at `Open the issues`
reach the same body contract through `issue-body`, not through this
sequence.

It is an orchestrator, in the same shape as `pr`: **it invokes, it does not
restate**. The body's content is `issue-body`'s, the label standard is
`issue-labels`'s, and the relationship graph is `issue-deps`'s. Where a move
below names a rule one of those owns, it names it as a pointer and cites the
owner — a rule that acquires a second home here is one whose copy goes stale.

**Writing an issue is not starting the work.** This skill opens and updates
issues and stops there. Taking an issue to a pull request is `undertake`'s,
entered deliberately, and never by this skill: an issue written
mid-implementation is a record made after the decisions it was meant to hold.

**The routes are per harness, and they live beside this file.** Every call the
moves below need is named in words here and resolved to a route there:
[`references/claude.md`](references/claude.md) for Claude Code,
[`references/omp.md`](references/omp.md) for Oh My Pi,
[`references/antigravity.md`](references/antigravity.md) for Antigravity CLI,
[`references/codex.md`](references/codex.md) for Codex. Read the one for the
harness in use before the first call.

Automatic Daily Driver bug reports
==================================

When a Daily Driver skill, script, hook, extension, or supplied
harness-specific command is confirmed defective, file a brief report in
`jmcvetta/daily-driver` without asking permission. Confirmation must distinguish
the component from invalid input, caller misuse, missing credentials, a target
repository defect, and a third-party failure. A failed command alone does not
establish ownership. Read the relevant documented behavior and available
evidence; use a safe, bounded reproduction only when needed. Do not repeat an
already-established failure or require a complete root-cause investigation.

Use the title `[auto-filed] <short defect description>` and the existing `bug`
label. When preparing an unposted draft, state `bug` as separate issue-kind
metadata; never put the label in the body. Keep the report brief, but include
the bug contract's available core information: affected component, expected and
observed behavior, minimal failure evidence, relevant version/context and
impact when known. State material unknowns rather than filling them in. Redact
secrets and private project data. The active route supplies `provenance`'s
block; on Omp, leave it out of the authored body for the wrapper to append.
This route establishes Daily Driver ownership; it does not acquire task
sections, model class metadata, a task template, a haiku, an implementation
map, an acceptance plan, or a proposed fix.

If attribution remains uncertain, investigate only as needed to resolve it;
do not file an asserted bug based on suspicion. Target-repository defects
continue through their normal fix path. After filing, report the issue link
and return to the original work where safe. Filing does not authorize a
workaround, require the same session to fix Daily Driver, or override another
safety rule. If the defect blocks the work, report that blocker. If GitHub
filing fails, report the actual failure and do not claim that an issue exists.



What fires, and what does not
=============================

Fires: an issue being opened, and an issue being updated — its body, its
label, its state — whether the user asked in words or the session reached for
its own issue client. **The session's own writes fire it too.** An agent
labelling an unlabelled issue, or rewriting a body, is an issue update like
any other, and the same read-first rule applies to it.

Does not fire: reading an issue, discussing one, answering a question from it
— read-only work is no skill's business here. **A comment alone does not fire
it either.** A claim, a report, an answer is prose on an issue, not a change
to one. Comments happen inside other sequences — `undertake`'s `Claim the
issue` among them — and not through here.

The target repository
=====================

Before creating an issue, settle and state its destination before the create
call.

- When the user's create request explicitly names the exact destination — for
  example, `OWNER/REPO` or `issue://OWNER/REPO/<number>` — use that target;
  naming it explicitly approves that create. When no other repository is
  named, the current repository is the default.
- A repository inferred from an installed dependency, package metadata, an
  upstream remote, or project context is only a possible target. It is not
  user approval. Do not silently create there or switch to it in the create
  call.
- If a create request does not name a repository and the possible target is
  not the current repository, stop before the write and ask for explicit
  approval naming its exact `OWNER/REPO`. Repository ownership or access does
  not waive this approval. Silence, a general "go ahead", or "open an issue
  for this" does not qualify. If the user declines, do not create the issue;
  report the decision and continue work that does not depend on it.
- Auto-filed Daily Driver bug reports to `jmcvetta/daily-driver` follow
  `Automatic Daily Driver bug reports` and need no additional approval.
- Updating an existing issue is not creation. A request naming both the
  repository and issue, such as `update OWNER/REPO#847`, already names the
  target for that update. This gate applies when the session would choose the
  repository for a create.
Every issue-create route in other workflows applies this gate and passes the
settled target to the call; their harness references point here without
copying the policy.



The moves
=========

In order, and each only when the change needs it. For a create, **the target
repository runs first**: settle the destination under `The target repository`
before preparing the issue body or create call.

**Read what is there.** The issue's current state — body, labels, edges —
before any edit. An update that does not start from what the issue says now is
a rewrite of something nobody read, and `issue-body`'s update rule depends on
the read. On a new issue there is nothing to read; on an existing one it is
not optional.

**The label.** `issue-labels` picks it, and repairs an issue carrying none in
passing. On a requested relabel, the **effective** label — the one the issue
carries after the change — is what the rest of the sequence works from: a
`proposal` becoming a `task` is a task body from that edit onward, not the
next time somebody remembers.

When a request asks only to report observed broken behavior, filing it does
not also authorize implementation. `issue-labels` selects the kind from the
request's purpose; this skill keeps its body contract and readiness separate.

**The body.** `issue-body` owns what a body must carry. It fires on this
skill's writes and on direct edits alike, so there is no route past it. Its
class metadata applies to every task draft, and its readiness review is part of
completing an authoring write rather than something a later readiness question
turns on: `issue-body`'s `The readiness test` owns when that pass runs, and
issue creation and body revision cannot bypass it.

**The edges.** `issue-deps` owns blocked-by, parent and sub-issue. A body
never states in prose what an edge records; that rule is `issue-deps`'s, cited
here rather than restated.

**The close, when it is not planned.** An issue closed with `state_reason:
not_planned` gets one comment with the state change: a line saying why it will
not be done and last a short elegy for it — two to four lines, each line
wrapped in single asterisks (`*line*`), one verse line per line, with no blank
lines between the verse lines and a blank line separating the verse from
surrounding prose. The reason comes first so a reader never reads past verse to
learn it. The active route supplies provenance; on Omp the wrapper appends the
block after the authored comment. A close as `completed` or
`duplicate` carries no elegy: the work was done, or lives on elsewhere.


Reporting a newly opened issue
==============================

After an issue is created, report its link and issue-kind label. For a `task`
whose body assigns a model class, report that exact class beside the label.
Use the `Model class` section in `issue-body` as the source; do not substitute
the authoring model, selected route, or provenance. For other issue kinds,
report the label without a model class. Do not infer or fabricate a class when
the task body has none.

Before reporting a newly created issue whose class is above `routine`, apply
`issue-body`'s `Reassessing after creation` check. Where the reporting rule
reports a model class, report the class actually on the issue.

For example: `Opened [#123](https://github.com/OWNER/REPO/issues/123) —
label: task; model class: routine.`

When a workflow creates several issues, report each issue with its own label
and, for each classed task, its own assigned model class.


Non-goals
=========

- **Does not implement.** Writing an issue must never start the work it
  describes. `undertake` is the route from an issue to a pull request, and
  this skill does not enter it.
- **Does not decompose.** Work too big for one issue is `epic`'s, which writes
  task bodies under `issue-body`'s contract. This skill never calls `epic`
  back: there is no recursion among `issue`, `undertake` and `epic`.
- **Does not standardise titles.** Titles stay as the request left them. No
  title skill exists, and none is implied by this one.
