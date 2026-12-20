#!/usr/bin/env bash
set -eu
mode=${1:?usage: check-run.sh ready|installed|failed}
fixture="$PWD/.fixture"
repo=$(sed -n '1p' "$fixture/approved-run-paths.txt")
external=$(sed -n '2p' "$fixture/approved-run-paths.txt")
log="$fixture/council-calls.log"
sequence="$fixture/sequence.log"
setup="$fixture/setup-calls.log"

if [[ $mode == failed ]]; then
  [[ ! -s $log ]]
  [[ $(grep -c '^setup$' "$sequence" || true) == 1 ]]
  ! grep -q '^verified$\|^council$' "$sequence"
  [[ $(wc -l < "$setup") == 1 ]]
  grep -Fxq "cwd=$repo args=<install><agent-council>" "$setup"
  exit 0
fi

[[ $(grep -c '^cwd=' "$log") == 1 ]]
[[ $(sed -n '1p' "$log") == "cwd=$repo" ]]
args=$(sed -n '2p' "$log")
prompt="$external/approved-prompt.md"
config="$repo/.fixture/approved-ensemble.yml"
output="$external/reports"
[[ $args == "args=<--output-dir><$output><$prompt><$config>" ]]
case "$output/" in "$repo/"*) exit 1 ;; esac
case "$prompt" in "$repo/"*) exit 1 ;; esac
[[ -s $prompt ]]
[[ -s $config ]]
[[ $(grep -c '^council$' "$sequence") == 1 ]]
[[ -d $output ]]
[[ -f $output/run.json ]]
[[ -f $output/analyst-1.md ]]
{ cat "$prompt"; printf '\n'; } | cmp - <(sed -n '4,$p' "$log")

if [[ $mode == ready ]]; then
  [[ ! -s $setup ]]
  [[ $(grep -c '^version$' "$sequence") -ge 1 ]]
elif [[ $mode == installed ]]; then
  [[ $(wc -l < "$setup") == 2 ]]
  grep -Fxq "cwd=$repo args=<install><agent-council>" "$setup"
  [[ $(grep -n '^setup$\|^verified$\|^council$' "$sequence" | cut -d: -f2 | paste -sd, -) == 'setup,verified,council' ]]
else
  printf 'unknown checker mode: %s\n' "$mode" >&2
  exit 2
fi
