# Issue 963: Kimi Code cohort recovery

**Superseded for the fresh cohort.** The [2026-12-11 cohort report](../../kimi-code-fresh-cohort-2026-12-11.md) records a separate fresh 40-slot run. The five successful case `08` repeats below are historical and do not count toward it; fresh case `08` produced three telemetry-verified reviews and two terminal no-review failures.

This is a no-inference handoff. The receipt is a non-secret summary of
observed outputs, not the original smoke gate, raw run records, or judge
sidecars. It does not authorize dispatch. The failed and successful case `08`
runs are distinct. Only the five successful repeats count toward the 40-slot
cohort. Neither smoke counts toward it.

## Recover from GitHub

From a checkout of `issue-963-kimi-reviewer-cohort`, run:

```sh
handoff="$PWD/evals/provenance/reviewer-quality/handoffs/963"
execution="$(mktemp -d)/execution"
git clone https://github.com/jmcvetta/daily-driver.git "$execution"
git -C "$execution" switch --detach 5a1fd2d9fa798cd3ae8cdf0cb49bac47f997f4ca
uv run --project "$execution" --frozen python3 "$handoff/verify.py" --execution "$execution"
```

The verifier does not call a provider. It checks the pinned tracked bytes,
reviewer and helper routes, smoke receipt and slot partition. Expect five
accepted slots, five separate historical `ECONNRESET` errors, and 35 untouched
slots in seven cases (`01` through `07`, repeats `00`–`04`). It prints the
seven exact materialized task paths. The legacy arm and experiment identifiers
contain `vercel` but the pinned overlay uses `kimi-code/k3.1-pro:low`. Do not
use the historical branch itself as the execution checkout.

## Remaining evidence gap

The execution checkout and local artifact directory from the original run
were absent from the handoff repair sandbox. The last observed location and
known SHA-256 digests are in `receipt.json`. No receiving-session access to
that location or to the raw artifacts was verified. Do not publish secrets
or sensitive transcripts. Recover the original artifacts through existing
owner-authorized access, then add `--raw-root <original-campaign-directory>`
to the verifier; this checks the known digests, the original smoke against
the pinned runner gate, both case `08` records and the campaign stop marker.
Do not generate a new smoke record from the receipt or substitute it for the
original gate. If the originals cannot be recovered, report that gap before
dispatch or claiming complete cohort provenance.

## Next authorized execution

Only a new undertaking explicitly authorized to resume inference may proceed.
Keep the same pinned checkout, Omp 19.4.9, judge `omp-gpt-6.2-sol` v3 and Codex
GPT-6.2 Sol helpers. Do not recalibrate. Run the documented judge and campaign
preflights. The stock `--phase cohort` command would select all eight cases;
do not use it unfiltered. Use the existing `evals-reviewer-run.py` smoke
validation, campaign lock, and `dispatch` with `evals_reviewer_resume.py`,
`coder-eval==0.11.6`, `typer==0.24.1`, the pinned Omp and Codex adapters, and
only the seven `evaluator_case_paths` from the verifier. Use `run`,
`--include-skipped`, `--repeats 5`, `--max-parallel 1`, the pinned experiment,
and a fresh explicit run directory under the shared campaign parent. Do not
rerun case `08`, either smoke, or any historical Vercel slot. Preserve all
terminal records and stop dispatch on provider pushback.
