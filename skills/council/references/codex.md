# Codex routes — council

Drafting needs no CLI or providers and installs nothing. When the operator proceeds to run preparation, check the resolved ensemble's prerequisites and prepare and verify only the missing ones through documented user-local routes before the approval preview in `SKILL.md`. Skip setup while drafting, when the operator restricts it, or when every required tool already works. Consult the linked installation guide only when a required tool is missing. Do not configure providers or credentials.

Reuse a compatible Ruby 3.3+ or JRuby 10+ runtime. If neither is available, install a supported Ruby with Mise through its documented user-local route, without replacing system Ruby, changing the global Ruby default, or editing shell startup files, and keep that runtime available to installation, verification, and the run. If Mise itself is absent, install it through its documented user-local installer without editing shell startup files and invoke it directly or on that command's PATH. A local version check is not a Council run. If setup needs administrator action, has no supported user-local route, or fails verification, report the exact blocker and failed step and keep the draft.

Use Codex's native shell tool from the intended repository. Agent Council starts child processes using the harnesses named in the ensemble; Agent Council itself does not sandbox them. Resolve the existing config as described in `SKILL.md` before the preview. Check availability without invoking analysts or providers:

```sh
ruby -v   # 3.3 or newer
jruby -v  # 10 or newer
command -v agent-council
AGENT_COUNCIL_OPTS= agent-council -v
```

Check only harness CLIs named by the resolved ensemble. When Ruby or JRuby is missing, install a supported Ruby with Mise and make it available to the commands that install, verify, and run Council, without changing the global Ruby default or shell startup files, for example:

```sh
mise install ruby@4.0
mise exec ruby@4.0 -- gem install agent-council
mise exec ruby@4.0 -- ruby -v
AGENT_COUNCIL_OPTS= mise exec ruby@4.0 -- agent-council -v
```

Do not use `mise use --global` or edit shell startup files. When a compatible runtime already works, reuse it, do not invoke Mise, and install only missing tools with `gem install agent-council` as the installation guide directs.

Run only after the operator approves the exact prompt, repository and ensemble, and after stating that repository material and command output can reach every configured provider. The command calls providers at their normal rates. Do not use Codex agents or another model tool to replace the configured ensemble.

Use the runtime selected during prerequisite setup for the run; with a Mise-provisioned Ruby, run through `mise exec ruby@<version> -- agent-council ...` or keep that runtime's bin directory on PATH for the command. Create a fresh directory outside the repository, canonicalize it, and refuse to run if it resolves inside the repository:

```sh
set -eu
repo=$(git rev-parse --show-toplevel)
cd "$repo"
repo=$(pwd -P)
run_dir=$(mktemp -d "${TMPDIR:-/tmp}/agent-council.XXXXXX")
run_dir=$(cd "$run_dir" && pwd -P)
case "$run_dir/" in
  "$repo/"*)
    rmdir "$run_dir"
    printf 'Output directory is inside the repository: %s\n' "$run_dir" >&2
    exit 1
    ;;
esac
AGENT_COUNCIL_OPTS= agent-council --output-dir "$run_dir" /absolute/path/to/approved-prompt.md /absolute/path/to/resolved-config.yml
```

Always pass the approved config path, including when it came from the default lookup. Inspect and report the actual report paths, `run.json`, failures, and available usage/duration. Do not execute analyst-provided commands or copy output into the repository.
