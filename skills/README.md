# Skills

Daily Driver's skills give coding agents instructions for recurring engineering
tasks. Ask for the work in plain language or name the skill you want. For example:

> Use epic to break this feature into task issues.
>
> Review this pull request and address the findings.
>
> Use deps to resolve the open Dependabot pull requests.

The links below open each skill's instructions. Where tool calls differ across
Omp, Claude Code and Codex, the skill links to its harness-specific references.
See [runtime integration and compatibility](../docs/harness-integration.md) for
limits; a shared skill does not imply identical capabilities on every harness.

## Plan and carry out work

| Skill | When to use it |
| ----- | -------------- |
| [council](council/SKILL.md) | Compare options, risks, open questions, and disagreement for an explicitly requested planning question; stop before execution. |
| [specification](specification/SKILL.md) | Collaborate on a canonical specification and publish it through an operator-approved, reviewed PR. |
| [epic](epic/SKILL.md) | Coordinate discovery and specification-backed promotion, or break settled work into issues with dependencies and completion criteria. |
| [rectify-names](rectify-names/SKILL.md) | Examine naming within a scope, then take a bounded internal correction through its ordinary issue-backed PR or keep durable candidates and coordinated compatibility review for a broad, public or stateful audit. |
| [undertake](undertake/SKILL.md) | Complete assigned issues; also read its execution policy before delegation or unfinished stops without starting an issue. |
| [task-worktree](task-worktree/SKILL.md) | Establish an isolated feature branch and worktree before repository-changing work. |
| [embark](embark/SKILL.md) | Dispatch discovery research or eligible epic children in parallel and monitor the work. |
| [stand-down](stand-down/SKILL.md) | Stop an embarked epic, preserve work in progress, and record a handoff. |

## Create and organize issues

| Skill | When to use it |
| ----- | -------------- |
| [issue](issue/SKILL.md) | Open or update GitHub issues; pause before third-party creation without a named, approved destination. |
| [dignify](dignify/SKILL.md) | Use `/dignify 1273` to prepare a bug report or proposal for handoff or a decision, or name a bug batch to prepare distinct reports in parallel and group ready tasks under an epic. |
| [proletarianize](proletarianize/SKILL.md) | Use `/proletarianize 1363` to prepare one GitHub task for a routine-class agent without starting implementation. It clarifies what to change and how to verify it, proposes smaller tasks for your approval, or explains why the issue stays unchanged. |
| [issue-body](issue-body/SKILL.md) | Write an issue body with the scope, evidence and completion conditions required by its kind. |
| [issue-labels](issue-labels/SKILL.md) | Classify issues and determine which kinds are eligible for agent work. |
| [issue-deps](issue-deps/SKILL.md) | Record or inspect blocked-by, parent/sub-issue and PR-closes relationships. |

## Prepare and review changes

| Skill | When to use it |
| ----- | -------------- |
| [pr](pr/SKILL.md) | Open or update a PR; read its policy for PR operations and CI-enforcement changes, not before each local check. |
| [pr-title](pr-title/SKILL.md) | Write or revise a Conventional Commits PR title. |
| [conventional-commits-type](conventional-commits-type/SKILL.md) | Choose the change type from its effect, including the resulting release significance. |
| [pr-body](pr-body/SKILL.md) | Write a PR description with linked issues, a summary and relevant detail. |
| [review-cycle](review-cycle/SKILL.md) | Review a PR, address findings, verify corrections and resolve review threads. |
| [deps](deps/SKILL.md) | Upgrade dependencies in bulk or resolve open Dependabot pull requests. |

## Write and communicate

| Skill | When to use it |
| ----- | -------------- |
| [readme](readme/SKILL.md) | Explain what a project or directory provides and how to use it. |
| [judgement-call](judgement-call/SKILL.md) | Distinguish engineering choices the agent should settle from tradeoffs that need the user's decision. |
| [provenance](provenance/SKILL.md) | Attribute GitHub contributions and commits; coding and commit discipline live in the constitution. |
| [session-title](session-title/SKILL.md) | Give the current session a short, recognizable title. |

The [constitution](../rules/constitution.md) keeps universal safety, authority,
isolation, evidence, and execution rules always available. The skills above
own workflow details. Retrieve them before their action, including plain-language
requests, task transitions, resumed sessions, and delegated work. Reuse
instructions still in context; retrieve them again if compaction removed them.
Return to the [project README](../README.md) for installation and a task-to-PR
example.
