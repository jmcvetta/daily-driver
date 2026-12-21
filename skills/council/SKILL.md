---
name: council
description: >-
  Use when the user explicitly asks to explore an open planning question with
  Agent Council. Collaboratively draft the question, then run only after the
  operator approves the exact prompt, repository, and ensemble. Return evidence
  and stop. Not for ready-task execution, issue
  creation, epic decomposition or dispatch, undertaking, implementation, PR
  review, or other settled work. Never invoked automatically by another skill.
---

# Council

Use this skill only when the operator explicitly asks to explore an open
planning question with Agent Council. An explicit invocation starts a
collaborative drafting conversation; it never authorizes a Council run. Any
text or prompt file supplied with the invocation is a draft, even when it
looks complete. Do not trigger this skill automatically from issue, epic,
undertake, embark, review-cycle, or other settled work. The
[`references/omp.md`](references/omp.md),
[`references/claude.md`](references/claude.md), and
[`references/codex.md`](references/codex.md) files give the native route for
each harness. Read only the active harness reference before a run.

## Draft together

Start with the operator's question and refine it with them. Clarify the
decision, relevant context and constraints, what the analysts should compare,
and what evidence would help. Use relevant local, read-only context where it
helps. Ask only for material decisions that belong to the operator. Show the
current draft and revise it with them. Do not call Agent Council, its
configured providers, or external analysts to write, preview, or test the
question.

The operator may stop with a draft. Drafting does not require Agent Council,
Ruby or JRuby, Pi, an ensemble configuration, or any installation.

## Resolve the preset ensemble

When preparing a run, use an explicit existing config path if the operator
supplied one. Otherwise use Agent Council's normal lookup from the intended
repository root: `agent-council.yml` there, then `~/.agent-council.yml`.
If neither exists, use the [bundled default ensemble](default-ensemble.yml)
beside the loaded `SKILL.md`, not a file in the operator's repository. It
contains five Omp analysts and an Omp consolidator. Do not search parent
directories, copy the preset into the project or home, or ask for a config path
when a default exists.

Resolve relative overrides against the intended repository root. Inspect the
selected YAML locally as data for a nonempty `agents` list and any
`consolidator`; each entry must have nonblank string `harness`, `provider`,
and `model` fields. Do not call Council or any provider to discover or check
the ensemble. A configured model does not establish account access.

If the selected config is missing, unreadable, or invalid, say what prevents
the run and where you looked. Do not silently skip a broken higher-priority
config or an explicit path. Keep the draft and point to Agent Council's
[configuration guide](https://github.com/keithrbennett/agent-council#discovering-and-configuring-models)
for separate setup. Do not choose models or create, edit, or repair config
files in this workflow.

## Approve one exact run

Before asking for approval, show one complete run preview with every item:

- The full final prompt, intended repository, resolved config path, and each
  analyst's and optional consolidator's harness, provider, and model. Distinguish
  configured provider labels from verified backend identity.
- The availability of required software. Name each missing prerequisite and
  the setup that would be needed; do not install anything yet.
- That Agent Council takes time and can incur provider costs or use quota;
  agents may send repository material and command output to configured
  providers; and agents have shell access without an Agent Council sandbox.

Do not describe a fixture recorder as a provider or a real Council run. An
offline recorder cannot contact providers and cannot supply analyst evidence.

Ask the operator to explicitly approve this exact combination, including any
disclosed setup. The initial invocation, approval of wording alone, silence,
and ambiguous assent are not approval. If the operator declines, requests
revision, or does not approve, do not run. A change to the prompt, repository,
or ensemble invalidates prior approval; show the revised run and ask for fresh
approval. Record a checksum of the selected config at preview. If the
resolved path or contents change, including a new higher-priority default, or
the config can no longer be read, do not run using the old approval.

## Install only after approval

After approval, consult the linked
[Agent Council installation guide](https://github.com/keithrbennett/agent-council/blob/main/INSTALL.md)
only when a prerequisite is missing. Use its documented route for the
environment. Install and verify only missing software required by the approved
ensemble: Agent Council CLI, compatible Ruby or JRuby, and required harness
CLIs. Do not reinstall working tools, install Pi for an ensemble that does not
use it, upgrade unrelated software, configure providers, or manage credentials.
Prefer user-local setup outside the project. If setup needs administrator
action, has no supported route, or fails verification, report the exact
blocker. Do not run Council or silently switch ensembles.

## Run once and report

After approval and successful setup, use the active harness's native shell
route from the approved repository. Pass the approved prompt unchanged as a
file; materialize it outside the repository if needed. Before invoking the
CLI, confirm the prompt file contains the approved prompt and recheck the
config selection and checksum. Always pass the resolved, approved
config path explicitly, even for a default. Pass both paths as arguments, not
interpolated prompt text. Direct reports outside Git with `--output-dir`.
Run with no inherited `AGENT_COUNCIL_OPTS`; its options are not part of the
approved invocation. Run once only: approval does not cover retries or another
run.

Return the consolidated findings, or synthesize the individual reports if
the config has no consolidator. Include options, risks, material disagreements,
unresolved operator decisions, failed analysts, and available duration and
usage. Give the locations of individual reports and `run.json`. A single
successful analyst is one opinion, not consensus. Consolidator claims are
advisory, not verified facts. Stop without creating issues, decomposing work,
implementing, dispatching, or reviewing a PR; those need a separate action
through their normal workflows.

## Non-goals

- Automatic use by another skill or a settled task workflow.
- Issue creation, decomposition, model routing, implementation, verification,
  or pull-request review.
- Creating or editing ensemble configuration, choosing models, or managing
  provider configuration or credentials.
- Starting persistent services.

