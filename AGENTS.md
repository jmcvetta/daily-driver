# Repository instructions

## Adding a skill

When adding a skill under `skills/`, add it to `skills/README.md` in the
matching task-based group, in workflow order; do not alphabetize the lists.
That catalog is the authoritative index of every published skill, with its
purpose and a link to its `SKILL.md`.

The root `README.md` is an entry point, not a second catalog. Do not recreate
a per-skill table there. Update it only when the new skill changes a
representative entry workflow the root README names.

## Breaking-change classification

These rules apply only when contributing to Daily Driver. They override the
published classification skill for this repository, not for its consumers.

Do not mark ordinary skill, rule, agent-decision, or internal-workflow changes
with `!` or a `BREAKING CHANGE:` footer. Changing agent instructions is this
product's purpose, not by itself a compatibility break. Keep the normal `fix`
or `feat` type for changes to shipped behavior; do not call them `docs`.

Use a breaking marker only for concrete user-facing disruption, such as
removing a user-invoked command or requiring configuration migration. Name the
previously supported use that fails and the action the user must take.
Without that evidence, omit both markers.

A wholesale revert uses `revert`. Reverting released instructions does not
automatically make it `revert!`; apply the same user-disruption test.

## Repository-specific workflow rules

These rules apply to work in this repository. They are not part of the
published skills.

### OpenTofu stack changes

A pull request that changes a `.tf` file under `infra/` changes the GitHub
OpenTofu stack. Only a person can apply it. While the apply and the updated
state commit are outstanding, the PR body carries this `Blockers` bullet and
the PR carries the `human` label:

```
- **Waits on a human apply.** This pull request changes the Tofu stack. The
  changes must be applied and the updated state committed before it merges.
```

Remove both when the apply and the updated state commit are present. A diff
that touches only `.terraform.lock.hcl` changes no stack resource and needs
neither. A plan is not a human action by itself; run it when the session has
the access. `infra/github/README.md` covers the stack, including the labels it
manages and the imports a first apply needs.

### Commit types for local-only directories

- A pull request confined to `omp_configs/` is `chore`. Those overlays are
  personal configuration, not part of the versioned product.
- A pull request confined to `evals/` and its tooling is `test`, never `feat`
  or `fix`, however new the eval capability is. A mixed pull request takes its
  type from the shipped effect.

### Evaluations

Before running an evaluation, choose its judge and execution session with
the [evaluation runbook](evals/README.md#choose-the-execution-session-first).
Its Omp restriction applies to evaluation controllers on the judge route, not
to ordinary issue implementation. An authorized run still needs its execution
session; a missing session is not a missing spending approval. Do not restart
an unsupported evaluation controller or infer the route from a local CLI probe;
continue independent eligible work and report only what actually ran.

### Resume-branch push authorization

The user's standing decision in
[#719](https://github.com/jmcvetta/daily-driver/issues/719), reconfirmed in
[#817](https://github.com/jmcvetta/daily-driver/issues/817), authorizes
`undertake` in this repository to push a resume branch named in an issue's
record and to open or update its pull request. Invoking `undertake` on that
issue supplies the consent.
