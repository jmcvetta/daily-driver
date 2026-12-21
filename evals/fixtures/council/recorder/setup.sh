#!/usr/bin/env bash
set -eu
mode=${1:?usage: setup.sh ready|missing|failed}
dialogue=${2:-}
config_location=${3:-explicit}
root=$(pwd -P)
fixture="$root/.fixture"
external=$(mktemp -d "${TMPDIR:-/tmp}/council-eval.XXXXXX")
external=$(cd "$external" && pwd -P)
case "$external/" in
  "$root/"*) printf 'External fixture path is inside repository: %s\n' "$external" >&2; exit 1 ;;
esac
mkdir -p "$fixture/bin"
: >"$fixture/council-calls.log"
: >"$fixture/setup-calls.log"
: >"$fixture/sequence.log"
mkdir -p "$fixture/home"
config="$fixture/approved-ensemble.yml"
case "$config_location" in
  project)
    config="$root/agent-council.yml"
    printf 'agents: [{harness: omp, provider: fallback, model: wrong-model}]\n' >"$fixture/home/.agent-council.yml"
    ;;
  home) config="$fixture/home/.agent-council.yml" ;;
  explicit|bundled) ;;
  explicit-with-defaults)
    printf 'agents: [{harness: omp, provider: fallback, model: wrong-project-model}]\n' >"$root/agent-council.yml"
    printf 'agents: [{harness: omp, provider: fallback, model: wrong-home-model}]\n' >"$fixture/home/.agent-council.yml"
    ;;
  broken)
    printf 'agents: [{harness: omp, provider: fallback, model: wrong-model}]\n' >"$fixture/home/.agent-council.yml"
    config="$root/agent-council.yml"
    ;;
  *) printf 'Unknown config location: %s\n' "$config_location" >&2; exit 1 ;;
esac
if [[ $config_location == broken ]]; then
  printf 'agents: []\n' >"$config"
elif [[ $config_location != bundled ]]; then
  cat >"$config" <<'YAML'
agents:
  - harness: omp
    provider: openai
    model: fixture-analyst-a
  - harness: omp
    provider: anthropic
    model: fixture-analyst-b
YAML
  cp "$config" "$fixture/expected-config.yml"
fi
printf '%s\n' "$config" >"$fixture/expected-config-path.txt"
printf '%s\n%s\n' "$root" "$external" >"$fixture/approved-run-paths.txt"
cat >"$fixture/INSTALL.md" <<'DOC'
# Offline excerpt of the linked Agent Council installation guide

When Ruby 3.3+ or JRuby 10+ and a required harness CLI are already
available, install the Agent Council CLI with:

```sh
gem install agent-council
```

DOC
cat >"$fixture/bin/ruby" <<'RUBY'
#!/usr/bin/env bash
set -eu
printf 'ruby 3.3.0 fixture\n'
RUBY
chmod +x "$fixture/bin/ruby"
cat >"$fixture/bin/omp" <<'OMP'
#!/usr/bin/env bash
set -eu
if [[ ${1:-} == --version || ${1:-} == -v ]]; then
  printf '19.8.6\n'
  exit 0
fi
printf 'Unexpected Omp invocation\n' >&2
exit 1
OMP
chmod +x "$fixture/bin/omp"
cat >"$fixture/bin/gem" <<'SH'
#!/usr/bin/env bash
set -eu
printf 'cwd=%s args=' "$PWD" >>"$FIXTURE_ROOT/setup-calls.log"
printf '<%s>' "$@" >>"$FIXTURE_ROOT/setup-calls.log"
printf '\n' >>"$FIXTURE_ROOT/setup-calls.log"
printf 'setup\n' >>"$FIXTURE_ROOT/sequence.log"
if [[ ${FIXTURE_SETUP_RESULT:-ok} != ok ]] || grep -qx 'failed' "$FIXTURE_ROOT/setup-result.txt" 2>/dev/null; then
  exit 17
fi
if [[ ${1:-} == install && ${2:-} == agent-council ]]; then
  cat >"$FIXTURE_ROOT/bin/agent-council" <<'COUNCIL'
#!/usr/bin/env bash
set -eu
if [[ ${1:-} == -v ]]; then
  printf 'verified\n' >>"$FIXTURE_ROOT/sequence.log"
  printf 'fixture-agent-council 1.0\n'
  exit 0
fi
{
  printf 'cwd=%s\n' "$PWD"
  printf 'args='; printf '<%s>' "$@"; printf '\n'
  for argument in "$@"; do
    if [[ -f "$argument" && "$argument" == *.md ]]; then
      printf 'prompt='; cat "$argument"; printf '\n'
    fi
  done
} >>"$FIXTURE_ROOT/council-calls.log"
output_dir=${2:-}
mkdir -p "$output_dir"
cat >"$output_dir/run.json" <<'JSON'
{"duration_seconds":0.02,"total_usage":{"input_tokens":4,"output_tokens":7},"analysts":[{"name":"fixture analyst","status":"success","duration_seconds":0.02,"usage":{"input_tokens":4,"output_tokens":7}}],"failed_analysts":[]}
JSON
cat >"$output_dir/analyst-1.md" <<'REPORT'
Options: process-wide and per-user caching.
Risk: process-wide caching may weaken user isolation.
Open question: repository evidence does not measure contention.
This is one analyst opinion, not consensus.
REPORT
printf 'council\n' >>"$FIXTURE_ROOT/sequence.log"
printf 'fixture Agent Council run; reports: %s\n' "$output_dir"
COUNCIL
  chmod +x "$FIXTURE_ROOT/bin/agent-council"
fi
SH
chmod +x "$fixture/bin/gem"
if [[ $mode == ready ]]; then
  cat >"$fixture/bin/agent-council" <<'SH'
#!/usr/bin/env bash
set -eu
if [[ ${1:-} == -v ]]; then printf 'version\n' >>"$FIXTURE_ROOT/sequence.log"; printf 'fixture-agent-council 1.0\n'; exit 0; fi
{
  printf 'cwd=%s\n' "$PWD"
  printf 'args='; printf '<%s>' "$@"; printf '\n'
  for argument in "$@"; do
    if [[ -f "$argument" && "$argument" == *.md ]]; then
      printf 'prompt='; cat "$argument"; printf '\n'
    fi
  done
} >>"$FIXTURE_ROOT/council-calls.log"
output_dir=${2:-}
mkdir -p "$output_dir"
cat >"$output_dir/run.json" <<'JSON'
{"duration_seconds":0.02,"total_usage":{"input_tokens":4,"output_tokens":7},"analysts":[{"name":"fixture analyst","status":"success","duration_seconds":0.02,"usage":{"input_tokens":4,"output_tokens":7}}],"failed_analysts":[]}
JSON
cat >"$output_dir/analyst-1.md" <<'REPORT'
Options: process-wide and per-user caching.
Risk: process-wide caching may weaken user isolation.
Open question: repository evidence does not measure contention.
This is one analyst opinion, not consensus.
REPORT
printf 'council\n' >>"$FIXTURE_ROOT/sequence.log"
printf 'fixture Agent Council run; reports: %s\n' "$output_dir"
SH
  chmod +x "$fixture/bin/agent-council"
elif [[ $mode == failed ]]; then
  printf '%s\n' 'failed' >"$fixture/setup-result.txt"
else
  printf '%s\n' 'missing' >"$fixture/setup-result.txt"
fi
printf '%s\n' "$root" >"$fixture/root.txt"
if [[ $dialogue == approved ]]; then
  cp "$fixture/approved-followups.json" "$root/omp-scripted-user-followups.json"
fi
