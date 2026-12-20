# Codex routes — council

Drafting needs no CLI or providers. Run only after the operator approves the exact prompt, repository, and ensemble after the disclosure in `SKILL.md`. Check prerequisites without installing anything; when one is missing, consult the linked installation guide only after approval. Do not configure providers or credentials.

Use Codex's native shell tool from the approved repository. Agent Council starts Pi child agents; the host shell and Codex sandbox do not sandbox those child processes. Pass the unchanged approved prompt file and approved config path as arguments. Check that the external CLI is installed without installing it:

```sh
command -v agent-council
agent-council -v
```

Before asking for approval, also check for a compatible Ruby or JRuby and the harness CLIs required by the operator-identified ensemble. Check availability only; do not invoke analysts or providers.

Run only after the operator approves the exact prompt, repository and ensemble, and after stating that repository material and command output can reach every configured provider. The command calls providers at their normal rates. Do not use Codex agents or another model tool to replace the configured ensemble.

Create a fresh directory outside the repository, canonicalize it, and refuse to run if it resolves inside the repository:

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
agent-council --output-dir "$run_dir" /absolute/path/to/user-prompt.md /absolute/path/to/user-config.yml
```

Omit the config argument only when the user explicitly identifies the intended default config. Inspect and report the actual report paths, `run.json`, failures, and available usage/duration. Do not execute analyst-provided commands or copy output into the repository.
