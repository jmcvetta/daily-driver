# daily-driver

Daily Driver gives coding agents a shared engineering constitution, task-specific
skills, and runtime integrations for Omp, Claude Code, Codex and Antigravity CLI. You direct the
task; the agent uses the workflow to plan, implement, verify, and prepare its
change for review. Harness support levels and their limits are in
[Runtime integration and compatibility](docs/harness-integration.md#support-levels).

This is the author's personal toolkit, published without a license. See
[License](#license) and [ANTI-LICENSE.md](ANTI-LICENSE.md); installation does
not grant reuse rights.

## Installation

Install the plugin in the environment where you use it. Detailed setup,
migration, cloud configuration and compatibility limits are in
[Repository setup](docs/bootstrapping-a-repository.md).

### Omp

Supported and tested: the required eval arms and live runtime checks run here.

```sh
curl -fsSL https://raw.githubusercontent.com/jmcvetta/daily-driver/master/scripts/setup-omp-daily-driver.py \
  | python3 - install
```

This installs the plugin and builds its matching `rmb` executable at
`~/.cargo/bin/rmb`. Rerun the same command with `upgrade` to refresh the
plugin and executable. See [Repository setup](docs/bootstrapping-a-repository.md#omp)
for prerequisites, override behavior and recovery.

### Claude Code

Best effort: the plugin, hooks and per-skill reference routes are maintained,
with no required eval arm or live runtime check.

```sh
claude plugin marketplace add jmcvetta/daily-driver
claude plugin install daily-driver@daily-driver
```

### Codex

Best effort on the same terms. Codex uses `plugin add`:

```sh
codex plugin marketplace add jmcvetta/daily-driver
codex plugin add daily-driver@daily-driver
```

Codex stores plugin registration in `$CODEX_HOME/config.toml`; preserve its
plugin tables when editing that file. See [Codex setup and
limitations](docs/bootstrapping-a-repository.md#codex-has-no-stanza-at-all).

### Antigravity CLI

Best effort: install by converting the existing Claude Code plugin:

```sh
agy plugin install https://github.com/jmcvetta/daily-driver
```

See [Antigravity setup and limitations](docs/bootstrapping-a-repository.md#antigravity-cli)
and the [runtime smoke procedure](docs/harness-integration.md#antigravity-runtime-smoke).

## Usage

In a repository with a task issue, ask:

> Undertake issue #123 in this repository.

The workflow is designed to create an isolated task branch and worktree,
implement the issue, gather verification evidence, and open a pull request for
review. Results depend on the task and the active harness; a request does not
guarantee success or a merge.

Use `undertake merge 123` to merge after all review and landing gates pass,
`undertake retain 123` to keep the invoking model and effort, or
`undertake retain merge 123` for both. Plain `undertake 123` stops at ready
for review. Answer-only research does not create a pull request.

For work that needs research before implementation, use `epic` to coordinate
discovery. Use `embark` to run eligible research, then work through the
specification interactively. After the specification is approved and merged
and the discovery is promoted to an epic, use `embark` to dispatch implementation.

## Local maintenance

In this repository, ask Omp to `fix-daily-driver-bugs` to triage open bug
reports regardless of filing source and dispatch eligible fixes. It also
picks up qualifying open tasks converted from bug reports. Include issue
numbers to limit triage. While coordinating, the session title is
`🐛 Daily Driver bug fixes`; issue implementors keep their issue-based titles.
This repository-local skill is not part of the published plugin.

## Skills

Skills are instructions for recurring engineering tasks. Ask in plain language
or name a skill. The [skill catalog](skills/README.md) is the authoritative
index: it lists every skill in workflow order and explains when to use each.

- **Plan and carry out work** — [council](skills/council/SKILL.md) explores open planning questions; `undertake` completes assigned issues; `specification` and `epic` settle larger work before implementation; `embark` and `stand-down` coordinate parallel sessions.
- **Create and organize issues** — `issue`, `issue-body`, `issue-labels` and `issue-deps` write issues and connect their relationships.
- **Prepare and review changes** — `pr`, `pr-title`, `pr-body` and `review-cycle` open, validate and review pull requests; `deps` resolves dependency upgrades.

## Constitution

The [constitution](rules/constitution.md) keeps universal safety, authority,
task isolation, evidence, and execution rules always available. Workflow
details stay in their owning skills. The
[skill catalog](skills/README.md) supplies the
workflow map. [Runtime integration](docs/harness-integration.md) describes
delivery, with its dated measurements in
[runtime-integration-measurements](docs/runtime-integration-measurements.md).

The constitution consumes context in every session and delivered subagent, so
keep this document focused: include rules that change behavior in most
sessions, address a nameable moment, and add something the harness does not
already supply. Amend it through a pull request against Daily Driver.

## Links

- [Architecture](docs/architecture.md): C4 context, container and component
  diagrams, deployment, runtime sequences, state and trust boundaries.
- [Repository setup](docs/bootstrapping-a-repository.md): detailed installation,
  migration, configuration and verification.
- [Shared workflow case study](docs/shared-workflow-case-study.md): the
  completed Codex integration and the evidence limits.
- [Harness architecture](docs/notes/0011-two-harnesses-one-skill-tree.md) and
  [Codex integration](docs/notes/0016-three-harnesses-one-skill-tree.md):
  design decisions and harness behavior.
- [Runtime integration and compatibility](docs/harness-integration.md):
  hooks, the Omp extension, worktree behavior and harness limits.
- [Runtime integration measurements](docs/runtime-integration-measurements.md):
  dated delivery-measurement checkpoints and the evidence-file links.
- [Quality controls](docs/quality-controls.md): the deterministic checks every
  repository runs, by control and by language.
- [Evaluation guide](evals/README.md) and [measured results](evals/RESULTS.md):
  evaluation method and recorded runs.
- [License status](ANTI-LICENSE.md): the project's no-license notice.

## License

No license is granted. This personal toolkit is not open source. See
[ANTI-LICENSE.md](ANTI-LICENSE.md) for the full notice.
