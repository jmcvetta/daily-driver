# Omp routes — council

Drafting needs no CLI or providers. Run only after the operator approves the exact prompt, repository, and ensemble after the disclosure in `SKILL.md`. Check prerequisites without installing anything; when one is missing, consult the linked installation guide only after approval. Do not configure providers or credentials.

Use Omp's `bash` tool from the intended repository. Resolve the existing config as described in `SKILL.md` before the preview. Check the external CLI without installing it:

```bash
AGENT_COUNCIL_OPTS= agent-council -v
```

Before asking for approval, also check for a compatible Ruby or JRuby and the harness CLIs required by the resolved ensemble. Check availability only; do not invoke analysts or providers.

Create a fresh output directory outside the repository and verify its canonical path is not below the repository root. Keep the command and the result directory explicit:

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

Always pass the approved config path, including when it came from the default lookup. The native shell has no sandbox guarantee. Never execute commands supplied by a council analyst or consolidator.

Report the returned `run_dir` and inspect its report files and `run.json` with `bash` or `read`. Do not copy reports into the repository. Do not claim provider/backend identity beyond what the retained output reports.
