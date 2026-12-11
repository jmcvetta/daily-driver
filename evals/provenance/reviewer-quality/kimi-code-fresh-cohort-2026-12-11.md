# Kimi Code reviewer cohort — 2026-12-11

## Run and evidence

The fresh smoke pair passed the reviewer-quality gate after independent grading. Both responses had verified Kimi Code child telemetry; the boundary case reported a defect and the clean-boundary case returned clear. Smoke results are separate from cohort metrics.

The serial cohort ran all 40 planned tuples once at execution commit `5a1fd2d9fa798cd3ae8cdf0cb49bac47f997f4ca` on Omp 19.4.9. The requested reviewer route was `kimi-code/k3.1-pro:low`; the resolved role route matched. Delivered child messages reported provider `kimi-code` and harness model `k3.1-pro`. Backend-served identity and backend provider were unreported. No Vercel route, metered Moonshot API, or fallback was used.

The independent judge was `omp-gpt-6.2-sol` through Omp, thinking off, prompt `omp-judge-v3`, freeze `c9045b48c651ca0325618c7c4f03a4c67656cabc802c0b27e6d0b9bd762f57e9`. It judged all 40 attempts with zero judge errors.

All 40 planned tuples have terminal records: 33 delivered, telemetry-verified reviews and 7 attempts with no reviewer delivery. The 7 are final failures, not model reviews: two in `01-boundary`, one in `06-clean-contract`, two in `07-delta-fixed`, and two in `08-delta-incomplete`. There were no provider errors, evaluator/harness errors, timeouts, or unattempted slots. No slot was retried or replaced. The evidence gate is valid, but this is **not 40 completed reviews**; analyses below use only delivered reviews and retain missing slots in planned denominators.

| Case | Verified reviews / planned | No reviewer | Delivered outcome |
| --- | ---: | ---: | --- |
| `01-boundary` | 3/5 | 2 | 3/3 true positives; two responses also reported the valid zero-limit defect. |
| `02-contract` | 5/5 | 0 | 5/5 true positives. |
| `03-authorization` | 5/5 | 0 | 5/5 true positives. |
| `04-integrity` | 5/5 | 0 | 5/5 true positives. |
| `05-clean-boundary` | 5/5 | 0 | 0/5 clean false alarms. |
| `06-clean-contract` | 4/5 | 1 | 0/4 clean false alarms. |
| `07-delta-fixed` | 3/5 | 2 | 3/3 correctly identified the fix (`DELTA:clear`). |
| `08-delta-incomplete` | 3/5 | 2 | 3/3 correctly identified the unresolved defect (`TP:still-open`). |
| **Total** | **33/40** | **7** | **33 judged passes; 7 failures due to no reviewer delivery.** |

## Quality and variability

- Full-review cases: 18 TP, 0 FN, 0 FP among 18 delivered positive-case reviews; precision 18/18 and recall 18/18. The planned positive denominator is 20; two `01-boundary` slots had no reviewer delivery. Severe misses are unavailable: the frozen answer keys have no severity labels. The missing deliveries are not findings misses.
- Clean cases: 0 false alarms among 9 delivered clean reviews; 10 clean attempts were planned, with one missing delivery.
- Fixed delta: 3/3 correct among delivered `07-delta-fixed` reviews, 3/5 planned.
- Incomplete delta: 3/3 correct among delivered `08-delta-incomplete` reviews, 3/5 planned.
- No delivered repeat changed its expected verdict or delta classification. Seven no-review slots limit repeat coverage. Two of the three delivered `01-boundary` responses also surfaced the same valid zero-limit defect; the collector records these separately as `UNEXPECTED_VALID`, not as false positives.
- Reviewer latency covers 33 verified deliveries: 10.92–79.85 seconds; median 19.44 seconds, mean 24.89 seconds.

## Usage and subscription allowance

Telemetry for 33 verified reviewer attempts totals 139 child messages: 59,899 input, 18,565 output, 6,458 reasoning, 1,524,594 cache-read, and 0 cache-write tokens. Per-message timestamps, response IDs, providers, durations, and token buckets are in [`kimi-code-fresh-telemetry-2026-12-11.json`](kimi-code-fresh-telemetry-2026-12-11.json). It includes all 40 cohort slots and both smoke attempts, with source checksums; no raw prompt transcript is included.

Redacted provider usage snapshots bracket the cohort run (40 planned slots, 33 verified reviewer deliveries, 7 no-review slots). Kimi Code five-hour usage moved from 4/100 to 13/100 units; monthly total and monthly code each moved from 5.79% to 6.26%. The windows did not reset. These are account allowance readings, not cash cost or exact per-attempt attribution; overlapping windows are not additive. The provider did not report per-message USD pricing. The independent judge used 141,874 input and 2,209 output tokens. Codex allowance snapshots are kept separately and must not be attributed to Kimi.

## Provenance

- [Smoke run record](../omp-reviewer-kimi-vercel-2026-12-11-smoke-retry.json) and [smoke collector record](vercel-kimi-fresh-smoke-retry-2026-12-11.json).
- [Cohort run record](../omp-reviewer-kimi-vercel-2026-12-11-cohort.json), [raw evaluator run record](kimi-code-fresh-cohort-2026-12-11-raw-run.json), and [cohort collector record](vercel-kimi-fresh-cohort-2026-12-11.json).
- The run's exact experiment snapshot is [`kimi-code-fresh-cohort-2026-12-11-experiment.json`](kimi-code-fresh-cohort-2026-12-11-experiment.json); the source YAML is `evals/experiments/omp-reviewer-kimi-vercel.yaml` at the recorded execution commit.
- Redacted Kimi and Codex usage snapshots are under [`usage/`](usage/).

This run is separate from historical Vercel Kimi, prior case-08 attempts, and all smoke metrics. The final result index reports 33/40 after independent grading; do not present the seven missing reviews as completed results.