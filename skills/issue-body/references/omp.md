# Omp routes — issue-body

`SKILL.md` names each operation in words. This file names the call, for a
session running in Oh My Pi. Claude Code's routes are in
[`claude.md`](claude.md), Codex's in [`codex.md`](codex.md).

- **Opening an issue with a body.** Settle destination under
  [`issue`'s target repository rule](../../issue/SKILL.md#the-target-repository)
  and pass it in `daily_driver_gh_write({ args: ["issue", "create", "--label", <label>, "--body-file", <path>] })`,
  adding `"--repo", "OWNER/REPO"` when the target differs from the current
  repository.
- **Replacing a body.** `daily_driver_gh_write({ args: ["issue", "edit", <number>, "--body-file", <path>] })`.

The wrapper reads the supplied body file, applies provenance, and sends a
private attributed copy to `gh`; keep the caller's file free of a new block.


The required class
==================

Task bodies, assignable epic stories of any eligible kind, and the narrow
frontier research exception use the provider-neutral `Model class` section defined in [`model-classes.md`](model-classes.md).
An Omp task issue does not carry a Claude identifier or an Omp agent/model
selector. The effective class role selects the configured model/provider and
effort as a unit. No family map or benchmark condition overrides that role.

Call `daily_driver_route_undertaking` alone before worktree or claim for one
initial attempt. Matching model and effort need no switch. Missing, cleared,
invalid or unavailable assignments and failed controls, credentials, setters or
persistence produce a brief informational result with the class, attempted
target, failure and actual route. Continue work immediately, without repair,
confirmation or replacement dispatch. Explicit abort/cancellation stays stopped.
Do not rewrite shared roles or credentials. Independently configured helpers
retain their own roles and cancellation ownership.

After initial selection, operator and agent-initiated model, provider, effort,
worker, and fallback choices are permitted and are not restricted by the
routing record.

The plugin's `frontier` role defaults to the supported
`openai-codex/gpt-6-astra:high` selector. Do not invent a Fable selector or
assume an API route. The `intermediate` role defaults to
`openai-codex/gpt-6.1-terra:medium`; `complex` defaults to
`openai-codex/gpt-6.1-sol:high`. Class labels describe capability, not a
permission check.

The plugin provides runtime defaults only for roles without an effective
assignment. A global/project setting or CLI overlay present before plugin
startup wins; explicit role assignments remain authoritative. Operators may
change a role for the next undertaking through Omp's `/model` Roles UI. A cleared
assignment remains unassigned; explain and continue without restoring a default.
A YAML or overlay edit after startup may stay shadowed until Omp restarts because
disk reload preserves runtime overrides. The plugin writes no Omp
configuration files; disabling it leaves no plugin-written assignments or
tags.

Keep the task's provider-neutral required class, the selected agent, and the
actual model reported by Omp as separate facts. Use `unreported` when Omp
provides no execution identity; never treat a selector as an observed model.
Record the observed model when it differs from the selected route.
