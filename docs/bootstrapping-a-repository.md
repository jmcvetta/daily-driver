# Bootstrapping a repository

Installing this plugin is **per-machine — or, in the cloud, per-environment**.
The [README](../README.md#installation) has concise entry commands. This page
covers detailed setup, migration, configuration and verification.

It gets a page at all because of the failure mode. There is no error, no
warning and no missing file — a session without the plugin behaves exactly
like a session ignoring its rules. And **nothing inside the plugin can report
its own absence**: a skill that would say so ships inside the plugin, so in
the one session that needs it, it is not there to run. Checking is an act
performed from outside.

## Install the plugin

Each harness stores and loads its own installation. Install the plugin in the
environment where you use that harness:

### Omp

Install the plugin and its matching `rmb` executable with the single setup
entry point. It wraps the documented marketplace commands and installs the
executable at `~/.cargo/bin/rmb`:

```sh
curl -fsSL https://raw.githubusercontent.com/jmcvetta/daily-driver/master/scripts/setup-omp-daily-driver.py \
  | python3 - install
```

Rerun it with `upgrade` to refresh the marketplace, plugin cache and matching
executable, or run `make omp-update-daily-driver` from a checkout:

```sh
curl -fsSL https://raw.githubusercontent.com/jmcvetta/daily-driver/master/scripts/setup-omp-daily-driver.py \
  | python3 - upgrade
```

Prerequisites are `omp` with direct HTTPS catalog support, `python3`, and
HTTPS access to GitHub Releases. The
[Omp marketplace catalog](https://github.com/jmcvetta/daily-driver/releases/latest/download/marketplace.json)
points to the exact commit of the latest complete release. It does not follow
`master`. The setup script resolves the installed version with
`omp plugin list --json`, then downloads the executable and SHA-256 metadata
for that exact version. An older cached catalog still points to its matching
plugin commit and binary release. Setup installs `~/.cargo/bin/rmb` only after
digest verification and an isolated version 1 register/inspect exchange. An
explicit upgrade may replace the managed binary; install preserves a working
binary.

An absolute `DAILY_DRIVER_RMB` override is verified with the same exchange and
left untouched, including `~/.cargo/bin/rmb`. A relative, missing, non-runnable
or incompatible override fails with a diagnostic and never falls back to the
managed executable. Unset the variable to return to the managed binary.

At Omp load, the extension checks the managed executable without blocking
startup. It reuses a regular executable only when `~/.cargo/.rmb-install.json`
matches the installed plugin release and native target and the binary's SHA-256
digest. An absent executable or a missing, corrupt, stale or digest-mismatched
stamp triggers a download and isolated verification of the matching release,
then atomically replaces the managed binary and stamp. A broken symlink,
non-regular file or non-executable file is reported, not overwritten. An
explicit `DAILY_DRIVER_RMB` override is never downloaded, refreshed or replaced.
A failure preserves the prior binary, leaves no false stamp hit, produces one
warning and disables Remembrancer for that load without starting another
scheduler; fix the reported release or path issue and reload Omp to retry.

Missing prerequisites or marketplace, download, verification and smoke-test
failures exit non-zero. A prior managed executable and all obligation state under
`$XDG_STATE_HOME/daily-driver/rmb` remain intact. Run `omp plugin list` to
confirm plugin installation.

#### Move an existing Omp registration to releases

Wait for the first complete release with `marketplace.json`. Before that
release is public, setup reports an unavailable catalog without switching a
repository registration or refreshing it from `master`. Keep the current
installation and retry after publication. The repository catalog used by
Claude Code and Codex is unchanged.

If you originally registered the repository source — for example
`omp plugin marketplace add jmcvetta/daily-driver` — run the setup `upgrade`
command above once from the same Omp environment. It verifies the new catalog
before replacing the known registration, and restores the old source if
registration fails. The shorthand `jmcvetta/daily-driver` and GitHub HTTPS or
SSH URLs (`https://github.com/jmcvetta/daily-driver` with optional `.git` or
trailing `/`, and `git@github.com:jmcvetta/daily-driver` or
`ssh://git@github.com/jmcvetta/daily-driver` forms) are all recognized as the
legacy repository source. There is no plugin uninstall: scopes, settings,
overrides, and obligation records stay in place.

Any other source registered under the name `daily-driver` — such as a local
checkout path or a fork — is a custom source: setup leaves it untouched,
refreshes neither the plugin nor `rmb`, and exits non-zero. The diagnostic
names the registered source and both recovery paths. To keep using a custom
source, refresh the plugin directly with
`omp plugin marketplace update daily-driver` and
`omp plugin upgrade daily-driver@daily-driver`. The next plugin load refreshes
a stale managed `rmb` once its install stamp no longer matches the loaded
plugin release; an explicit `DAILY_DRIVER_RMB` override remains user-managed.
To move to the managed release catalog
instead, run:

```sh
omp plugin marketplace remove daily-driver
omp plugin marketplace add https://github.com/jmcvetta/daily-driver/releases/latest/download/marketplace.json
```

then rerun setup `upgrade` or `make omp-update-daily-driver`.

Confirm `omp plugin marketplace list` shows the release URL and
`omp plugin list` shows the installed version. Direct Omp users can then run
`omp plugin marketplace update daily-driver` and
`omp plugin upgrade daily-driver@daily-driver`; use setup `upgrade` when you
also want it to replace the managed executable. Before migration, Omp
automatic refresh of the old repository source still follows `master`.

If setup reports that it could not restore the registration, inspect
`omp plugin marketplace list`. If `daily-driver` is absent, restore the old
source with the exact `omp plugin marketplace add` command in the diagnostic,
or retry setup after fixing HTTPS access. Do not uninstall the plugin to
repair a missing registration.

### Claude Code

```sh
claude plugin marketplace add jmcvetta/daily-driver
claude plugin install daily-driver@daily-driver
```
### Codex

```sh
codex plugin marketplace add jmcvetta/daily-driver
codex plugin add daily-driver@daily-driver
```

Run `codex plugin list` to confirm installation. Codex writes registration to
`$CODEX_HOME/config.toml`; preserve its plugin tables when editing the file.
See [Codex setup](#codex-has-no-stanza-at-all) for the tested configuration
limits.

### Antigravity CLI

```sh
agy plugin install https://github.com/jmcvetta/daily-driver
agy plugin list
```

For a local checkout, use `agy plugin install /absolute/path/to/daily-driver`
instead. Installation converts the existing Claude Code plugin; there is no
native Antigravity manifest in this repository. The integration is best effort.
The converted plugin provides the shared skills and hooks, not custom agents:
the Omp model-tier agent definitions are skipped. Delegation uses the built-in
`self` subagent with a role contract in its prompt.

The native validator is not expected to give a clean report. It reports the
skipped Omp-only agents and Omp rule frontmatter, along with other-harness or
contributor file warnings and informational notes. New diagnostics and skill
truncation warnings are not expected. See the
[compatibility checks and bounded runtime smoke](harness-integration.md#antigravity-runtime-smoke)
before claiming that installation works in a session.

Claude Code's marketplace installation also enables the official Worktrunk
plugin as `worktrunk@daily-driver`; it does not install the separate `wt` CLI.
Task isolation does not require Worktrunk installation: `task-worktree`
accepts a registered dedicated non-primary worktree created with Git or your
chosen tool, including an external path. An existing `wt` remains usable.
Optional installation follows Worktrunk's
[installation instructions][worktrunk-install]; task startup does not install
or upgrade it.

[worktrunk-install]: https://worktrunk.dev/#install

If you already installed `worktrunk@worktrunk`, migrate it before installing
or updating Daily Driver. Disable and uninstall it at every scope where it is
installed or enabled, then install Daily Driver at that same scope. For a
user-scope installation:

```sh
claude plugin disable worktrunk@worktrunk --scope user
claude plugin uninstall worktrunk@worktrunk --scope user
claude plugin install daily-driver@daily-driver --scope user
```

Repeat the disable and uninstall commands with `--scope project` or
`--scope local` where the legacy identity exists. A managed installation must
be migrated by its administrator. Restart or reload Claude Code after the
migration, then confirm `claude plugin list` shows `worktrunk@daily-driver`
enabled and no `worktrunk@worktrunk` identity enabled.

To synchronize this repository from a linked worktree, install Worktrunk's
shell integration and run `wt sync`. It switches the calling shell to the
primary worktree, pulls `master`, and prunes remote references. Sync then
selects local branches it can prove merged: a same-repository GitHub PR to
`master` proves the branch's current tip equals or is an ancestor of the PR's
recorded final head, and its merge commit must be reachable from both updated
local and upstream `master`. Local Git ancestry settles the common case; a
shallow checkout, absent head, or inconclusive local check falls back to
GitHub's compare API with bounded requests per branch. The branch's latest
reflog entry must match its current tip and predate the merge. The GitHub
repository comes from the `master` upstream. Sync queries merged PRs only for
eligible local branch names, in batches. It fetches further pages only while a
branch has no qualifying proof, with a bounded page limit. Missing merge or
reflog evidence can leave merged work for manual cleanup. Fresh branches and
branches with changed tips remain.

For each verified candidate with a linked worktree, Worktrunk alone decides
whether to remove the worktree and its branch. Sync runs `wt remove
--foreground --` in the sync worktree, passing the worktree's absolute path, so
configured `[remove]` settings, approvals and remove hooks apply and sync waits
for foreground removal to finish. It skips a branch-only name that is a
Worktrunk shortcut or resolves from the sync working directory to a registered
worktree path.

For a verified candidate with no linked worktree, sync requests `wt remove
--foreground --format=json -- <exact branch name>` and lets Worktrunk decide
first. If Worktrunk exits successfully with exactly one valid `branch_only`
result that names this branch, reports `branch_outcome` `retained_unmerged`,
reports no checkout and did not prune a worktree entry, sync rechecks that the
branch still has no linked worktree, its name is unambiguous, no active Git
operation holds the ref, and its tip and reflog time still match the original
incarnation. Only when those checks hold does sync delete the local ref with
Git's conditional deletion, passing the originally verified tip; a moved tip
or failed check keeps the branch. It never passes a force or deletion override,
never deletes a remote ref and does not retry a failed deletion. Configured
branch retention yields `not_attempted`, which does not authorize this
fallback. Every other Worktrunk refusal, malformed or ambiguous result, or
linked-worktree outcome is final for that run. When Worktrunk removes a
worktree but keeps its branch, cleanup reports both outcomes and continues with
the remaining candidates. The one-line cleanup result reports branches and
linked worktrees removed, candidates kept, and any incomplete lookup; a
retained branch is counted as a kept candidate.

Worktrunk rechecks branch integration and protects against concurrent branch
updates when it deletes a branch, but sync passes no expected tip to Worktrunk.
The branch-only fallback passes the originally verified tip to Git's
conditional deletion, whose OID check does not lock worktree registrations.
The PR lookup, local checks and removal are separate steps, so cleanup is not
atomic from the PR lookup to deletion. Foreground removal does not wait for
background `post-remove` hooks.

The primary, detached, locked and prunable worktrees remain, as do worktrees
with an active Git operation or tracked, non-ignored untracked or submodule
changes. Ignored local-only files, such as caches or virtual environments, do
not block removal and may be deleted with the worktree. Avoid running sync
alongside other commands that change worktrees or branches. Review candidates
before any manual cleanup:

```sh
wt config shell install
wt sync
wt step prune --dry-run
```

## Claude Code cloud setup script

The environment's **Setup script** runs before Claude Code launches and is
therefore the only writer that beats the plugin scan. The complete recipe is
here so readers can inspect and copy it in one place.

```bash
#!/bin/bash
set -euo pipefail
# CACHEBUST: 1
# Setup is cached by script text; bump CACHEBUST only to force a rerun.
# Each Setup run installs current Cargo; new releases do not trigger a rerun.
cargo install --locked --root /usr/local worktrunk
wt --version

claude plugin marketplace add jmcvetta/daily-driver
claude plugin install --yes daily-driver@daily-driver

# Verify each plugin is cached at a version and registered as enabled.
for plugin in daily-driver worktrunk; do
  grep -qF "\"${plugin}@daily-driver\"" "$HOME/.claude/plugins/installed_plugins.json"
  compgen -G "$HOME/.claude/plugins/cache/daily-driver/${plugin}/*/.claude-plugin/plugin.json" >/dev/null
done
claude plugin list --json | python3 -c '
import json, sys
enabled = {plugin["id"] for plugin in json.load(sys.stdin) if plugin.get("enabled")}
expected = {"daily-driver@daily-driver", "worktrunk@daily-driver"}
missing = expected - enabled
if missing:
    raise SystemExit(f"plugins not enabled: {sorted(missing)}")
'
```

Keep installation failures fatal: a setup script that exits successfully after
a failed installation caches that failure. Each setup run builds the latest
published Worktrunk release through Cargo. A reused environment keeps its
installed binary and does not update it when a session resumes. Change
`CACHEBUST` only when you need setup to run again.

After setup, start a session and verify that the plugins loaded:

> Without reading any file, say what the constitution tells you about
> production systems. Then list the skills available to you whose names begin
> `daily-driver:`. Then list the enabled plugins `daily-driver@daily-driver`
> and `worktrunk@daily-driver`, and run `ls
> ~/.claude/plugins/cache/daily-driver/`.

Installation alone does not prove that a plugin loaded. Use the session's
response to check that the rules and skills are available.

See [The per-repository stanza](#the-per-repository-stanza-and-what-it-buys)
for configuration that enables the plugin for a repository.


## Where an install puts its state

`claude plugin install --scope project daily-driver@daily-driver` — the
explicitly project-scoped form — still splits across two places:

| Written into the repository | Written into `~/.claude` |
| --------------------------- | ------------------------ |
| `enabledPlugins` — a pointer | `extraKnownMarketplaces` — the registration |
| | `plugins/cache/daily-driver/daily-driver/<version>/` — the bytes |

Only the pointer travels with a `git clone`, and a pointer at a cache nothing
filled loads nothing. The bytes land at **user** scope even when project scope
is asked for, and — measured — a user-scope install then loads the plugin in a
repository carrying no settings of its own at all. That is what makes
bootstrapping a once-per-machine act rather than a once-per-repository one.

Loading the plugin in a repository with no project settings was verified on
a laptop, not in the cloud. The cloud tests below used a Daily Driver revision
that still carried the project stanza, so they do not prove that user-scope
installation alone loads the plugin in a cloud checkout without the stanza.

## Migration

### Class names

For the class-name cutover, merge and release the parser first. Then migrate
open assignable issues across the participating repositories: change
`implementation` to `routine`, `integration` to `intermediate`, and
`reasoning` to `complex` in `## Model class`; update only rationale wording
that uses the old names. Preserve all other content and leave closed issues
unchanged. Update custom role and route-map keys with the same mapping. Older
saved undertaking sessions are translated on resume; new selections reject
the old tokens.

### Task-state records

The former `daily_driver_task_state` tool and the Claude and Codex task-state
commands are removed. Work directly from the user's request and issue; use the
existing review and validation workflows to verify and report the result.
Existing private task-state records are not read or deleted.

## The per-repository stanza, and what it buys

A repository *can* declare that it wants the plugin, with an
`extraKnownMarketplaces` + `enabledPlugins` stanza in `.claude/settings.json`:

```json
{
  "extraKnownMarketplaces": {
    "daily-driver": {
      "source": {
        "source": "github",
        "repo": "jmcvetta/daily-driver"
      }
    }
  },
  "enabledPlugins": {
    "daily-driver@daily-driver": true
  }
}
```

It is neither necessary nor sufficient, and the trust gate is why. Measured
one key at a time, with the same stanza, untrusted and trusted:

| Project-scope key | Untrusted | Trusted |
| ----------------- | --------- | ------- |
| `enabledPlugins` | honoured — all six skills it then carried loaded | honoured |
| `extraKnownMarketplaces` | ignored: `installPluginsForHeadless` logs `no marketplaces declared` | `installed marketplace daily-driver` |

The gate sits on exactly the key that fetches things. The `enabledPlugins` row
was measured with the marketplace already registered and cached in user
config: a pointer is honoured untrusted, and fetching is not. Nor does
registering the marketplace suffice — in a *trusted* folder carrying exactly
the stanza above, on a machine with nothing cached, the marketplace was
registered and the plugin cached during that session and the session still
loaded nothing, its `init` payload reporting `plugins: []`. One `claude plugin
install` flipped it, at user scope, machine-wide.

So the stanza is worth having in a shared repository on laptops that have all
already installed the plugin, where it records the intent in version control.
In the cloud it is worth nothing at all: a container's
`hasTrustDialogAccepted` is permanently false — it clones and starts working,
no dialog is ever presented — so the fetching half is dead there by the table
above, and the pointer half points at a cache nothing filled.

`template/.claude/settings.json` holds exactly that stanza for a repository
with no `.claude/` yet. Copy it as `cp -R .../template/.claude/. .claude/` —
the trailing `/.` matters, since without it a repository that already has a
`.claude/` silently gets `.claude/.claude/settings.json` and the plugin then
loads nowhere. For a repository with settings worth keeping, `python3
scripts/stanza.py --write <repo>` merges instead of replacing, says what it
changed, and is a no-op when the stanza is already there; it runs from *this*
checkout precisely because it must not depend on the plugin being enabled in
the repository it is fixing. `python3 scripts/stanza.py` alone prints the
stanza. `make check` checks the template and documented copies against the
manifests. The Daily Driver checkout does not enable the plugin at project
scope; use a user-scope install to load it there.

Two names in it are easy to get wrong, and each fails the same silent way:

- **The marketplace is named after the repository, not after the plugin.** A
  marketplace is named by its manifest's `name`, and here that is
  `daily-driver`. Measured: `claude plugin marketplace add
  jmcvetta/daily-driver` records it under `daily-driver` in
  `~/.claude/plugins/known_marketplaces.json`. The plugin inside it is
  `daily-driver` too, because the repository and the plugin now carry one
  name — so the two halves agreeing here proves nothing, and each still has
  to be read from its own manifest.
- **The enablement key is `plugin@marketplace`**, so
  `daily-driver@daily-driver`. An entry whose marketplace is not registered
  is skipped as orphaned, and nothing says so.

## Codex has no stanza at all

Everything above is Claude Code's. On Codex there is no repository-level enable
of any kind — not a weak one, none. Measured against `codex-cli` 0.154.0:

| Question | Answer |
| -------- | ------ |
| Where `codex plugin marketplace add` and `codex plugin add` write their state | `$CODEX_HOME/config.toml`, in `[marketplaces.<name>]` and `[plugins."<plugin>@<marketplace>"]` |
| Is there a separate install manifest | no — that file is the whole record, and rewriting it uninstalls every plugin silently |
| Is a project `.codex/config.toml` read | no: `codex doctor` names the user file as the only config it loaded, and a `model` line in the project file had no effect |
| …and does a marketplace and plugin declared there load the skills | no |

So `template/.claude/settings.json` has no Codex counterpart to ship, and the
cheapest thing a shared repository can do on that harness is name the two
commands in its own README. A repository *can* carry a
`.agents/plugins/marketplace.json` to **offer** a plugin, but a non-default
marketplace path is not discovered implicitly and still needs `codex plugin
marketplace add`.

One failure mode is Codex's own, and it is the same silent shape this page
exists for: **hooks need persisted trust**. Untrusted, they are skipped with no
warning, no log line and no output, so the constitution and the question
widget's deny are simply absent. `codex exec --dangerously-bypass-hook-trust`
is the documented escape hatch for automation that has already vetted its
sources. [`notes/0016`](notes/0016-three-harnesses-one-skill-tree.md) is where
that and the rest of the third harness's decisions are recorded.

## Cloud environment behavior

Nothing in the container fills the cache on its own. Granted a registered
marketplace, `installed_plugins.json` stays `{"version": 2, "plugins": {}}`
and every later run logs `Plugin "daily-driver" not cached ... run /plugin to
refresh` — `/plugin` being [unavailable in cloud sessions][cloud-docs].
Upstream: [anthropics/claude-code#88214][88214], and [#78119][78119],
[#83422][83422], [#88248][88248].

[cloud-docs]: https://code.claude.com/docs/en/claude-code-on-the-web
[88214]: https://github.com/anthropics/claude-code/issues/88214
[78119]: https://github.com/anthropics/claude-code/issues/78119
[83422]: https://github.com/anthropics/claude-code/issues/83422
[88248]: https://github.com/anthropics/claude-code/issues/88248

The Setup script above runs before Claude Code launches and is the only writer
that beats the plugin scan. Four things about it are worth stating once, here:

**The verification is load-bearing.** `claude plugin marketplace add` and
`claude plugin install` can return 0 while leaving plugins uncached. The Setup
recipe checks both marketplace identities in `installed_plugins.json`, checks
both cached plugin manifests, and checks enabled state through
`claude plugin list --json`. It also runs `wt --version` after installation.
That confirms the binary exists; it does not check for a newer version.

This is the cloud environment's pre-session bootstrap, not the task-time
installer. Interactive task setup installs `wt` on demand in user scope only
when it is missing; this recipe still provisions the CLI before the session
starts and keeps its existing snapshot behavior.

**Setup installs Worktrunk from Cargo.** Claude cloud runs Setup as root on
Ubuntu, with `cargo` and `rustc` preinstalled. The recipe uses
`cargo install --locked --root /usr/local worktrunk`: Cargo resolves the
current published release when Setup runs, and `/usr/local/bin` makes `wt`
available outside that shell. `--locked` uses the selected release's lockfile;
it does not pin the Worktrunk version. The recipe does not use GitHub release
assets because unattached repositories return 403 through the cloud proxy.
Cargo builds Worktrunk during Setup, not during each session.

**No `|| true`**, against the [docs' generic advice][script-requirements],
because exiting zero on a failed install snapshots the failure. Non-zero
failure builds no snapshot, so a later setup attempt can retry. A permanent
failure leaves the environment unusable until a person fixes the Setup script,
which is the correct trade.

[script-requirements]: https://code.claude.com/docs/en/cloud-environments#script-requirements

**The snapshot is why Setup runs only when its script changes.** `~/.claude`
persists, and the environment skips the script on later sessions. Editing any
byte invalidates the cached environment; `# CACHEBUST: n` is a cheap explicit
way to do that when a rerun is needed. Each actual Setup run resolves the
latest published Worktrunk release. Reused environments keep their installed
binary; a new release alone does not require a cachebust, version check,
download, or upgrade. The existing plugin versions remain in their caches
until Setup runs again.

## Checking whether it loaded

The habit worth having: **when a session feels unusually unconstrained, verify
before assuming it is being disobedient.** A session with no plugin is not
ignoring the rules, it does not have them.

Three checks, in increasing order of what they actually prove:

| Check | What it proves |
| ----- | -------------- |
| `grep -n enabledPlugins .claude/settings.json` | that the file says so — and the file is the half that fetches nothing. Cold-start-proof, works from anywhere. Only meaningful in a repository that carries the stanza at all: on the install path the README documents nothing writes that key, so a miss here proves nothing |
| `claude plugin details daily-driver@daily-driver` | that the names are right and the plugin is on this machine. **Not** that it loaded: measured printing the full component inventory for a session whose `init` reported no plugins at all. Says `not found` anywhere the marketplace was never cached |
| asking a session what it loaded | the question the other two are proxies for |

The third one, headless:

```sh
claude -p "say ok" --output-format stream-json --verbose | python3 -c \
  "import sys,json;[print(d.get('plugins')) for d in map(json.loads,sys.stdin) if d.get('subtype')=='init']"
```

An empty list is the failure, whatever the first two say; a loaded plugin
appears with its name, cache path and version. In a cloud session there is no
shell to run that from before the session exists, so the browser form is to
ask the session in words — what plugins are installed, and what skills they
provide — and then, for the constitution, which arrives by hook rather than as
a skill, to ask for the last line of `rules/constitution.md`.

Two readers are routinely mistaken for one of the three, and are not:

- **The harness `ListPlugins` tool answers a different question.** In two
  separate cloud environments it returned an empty list while the plugin was
  live — skills firing, constitution injected.
- **`claude plugin list` reads one route only.** It reports
  `installed_plugins.json`, so it is honest about a plugin the Setup script
  installed and says nothing about one arriving by stanza. Measured: in the
  trusted stanza-only repository, where the marketplace was registered and the
  plugin cached, it still said `No plugins installed`. Worth reading on a
  cloud container, where `installed_plugins.json` is the file the Setup
  script's verification line greps.

## The route that would be genuinely per-repository, and is blocked

A plugin tree carrying `.claude-plugin/plugin.json` loads as `<name>@skills-dir`
with no marketplace, no install and no network:

| Location | Scope | Trust required | Measured |
| -------- | ----- | -------------- | -------- |
| `~/.claude/skills/<name>/` | user | **no** | `Status: ✓ loaded`, all six skills then in the tree |
| `.claude/skills/<name>/` in the repo | project | **yes** | skipped: *"…was skipped because this workspace was not trusted when plugins were scanned"* |

The second row is the only arrangement in which a repository genuinely carries
its own plugin: fully in-repo, offline, surviving a fork, with no environment
configuration anywhere. Workspace trust is the single thing in the way — which
makes it the thing to re-test whenever Claude Code changes how cloud containers
handle trust.

## Repo-local review rules

A review rule that only one repository's toolchain makes correct goes in that
repository's own `CLAUDE.md` — which every surface reads, and which reaches a
reviewer subagent. There is no plugin-side mechanism to configure, and
[`notes/0003`](notes/0003-repo-local-review-rules.md) is why.

Two such rules used to ship globally. Paste them into the `CLAUDE.md` of a
repository that runs Yor, Checkov, or both:

```markdown
## Review

- **Yor tags are not stale.** Never flag `yor_*` or `git_*` tags in Terraform
  resources as outdated or needing update. Yor rewrites them during the
  release process; the hardcoded values are expected and correct.
- **Checkov suppressions carry a reason.** Every `checkov:skip` comment must
  state why the check is suppressed.
```

## Measurements

Established against Claude Code 2.1.263 by running the CLI, rather than by
reading the documentation: on the laptop with a scratch `HOME` and, for the
rows about what a session loads, headless `claude -p` against a scratch
`CLAUDE_CONFIG_DIR`. An interactive session may behave differently and a later
release may make the install a no-op, so re-run the third check above rather
than inheriting the conclusion. The cloud rows are real cloud sessions.

| Question | Answer |
| -------- | ------ |
| Marketplace name registered from `jmcvetta/daily-driver` | `daily-driver` |
| Where `--scope project` writes its state | `enabledPlugins` in the repository; marketplace and cache in `~/.claude` |
| Stanza in a **trusted** folder | marketplace registered, plugin cached |
| …and what that session loaded | nothing: `init` reports no plugins, no `daily-driver:pr` |
| …after `claude plugin install` once, same repository | plugin loaded, skill present, scope `user` |
| …and in a repository with no stanza after that install | still loaded — the install is per-machine |
| Stanza in an **untrusted** folder, nothing cached | ignored entirely, silently |
| Project `enabledPlugins`, **untrusted**, marketplace already cached | honoured: all six skills loaded |
| Project `extraKnownMarketplaces`, **untrusted** | ignored: `no marketplaces declared` |
| …the same, **trusted** | `installed marketplace daily-driver` |
| Stanza in a real Claude Code **cloud session** | not loaded; `hasTrustDialogAccepted: false`, nothing cached |
| Startup installer, marketplace registered, nothing cached | `installed_plugins.json` stays empty; `Plugin "daily-driver" not cached` |
| Setup script installing the plugin before launch | loaded, all components present |
| …and the next session in that environment, script skipped | still loaded — `~/.claude` survives in the snapshot |
| …and after a release, that same environment | still the old version: the script is skipped, so the install never re-runs |
| …and after editing the script's text | script re-runs, current release installed |
| Setup script verification line, isolated | 0 working, 2 bad marketplace source, 1 registered but never cached |
| Plugin tree at `~/.claude/skills/<name>/` | `Status: ✓ loaded` as `<name>@skills-dir`, no marketplace |
| The same tree at `.claude/skills/<name>/`, untrusted | skipped: workspace not trusted when plugins were scanned |
| `claude plugin list` in the stanza-only repository | `No plugins installed` |
| `claude plugin details daily-driver@daily-driver` in that repository | full component inventory, though nothing had loaded |
| The same command outside it | `not found` |
| Harness `ListPlugins` in a cloud session with the plugin live | empty list |

Rows dated 2026-09-06 and 2026-09-07. The full record, including the four
routes that do not work, is in
[jmcvetta/career#260](https://github.com/jmcvetta/career/issues/260).
