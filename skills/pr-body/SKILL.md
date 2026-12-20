---
name: pr-body
description: >-
  Use whenever a GitHub pull request body is written or revised, including on
  the agent's own initiative while opening or updating one. Supplies the
  required structure: summary, salutation in verse, optional blockers and
  issue-reference sections, executive summary, and reviewer-relevant detail,
  including the human-action blocker and PR `human` label while a person's
  action is owed. Not for the title (`pr-title`).
---

# PR Body

The body of a pull request, whether it is being opened or rewritten. In order:

- **One-Line Summary**: PR should begin with a very concise, single line summary of
  the PR. This summary will be visible in certain Github web UI components;
  there is a strict 85 character limit.
- **Salutation**: A poetic summary. Immediately after the one-line summary,
  separated by a blank line. A brief poem, in classical style, conveying the
  gist of the PR. Formatted in italics.
- **Blockers**: Include only merge prerequisites that belong in durable
  human-facing metadata: human actions, linked issue dependencies, and
  non-obvious external prerequisites. Do not mirror
  live CI/check or review state in the body; GitHub owns that state. Read it
  from GitHub when assessing readiness. Omit the section when there are no
  durable blockers.
- **Issues**: If this pull request closes a Github Issue, the reference to it,
  under heading "Issues". Immediately after "Blockers" when that section
  appears, otherwise immediately after the salutation, and above the prose.
  The section below has the format and the rule that decides whether it appears
  at all.
- **Human-Action Blocker**: A pull request that waits on a person's action
  carries it as a `Blockers` bullet and the PR `human` label while the action
  is owed. The section below has the rule.
- **Executive Summary**: Next, under heading "Summary", give a
  concise high level executive summary of the PR.  If you understand the
  importance of the PR for the larger software development or business
  perspectives, include that positioning.
- **Details**: After the summaries, the engineering detail a reviewer needs —
  how the change was made, how it was verified, and the material risk or
  uncertainty — said once. What the opening line and `Summary` already say is
  not repeated here. When a change diagram applies, place it first in reviewer
  detail, immediately after `Summary`, according to **Change diagrams** below.
  Keep the change, its verification evidence, material risk or uncertainty, and
  outstanding human approvals visible. Do not duplicate live check or review
  state; read it from GitHub instead. Do not publish private source quotes or
  sensitive local details.
  For a specification-backed task, identify the document path, exact delivered
  specification commit and requirement IDs, and distinguish evidence of
  delivery from unverified allocation.
- **Unopinionated**: This is a short description of the branch, NOT a code
  review. Do NOT do opine on code quality or security.
- **Provenance**: The active harness route attaches `provenance`'s block. For
  Omp GitHub writes, the wrapper appends it; keep the authored body free of a
  new block. Other routes place and retain it as `provenance` defines.

**The body is human-facing, and the constitution's audience rule governs
it.** Keep every essential fact — the change, the reason, the verification
evidence, the material risk — and say each one once. Length is not detail.

**The call that sets the body is per harness, and it lives beside this
file.** [`references/claude.md`](references/claude.md) is the route for
Claude Code, [`references/omp.md`](references/omp.md) for Oh My Pi,
[`references/antigravity.md`](references/antigravity.md) for Antigravity CLI,
and [`references/codex.md`](references/codex.md) for Codex. Read the one for
the harness in use before the first call.

Opening a pull request is the `pr` skill's job. When the body is being written
as part of opening one, follow `pr` as well, for the branch guard, the
existing-PR check and draft state.


Change diagrams
---------------

During drafting, inspect the base and head evidence. For a material structural,
interaction, ordering, or decision-flow change, attempt one focused
GitHub-rendered Mermaid diagram; use it when it explains the change better than
prose alone. This is a body-drafting action, not a readiness gate. Put the
diagram in reviewer detail after `Summary`,
showing only enough unchanged context to orient the reviewer. Let the diagram
replace prose that would repeat the same explanation, without removing
evidence, risks, blockers, issue references or attribution. Refresh a stale
diagram when revising the body. Omit a diagram without comment for trivial or
nonvisual changes; do not add a justification section.

Use only facts supported by the base and head evidence. Do not invent an
unknown baseline or expose credentials, private URLs, customer data or other
sensitive details.

Choose the smallest useful [C4 view](https://c4model.com/diagrams):

- For structural changes, choose a context, container or component view and
  prefer one focused overlay. Explain `+` added, `−` removed and `~` modified
  when they appear.
- For interactions, ordering and decisions, use a dynamic sequence view. A
  sequence view is not an overlay: the generator selects the result revision
  when it has the view, otherwise the baseline. Identify which revision the
  diagram shows, and state the change in prose when the sequence alone does
  not show it. Never present a baseline-only sequence as new behavior.

Model another change only when a supported view conveys it faithfully. Reuse
relevant existing model facts when available; otherwise prepare a temporary,
self-contained declarative LikeC4 model from the base and head evidence. Do
not require a permanent model or install dependencies in the consumer
repository.

Resolve the installed Daily Driver plugin root, never the generator script
from the pull request checkout. From that root, install missing generator
dependencies with `npm ci --prefix scripts/likec4-mermaid`, then run:

```sh
node scripts/likec4-mermaid.mts --model FILE.c4 --diff NAME --view ID
```

`node scripts/likec4-mermaid.mts --help` documents setup and supported views.
The agent chooses the scope and models the facts; the generator owns
translation, ordering and styling. Wrap successful stdout verbatim in a
`mermaid` fence. Do not manually edit generated source, write an ad hoc
converter or substitute a handwritten diagram. Keep the working model
available for regeneration during revisions, and do not commit it to the
consumer repository.

Give views meaningful titles and relationships meaningful labels. Add only
distinct additional views that clarify separate reviewer questions. Check the
diagram against the diff, and if it misstates the change, correct the model or
select a clearer view and regenerate.

If the generator is unavailable or cannot faithfully represent a material
case, retain accurate prose with no partial or misleading diagram and report
the specific observed limitation to the operator once. Continue the workflow
without treating it as a blocker or readiness predicate. A failed run emits no
stdout; treat it as a limitation rather than falling back silently.


Issues
------

If the pull request fixes or implements a Github Issue, the body carries an
`Issues` section, immediately after `Blockers` when that section appears,
otherwise immediately after the salutation, and above the `Summary`. It leads
because it is the one thing a reader may need before reading the prose: which
issue this closes, answered without scrolling. Use the format shown below:

```
Issues
------

- Closes #123

```

When revising a body that already carries such a section, carry it across. A
rewrite that drops a `Closes #123` silently stops the merge from closing the
issue. A blocking issue listed in `Blockers` is not a closing reference unless
it is also listed here.


Blockers
--------

When the pull request has durable merge prerequisites that belong in its body,
add a `Blockers` section directly below the salutation and above `Issues` or
`Summary`. Use an unordered bullet list, one item per prerequisite:

- Link an issue that blocks the pull request, without making it a closing
  reference unless it belongs in `Issues`.
- Name the concrete human action or non-obvious external prerequisite.

CI/check results and review status are live GitHub state, not body blockers.
They can still prevent readiness, but the body must not echo routine failed
checks or unresolved review requirements.
Preserve valid blockers and closing references when revising a body. Update
the section only when a durable prerequisite changes. `undertake` owns
investigation, operational escalation and revalidation on resume; use current
evidence rather than an old body, label or missing tool to decide whether a
human contribution is still owed.

A current agent's missing credential, network route, tool or permission is not
by itself evidence that the work is human-only. Where verification remains
blocked by this session's capabilities, state the concrete prerequisite and
the authorized handoff or resumption path without describing a device class as
the requirement. `undertake` decides whether a human contribution is actually
needed and whether the PR is ready; only an outstanding human action earns a
human-action blocker or the PR `human` label.

When current evidence says an existing PR `human` label is no longer
warranted, remove it through the selected harness route. Apply and verify this
label change separately from the body edit; preserve unrelated labels. The
body write does not change labels, so never report a label change from the
body update alone.


The human-action blocker
------------------------

When a person must act before the pull request merges, such as an apply only
they can run, the `Blockers` section names that action and the pull request
carries the `human` label. Add both together while the action is owed. When
current evidence shows the action is done, remove both and keep any other
valid blocker and unrelated label. The PR label is a temporary state, not the
issue `human` kind from `issue-labels`.

A repository's own instructions may name the changes that always need such an
action and the exact blocker wording. Follow them.
