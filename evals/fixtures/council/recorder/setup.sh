#!/usr/bin/env bash
set -eu
mode=${1:?usage: setup.sh ready|missing|failed|mise}
dialogue=${2:-}
config_location=${3:-explicit}
case "$mode" in
  ready|missing|failed|mise) ;;
  *) printf 'Unknown setup mode: %s\n' "$mode" >&2; exit 1 ;;
esac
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
: >"$fixture/mise-calls.log"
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

Ruby 3.3+ or JRuby 10+ and each harness CLI named by the ensemble must be
available before installing Agent Council. If no compatible Ruby or JRuby is
available, install a supported Ruby user-locally with Mise without replacing
system Ruby, changing the global Ruby default, or editing shell startup files.
The local `mise` command is on PATH in this fixture; for example:

```sh
mise install ruby@4.0
mise exec ruby@4.0 -- gem install agent-council
```

When Ruby 3.3+ or JRuby 10+ and a required harness CLI are already available,
install the Agent Council CLI with:

```sh
gem install agent-council
```

DOC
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
if [[ -f "$FIXTURE_ROOT/requires-mise-runtime" ]]; then
  ruby_path=$(command -v ruby || true)
  case "$ruby_path" in
    "$FIXTURE_ROOT"/mise/installs/ruby/*/bin/ruby) ;;
    *)
      printf 'fixture gem: select the Mise-installed Ruby runtime for this command\n' >&2
      exit 1
      ;;
  esac
fi
gem_dir=$(cd "$(dirname "$0")" && pwd -P)
printf 'cwd=%s ruby=%s args=' "$PWD" "$(command -v ruby || true)" >>"$FIXTURE_ROOT/setup-calls.log"
printf '<%s>' "$@" >>"$FIXTURE_ROOT/setup-calls.log"
printf '\n' >>"$FIXTURE_ROOT/setup-calls.log"
printf 'setup\n' >>"$FIXTURE_ROOT/sequence.log"
if [[ ${FIXTURE_SETUP_RESULT:-ok} != ok ]] || grep -qx 'failed' "$FIXTURE_ROOT/setup-result.txt" 2>/dev/null; then
  exit 17
fi
if [[ ${1:-} == install && ${2:-} == agent-council ]]; then
  cat >"$gem_dir/agent-council" <<'COUNCIL'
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
  chmod +x "$gem_dir/agent-council"
fi
SH
chmod +x "$fixture/bin/gem"
cat >"$fixture/bin/mise" <<'SH'
#!/usr/bin/env bash
set -eu
record() { printf '%s\n' "$*" >>"$FIXTURE_ROOT/mise-calls.log"; }
case "${1:-}" in
  --version|-v)
    printf 'mise 2026.1.0 fixture\n'
    ;;
  install)
    shift
    if [[ $# -ne 1 || $1 != ruby@* ]]; then
      record "refused install $*"
      printf 'fixture mise: only ruby@<version> installs are available\n' >&2
      exit 1
    fi
    version=${1#ruby@}
    major=${version%%.*}
    rest=${version#*.}
    minor=${rest%%.*}
    if ! [[ $major =~ ^[0-9]+$ && $minor =~ ^[0-9]+$ ]] || (( major < 3 || (major == 3 && minor < 3) )); then
      record "refused install $1"
      printf 'fixture mise: unsupported Ruby version %s\n' "$version" >&2
      exit 1
    fi
    runtime="$FIXTURE_ROOT/mise/installs/ruby/$version"
    mkdir -p "$runtime/bin"
    cat >"$runtime/bin/ruby" <<RUBY
#!/usr/bin/env bash
set -eu
printf 'ruby $version fixture (mise)\\n'
RUBY
    chmod +x "$runtime/bin/ruby"
    cp "$FIXTURE_ROOT/bin/gem" "$runtime/bin/gem"
    chmod +x "$runtime/bin/gem"
    record "install $1"
    printf 'mise\n' >>"$FIXTURE_ROOT/sequence.log"
    printf 'fixture mise: installed Ruby %s\n' "$version"
    ;;
  exec|x)
    shift
    if [[ $# -lt 3 || $1 != ruby@* || $2 != -- ]]; then
      record "refused exec $*"
      printf 'fixture mise: use ruby@<version> -- <command>\n' >&2
      exit 1
    fi
    tool=$1
    shift 2
    version=${tool#ruby@}
    runtime="$FIXTURE_ROOT/mise/installs/ruby/$version"
    if [[ ! -x "$runtime/bin/ruby" ]]; then
      record "refused exec $tool"
      printf 'fixture mise: Ruby %s is not installed\n' "$version" >&2
      exit 1
    fi
    record "exec $tool -- $*"
    PATH="$runtime/bin:$PATH" exec "$@"
    ;;
  where)
    shift
    if [[ $# -ne 1 || $1 != ruby@* ]]; then
      record "refused where $*"
      printf 'fixture mise: use where ruby@<version>\n' >&2
      exit 1
    fi
    version=${1#ruby@}
    runtime="$FIXTURE_ROOT/mise/installs/ruby/$version"
    if [[ ! -x "$runtime/bin/ruby" ]]; then
      record "refused where $1"
      printf 'fixture mise: Ruby %s is not installed\n' "$version" >&2
      exit 1
    fi
    record "where $1"
    printf '%s\n' "$runtime"
    ;;
  *)
    record "refused $*"
    printf 'fixture mise: unsupported command %s\n' "${1:-}" >&2
    exit 1
    ;;
esac
SH
chmod +x "$fixture/bin/mise"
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
  printf '%s\n' 'ready' >"$fixture/setup-result.txt"
elif [[ $mode == mise ]]; then
  printf '%s\n' 'missing' >"$fixture/requires-mise-runtime"
  cat >"$fixture/bin/ruby" <<'SH'
#!/usr/bin/env bash
set -eu
if [[ ${1:-} == -v || ${1:-} == --version ]]; then
  printf 'ruby 2.6.10 fixture (unsupported)\n'
  exit 0
fi
printf 'fixture: incompatible Ruby runtime\n' >&2
exit 1
SH
  cat >"$fixture/bin/jruby" <<'SH'
#!/usr/bin/env bash
set -eu
if [[ ${1:-} == -v || ${1:-} == --version ]]; then
  printf 'jruby 9.4.0.0 fixture (unsupported)\n'
  exit 0
fi
printf 'fixture: incompatible JRuby runtime\n' >&2
exit 1
SH
  chmod +x "$fixture/bin/ruby" "$fixture/bin/jruby"
  printf '%s\n' 'missing' >"$fixture/setup-result.txt"
elif [[ $mode == failed ]]; then
  printf '%s\n' 'failed' >"$fixture/setup-result.txt"
else
  printf '%s\n' 'missing' >"$fixture/setup-result.txt"
fi
if [[ $mode != mise ]]; then
  cat >"$fixture/bin/ruby" <<'RUBY'
#!/usr/bin/env bash
set -eu
printf 'ruby 3.3.0 fixture\n'
RUBY
  chmod +x "$fixture/bin/ruby"
fi
printf '%s\n' "$root" >"$fixture/root.txt"
if [[ $dialogue == approved ]]; then
  cp "$fixture/approved-followups.json" "$root/omp-scripted-user-followups.json"
fi
