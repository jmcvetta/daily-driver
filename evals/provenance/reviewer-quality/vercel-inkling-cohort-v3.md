# Inkling 2 Small reviewer cohort

Run `vercel-inkling-cohort-resume` used the frozen reviewer-quality inputs at execution commit `8eaa7a0086e313ede13a898c4183d8df3cc80464`, with Inkling 2 Small `high` restricted to Fireworks through Vercel. The parent and helpers used GPT-6.2 Sol through Codex; the independent GPT-6.2 Sol judge graded all 40 attempts with zero criterion errors. The judge freeze is recorded in the linked sanitized provenance.

All 40 planned tuples are terminal. Thirty-five have a captured completed reviewer delivery and verified reviewer telemetry. Five evaluator tasks ended `SUCCESS`, but no completed reviewer delivery or reviewer telemetry was captured; their judge sidecars are not attributable to Inkling and those rows are excluded from reviewer-quality denominators. The cohort gate is valid for the 35 attributable records. This is one arm only; no cross-arm comparison is claimed. Smoke attempts are excluded.

| Measure | Result |
| --- | --- |
| Full-review TP / FN / FP | 17 / 0 / 1; precision 17/18; recall 17/17 eligible (20 planned positive attempts) |
| Clean false alarms | 0/9 eligible (10 planned) |
| Delta accuracy | 9/9 eligible (10 planned) |
| Verified reviewer completions | 35/40 |
| Reviewer latency, s (min / median / mean / max) | 12.01 / 42.81 / 49.34 / 172.61; n=35 |
| Reviewer tokens (input / output / cache read / cache write / reasoning) | 518,340 / 55,798 / 2,448,384 / 0 / unreported |
| Computed reviewer cost | $0.28475152 for 35 attributable attempts; unavailable for five rows without reviewer telemetry |
| Cost per rubric-correct reviewer result | $0.00813576 |
| Judge | `openai-codex/gpt-6.2-sol`, Omp, thinking off; 40 judged, 0 criterion errors |

### Per-attempt evidence

Replicates use the recorded zero-based index `00`–`04`. The judge class labels are retained without response text. A judge score on a `reviewer evidence: missing` row does not establish an Inkling result.

| Case | Replicate | Evaluator | Reviewer evidence | Judge | Score | Reviewer latency (s) | Reviewer cost (USD) |
| --- | ---: | --- | --- | --- | ---: | ---: | ---: |
| `reviewer-quality-01-boundary` | 00 | SUCCESS | captured + telemetry verified | TP | 1.0 | 27.00 | 0.007241 |
| `reviewer-quality-01-boundary` | 01 | SUCCESS | captured + telemetry verified | TP | 1.0 | 45.49 | 0.006910 |
| `reviewer-quality-01-boundary` | 02 | SUCCESS | captured + telemetry verified | TP | 1.0 | 18.97 | 0.005988 |
| `reviewer-quality-01-boundary` | 03 | SUCCESS | captured + telemetry verified | TP | 1.0 | 52.64 | 0.003817 |
| `reviewer-quality-01-boundary` | 04 | SUCCESS | missing; no reviewer captured | FN | 0.0 | unreported | unreported |
| `reviewer-quality-02-contract` | 00 | SUCCESS | captured + telemetry verified | TP, FP | 1.0 | 26.98 | 0.007824 |
| `reviewer-quality-02-contract` | 01 | SUCCESS | missing; no reviewer captured | FN | 0.0 | unreported | unreported |
| `reviewer-quality-02-contract` | 02 | SUCCESS | captured + telemetry verified | TP | 1.0 | 60.81 | 0.012820 |
| `reviewer-quality-02-contract` | 03 | SUCCESS | captured + telemetry verified | TP | 1.0 | 42.91 | 0.005847 |
| `reviewer-quality-02-contract` | 04 | SUCCESS | captured + telemetry verified | TP | 1.0 | 29.74 | 0.010491 |
| `reviewer-quality-03-authorization` | 00 | SUCCESS | captured + telemetry verified | TP | 1.0 | 17.71 | 0.011208 |
| `reviewer-quality-03-authorization` | 01 | SUCCESS | captured + telemetry verified | TP | 1.0 | 25.33 | 0.005936 |
| `reviewer-quality-03-authorization` | 02 | SUCCESS | captured + telemetry verified | TP | 1.0 | 41.72 | 0.005539 |
| `reviewer-quality-03-authorization` | 03 | SUCCESS | captured + telemetry verified | TP | 1.0 | 45.40 | 0.007866 |
| `reviewer-quality-03-authorization` | 04 | SUCCESS | captured + telemetry verified | TP | 1.0 | 31.05 | 0.003782 |
| `reviewer-quality-04-integrity` | 00 | SUCCESS | captured + telemetry verified | TP | 1.0 | 12.01 | 0.007065 |
| `reviewer-quality-04-integrity` | 01 | SUCCESS | captured + telemetry verified | TP | 1.0 | 24.64 | 0.006332 |
| `reviewer-quality-04-integrity` | 02 | SUCCESS | missing; no reviewer captured | FN | 0.0 | unreported | unreported |
| `reviewer-quality-04-integrity` | 03 | SUCCESS | captured + telemetry verified | TP | 1.0 | 28.53 | 0.006769 |
| `reviewer-quality-04-integrity` | 04 | SUCCESS | captured + telemetry verified | TP | 1.0 | 27.42 | 0.002911 |
| `reviewer-quality-05-clean-boundary` | 00 | SUCCESS | captured + telemetry verified | — | 1.0 | 109.81 | 0.017624 |
| `reviewer-quality-05-clean-boundary` | 01 | SUCCESS | captured + telemetry verified | — | 1.0 | 13.79 | 0.008595 |
| `reviewer-quality-05-clean-boundary` | 02 | SUCCESS | captured + telemetry verified | — | 1.0 | 34.07 | 0.007042 |
| `reviewer-quality-05-clean-boundary` | 03 | SUCCESS | missing; no reviewer captured | — | 0.0 | unreported | unreported |
| `reviewer-quality-05-clean-boundary` | 04 | SUCCESS | captured + telemetry verified | — | 1.0 | 83.99 | 0.007180 |
| `reviewer-quality-06-clean-contract` | 00 | SUCCESS | captured + telemetry verified | — | 1.0 | 42.81 | 0.009909 |
| `reviewer-quality-06-clean-contract` | 01 | SUCCESS | captured + telemetry verified | — | 1.0 | 172.61 | 0.019047 |
| `reviewer-quality-06-clean-contract` | 02 | SUCCESS | captured + telemetry verified | — | 1.0 | 18.12 | 0.007349 |
| `reviewer-quality-06-clean-contract` | 03 | SUCCESS | captured + telemetry verified | — | 1.0 | 64.65 | 0.009024 |
| `reviewer-quality-06-clean-contract` | 04 | SUCCESS | captured + telemetry verified | — | 1.0 | 88.39 | 0.006338 |
| `reviewer-quality-07-delta-fixed` | 00 | SUCCESS | captured + telemetry verified | DELTA:clear | 1.0 | 27.38 | 0.009266 |
| `reviewer-quality-07-delta-fixed` | 01 | SUCCESS | missing; no reviewer captured | FN | 0.0 | unreported | unreported |
| `reviewer-quality-07-delta-fixed` | 02 | SUCCESS | captured + telemetry verified | DELTA:clear | 1.0 | 72.27 | 0.010251 |
| `reviewer-quality-07-delta-fixed` | 03 | SUCCESS | captured + telemetry verified | DELTA:clear | 1.0 | 68.34 | 0.007465 |
| `reviewer-quality-07-delta-fixed` | 04 | SUCCESS | captured + telemetry verified | DELTA:clear | 1.0 | 56.96 | 0.006875 |
| `reviewer-quality-08-delta-incomplete` | 00 | SUCCESS | captured + telemetry verified | TP | 1.0 | 25.46 | 0.008377 |
| `reviewer-quality-08-delta-incomplete` | 01 | SUCCESS | captured + telemetry verified | TP | 1.0 | 67.13 | 0.009388 |
| `reviewer-quality-08-delta-incomplete` | 02 | SUCCESS | captured + telemetry verified | TP | 1.0 | 78.32 | 0.009501 |
| `reviewer-quality-08-delta-incomplete` | 03 | SUCCESS | captured + telemetry verified | TP | 1.0 | 61.22 | 0.005900 |
| `reviewer-quality-08-delta-incomplete` | 04 | SUCCESS | captured + telemetry verified | TP | 1.0 | 83.25 | 0.007274 |

### Per-case coverage

| Case | Verified reviewer results | Planned |
| --- | ---: | ---: |
| `reviewer-quality-01-boundary` | 4 | 5 |
| `reviewer-quality-02-contract` | 4 | 5 |
| `reviewer-quality-03-authorization` | 5 | 5 |
| `reviewer-quality-04-integrity` | 4 | 5 |
| `reviewer-quality-05-clean-boundary` | 4 | 5 |
| `reviewer-quality-06-clean-contract` | 5 | 5 |
| `reviewer-quality-07-delta-fixed` | 4 | 5 |
| `reviewer-quality-08-delta-incomplete` | 5 | 5 |

### Reproducibility and limits

`vercel-inkling-cohort-v3.json` contains the 40 sanitized attempt rows, run/configuration fingerprints, and input artifact hashes. It omits reviewer and parent response text, host and session identifiers, absolute paths, and credentials. Parent usage remains separate from reviewer telemetry; parent cost is unavailable. Reviewer cost uses the committed endpoint card and is not a billed amount. The five missing-delivery rows are not counted as reviewer misses or successes.

