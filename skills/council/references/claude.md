# Claude Code routes — council

Drafting needs no CLI or providers. Run only after the operator approves the exact prompt, repository, and ensemble after the disclosure in `SKILL.md`. Check prerequisites without installing anything; when one is missing, consult the linked installation guide only after approval. Do not configure providers or credentials.

Use Claude Code's native `Bash` tool in the intended repository. Agent Council does not sandbox child processes. Resolve the existing config as described in `SKILL.md` before the preview. Check the external prerequisite without installing it:

```bash
command -v agent-council
AGENT_COUNCIL_OPTS= agent-council -v
```

Before asking for approval, also check for a compatible Ruby or JRuby and the harness CLIs required by the resolved ensemble. Check availability only; do not invoke analysts or providers.

Run only after the operator approves the exact prompt, repository and ensemble, and after stating that project material and command output can reach every configured provider. The command calls providers at their normal rates. Do not use `claude`, another model tool, or a second agent to substitute for the configured CLI ensemble.

Create a fresh report directory under the system temporary directory, canonicalize it, and reject any path inside the repository before calling the CLI:

```bash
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
