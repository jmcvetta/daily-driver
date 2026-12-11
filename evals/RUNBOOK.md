# Reviewer-quality campaign runbook

The ordered procedure for a paid reviewer-quality campaign: preflight,
calibration, smoke, cohort, record, report. It exists because the same
recovery steps were being rediscovered from prose and from provenance JSON.
The suite's measurement contract is in
[`ARCHIVE.md`](ARCHIVE.md#reviewer-quality-comparison); this file
owns the operating order and the actions each terminal state permits.

Nothing here starts a campaign. Each paid phase needs the authority the task
names, and a stop is a stop.

## Inputs

- `JUDGE`: a judge id under `evals/judges/`, for example `omp-gpt-6.1-sol`.
- One experiment per arm under `evals/experiments/`, each pinning exactly one
  route overlay under `evals/fixtures/*/shared/routes/`.
- The eight frozen cases in `evals/tasks/reviewer-quality/`.

Arm names are the `--arm` values in `scripts/evals-reviewer-run.py`. Do not
copy an arm table from one campaign into another; the experiment and overlay
are the source.

## Phases

Reviewer-quality slots launch the configured Omp reviewer directly, with no
parent model turn or title lookup. Each run has a sibling
`<run-directory>.direct-reviewer.json` protocol marker. Keep this marker with
the run: the collector uses it to identify unattempted slots and preserve the
planned denominator. Each slot retains its launch, runtime, delivery, format,
route and independent-judge evidence separately. A missing review is not a
findings-quality result. A legacy parent-dispatch run cannot be resumed using
the direct-reviewer protocol.

Run from the repository root, in this order. Every attempt in a campaign runs
serially. Use the same run parent directory for every arm and phase in a
campaign: the runner locks that directory and refuses dispatch after provider
pushback has been recorded there.

| Phase | Command | Cost | Gate |
| --- | --- | --- | --- |
| Install | `make evals-install && make evals-setup-omp` | free | `omp` and the pinned `coder-eval` resolve |
| Plan | `make evals-plan-reviewer-quality` | free | every arm registers and plans |
| Preflight | `make evals-campaign-preflight JUDGE=<id> EXPERIMENT='<experiment> <experiment>'` | free, read-only | no `fail` line |
| Judge preflight | `make evals-judge-preflight JUDGE=<id>` | free | `evals/tasks-judged/reviewer-quality/` holds all eight cases |
| Calibrate | `uv run --frozen python3 scripts/evals-judge.py calibrate-batch --judge <id> --set <labels-1> <record-1> --set <labels-2> <record-2> --stop-on-transport-error` | paid, small | all examples run unless transport is ambiguous; every set meets its acceptance rule |
| Smoke | `python3 scripts/evals-reviewer-run.py --arm <arm> --phase smoke --run-dir evals/runs/<campaign>/<arm>-smoke` | paid | the collected smoke passes |
| Collect smoke | `python3 scripts/evals-reviewer-quality.py --arm <arm> --experiment <experiment> --run-dir <smoke-dir> --case reviewer-quality-01-boundary --case reviewer-quality-05-clean-boundary --repeats 1 --output evals/provenance/reviewer-quality/<arm>-smoke.json` | free | exit 0; `gate.valid` is true |
| Cohort | `uv run --frozen python3 scripts/evals-reviewer-run.py --arm <arm> --phase cohort --run-dir evals/runs/<campaign>/<arm>-cohort --smoke-record evals/provenance/reviewer-quality/<arm>-smoke.json` | paid | a fresh run directory; no retry |
| Collect cohort | `python3 scripts/evals-reviewer-quality.py --arm <arm> --experiment <experiment> --run-dir <cohort-dir> --repeats 5 --output evals/provenance/reviewer-quality/<arm>-cohort.json` | free | exit 0 on a complete cohort; exit 3 records invalid evidence |
| Report | `make evals-render-results` and the approved report update | free | the rendered rows agree with the record |

Notes:

- The preflight is read-only. Its usage probe reads the provider's own balance
  report and never spends.
- The judge calibration is a paid inference step. A prior calibration for
  another route, model, prompt version or label set does not transfer.
  All Omp judge calls use an isolated config with
  `retry.enabled`, `modelFallback`, `usageAwareFallback`, and
  `waitForUsageReset` disabled. Vercel judge calls also restrict the selected
  model to the configured upstream.
- The ordered `--set` pairs run serially. A completed set that misses its
  acceptance rule does not prevent remaining sets from running. A transport
  or timeout error with `--stop-on-transport-error`, or any observed
  model/provider mismatch, checkpoints the example and stops later dispatch.
  Use distinct output paths.
- `--allow-invalid` on the collector exists only to regenerate historical
  evidence. Never use it for a campaign.
- Keep `evals/runs/latest` out of a campaign. Name every run directory.
- A smoke is two attempts, `01-boundary` and `05-clean-boundary`, once per arm.
  It is excluded from cohort metrics.
- The smoke must show two completed, correctly attributed reviews with verified
  reviewer telemetry and passing outcomes. Its reviewer selector and experiment
  and route-overlay fingerprints must match the active arm. Collect a new smoke
  for a changed route; do not edit historical records.
- Vercel reviewers also need a complete numeric USD comparison. Subscription
  reviewers need complete token usage, not a dollar price. The collector does
  not measure subscription allowance; use the provider's separate usage report.

### Replace a failed smoke case

Use this procedure only for a scoped replacement of a case that stopped before
reviewer dispatch. Preserve the original run and do not repeat its passing case.
Before dispatch, verify the title command in the pinned Omp setup without
inference: inspect `daily_driver_set_session_title --help` and confirm the
command can set a title in that session. Do not change the frozen case, adapter,
plugin, or reviewer configuration to obtain a pass.

From the runner checkout, add `--smoke-case 01-boundary` or
`--smoke-case 05-clean-boundary` to the smoke command and give it a fresh
directory under the same campaign parent. For a prior smoke from a different
execution checkout, pass `--execution-root` and `--execution-commit` to use the
same clean revision. Record and grade only the replacement run, from the pinned
execution checkout with the same independent judge and frozen rubric.

Collect with both smoke `--case` arguments, `--repeats 1`,
`--run-dir <original> --record <original-record>`,
`--run-dir <replacement> --record <replacement-record>`, and
`--replace-smoke-case reviewer-quality-<case>`. The collector selects one
attempt from each run, rejects a different execution revision or judge freeze,
and leaves both source records intact. Use the cohort runner's normal smoke
gate; a failing replacement does not open the cohort or authorize another run.

### Diagnose a missing reviewer dispatch

For GLM Flash's `01-boundary` case, use `--arm vercel-glm-flash-deterministic
--phase smoke --smoke-case 01-boundary` with a fresh run directory. The local
parent transport calls Omp's native `task` and `wait`; it cannot supply its
own review. The reviewer still uses the GLM Flash Z.ai-only route. Grade a
delivered response with the same independent judge. A missing or failed
delivery is a setup failure, not a reviewer miss.

This run changes the parent mechanism. Record it separately; do not pair it
with a model-driven smoke, use it as a cohort gate, or pool it into the
matched comparison.

## Terminal states and the only permitted action

The collector writes the status and the cause; the runbook says what may
happen next. In every row, preserve the record and the run directory.

| State | Meaning | Permitted action | Evidence |
| --- | --- | --- | --- |
| `provider_error` | The provider refused the request: quota, rate limit, `402`, or insufficient funds. | Stop the process group. Do not retry, switch provider, buy credit, or change a plan. Resume only on explicit operator authorization and with a fresh run directory. | `provider-stop.json`; `attempts[].error`; `gate.reasons` |
| `harness_error` | The harness or adapter failed before a reviewer result. | Read `attempts[].error` (`message`, `category`, `component`, `stderr_tail`), fix the cause, then rerun the affected slot only with authorization. Never count it as a model result. | `attempts[].error`; the local task log |
| `interrupted` | The run stopped before a terminal evaluator record. | Keep the original log. The resume wrapper stages a labelled `ERROR` marker in the successor so the evaluator cannot replay the slot. Rerun only with authorization. | the marker; the original log |
| `judge_error` | The judge could not grade a completed reviewer result. | Do not rerun the subject. Fix the calibration or the label definitions, recalibrate, and regrade the preserved responses. | the judge sidecar and the calibration record |
| `attribution_mismatch` | The delivered reviewer result, the parent's final JSON, or the adapter's resolved route disagree. | Treat the attempt as unattributable. Fix the capture path (the parent calls `wait` immediately after dispatch), then rerun with authorization. | `attribution.mismatches`; `attempts[].reviewer_telemetry` |
| `delivery_unverified` | A final response exists but no completed reviewer result was captured. | Same as `attribution_mismatch`: fix capture, rerun with authorization, never infer the reviewer wrote it. | `attempts[].reviewer_delivery_observed` |
| `unreported` cost | The reviewer usage or its price card is missing. | Record `unreported`. Never record zero, never use the parent's cost, and do not claim a measured-cost comparison. | `summary.reviewer_telemetry`; the price tables |
| smoke gate failed | The smoke record does not meet the cohort conditions. | Do not dispatch the cohort. Fix the named condition and collect a new smoke. | the collector's `gate.reasons`; the runner's refusal |

Historical records may predate per-attempt error details. The preserved Vercel
DeepSeek cohort marks the 16 refusals with `provider_error`; its
[`vercel-quota-stop.json`](provenance/reviewer-quality/vercel-quota-stop.json)
records the campaign-level refusal text. Do not reconstruct missing per-attempt
messages from that sidecar.

## Stop and resume

- The runner takes `.reviewer-campaign.lock` for dispatch. On provider
  pushback it terminates the process group, exits 3, and writes
  `provider-stop.json` at both the run and campaign levels. Keep both
  records. Do not remove the campaign marker to resume; any authorized
  replacement uses a fresh campaign directory and accounts for prior slots.
- Do not purchase credit, change a plan, migrate credentials, or evade a limit.
  A fallback provider, model, upstream, or effort is not a permitted recovery.
- Refused slots are not model results. They keep their place in the record and
  are rerun only in fresh run directories with explicit authorization.
- Recalibration after a prompt or label change is a separate paid step. It does
  not authorize the subject cohort.
- A stop leaves the record publishable. The collector writes the artifact
  before it exits, and a partial cohort is reported as partial.

To inspect an interrupted cohort without spending, use the cohort command
with `--run-dir` pointing at the existing run and add `--resume --plan-only`.
Provide the passing smoke for that route. If the original subject inputs are
in a different checkout, pass `--execution-root` and its full
`--execution-commit`. Keep the original experiment, overlay, materialized
cases, fixtures, adapter, and Omp runtime fixed. Do not mix results across a
change to them.

After reconciling the plan against the preserved evidence and passing preflight,
remove `--plan-only` to launch only untouched slots. The runner creates a
single `<original>-resume` successor, never edits the source, and preserves
terminal and interrupted slots in their original case/repeat positions.
If the successor is interrupted, inspect and resume that successor, not its
source. Grade and collect the successor as one run after it has an aggregate
record. Do not pool the source and successor as separate cohorts.

## Pointers

- [`ARCHIVE.md`](ARCHIVE.md#reviewer-quality-comparison): the reviewer-quality
  contract, metrics and the accepted evidence.
- `scripts/evals-campaign-preflight.py`: the checks and their remedies.
- `scripts/evals-reviewer-quality.py`: the evidence gate, `error_causes`, and
  the per-attempt `error` object.
- `scripts/evals-reviewer-run.py`: the smoke prerequisite and provider stop.
