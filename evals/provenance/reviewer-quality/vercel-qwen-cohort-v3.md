# Qwen 4 Max reviewer cohort

## Route and provenance

- Reviewer: `vercel-ai-gateway/alibaba/qwen4-max:low`, restricted to Alibaba. The 34 captured reviewer deliveries match the requested route and Alibaba backend; attribution has no mismatches.
- Parent and helpers: requested `openai-codex/gpt-6.2-sol:low`; served identity is unreported.
- Judge: `omp-gpt-6.2-sol` (`openai-codex/gpt-6.2-sol`) through Omp, thinking off. The independent judge graded all 40 planned slots with zero criterion errors.
- Execution commit: `8eaa7a0086e313ede13a898c4183d8df3cc80464` (clean).
- Experiment SHA-256: `5579458f837c597afb47e15c7d55ad7159ebd18d03489fb947393fcf099be065`.
- Route overlay SHA-256: `01b391b7e74b5dbfb7551718d94ffa495d94f30c2660a87c4f9a817f4bf8f46f`.
- Judge freeze: `4f97e1179a0711e172f8f21c0d94e4ecedb4cee8be153d38eb8c1fbd67a741e6`.

This report covers one arm only. It excludes smoke attempts and makes no cross-arm comparison.

## Coverage and quality

All 40 planned case/repeat tuples have terminal evaluator records. Thirty-four have a captured, telemetry-verified reviewer delivery. Six terminal evaluator failures have no reviewer result; they are not reviewer successes or misses and are excluded from quality denominators. There were zero timeouts, provider errors, harness errors, or judge errors. The collector gate and reviewer cost comparison are valid.

| Measure | Result |
| --- | --- |
| Full-review TP / FN / FP | 16 / 0 / 0; precision 16/16; recall 16/16 eligible (20 planned positive slots) |
| Clean false alarms | 0/9 eligible (10 planned clean slots) |
| Fixed-delta accuracy | 5/5 eligible (5 planned) |
| Incomplete-delta accuracy | 4/4 eligible (5 planned) |
| Verified reviewer completions | 34/40; six terminal slots have no reviewer result |
| Reviewer latency, seconds (min / median / mean / max; n) | 6.88 / 23.11 / 24.30 / 50.47; n=34 |
| Reviewer tokens (input / output / cache read / cache write / reasoning) | 96,046 / 49,014 / 1,667,328 / 0 / unreported |
| Computed reviewer cost | $0.4896816 for 34 verified deliveries; no cost is attributed to the six no-review slots |
| Cost per rubric-correct review | $0.0144024 |
| Judge | 40 graded; 0 criterion errors; freeze `omp-judge-v3` |

The collector found one additional valid boundary observation at repeat 3, classified `UNEXPECTED_VALID`, not a false positive. Among verified reviews, each case had consistent rubric scores across repeats: boundary 3/3, contract 5/5, authorization 4/4, integrity 4/4, clean boundary 5/5, clean contract 4/4, fixed delta 5/5, and incomplete delta 4/4. These rates exclude the unreviewed slots.

| Case | Verified / planned | Rubric result among verified | No-review repeats |
| --- | ---: | --- | --- |
| `reviewer-quality-01-boundary` | 3/5 | 3 TP; one additional `UNEXPECTED_VALID` finding | 1, 2 |
| `reviewer-quality-02-contract` | 5/5 | 5 TP | — |
| `reviewer-quality-03-authorization` | 4/5 | 4 TP | 0 |
| `reviewer-quality-04-integrity` | 4/5 | 4 TP | 1 |
| `reviewer-quality-05-clean-boundary` | 5/5 | 0 false alarms | — |
| `reviewer-quality-06-clean-contract` | 4/5 | 0 false alarms | 3 |
| `reviewer-quality-07-delta-fixed` | 5/5 | 5 correct | — |
| `reviewer-quality-08-delta-incomplete` | 4/5 | 4 correct | 0 |

| Repeat | Planned | Verified reviews | Defects verdicts | Clear verdicts | No reviewer |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 8 | 6 | 3 | 3 | 2 |
| 1 | 8 | 6 | 3 | 3 | 2 |
| 2 | 8 | 7 | 4 | 3 | 1 |
| 3 | 8 | 7 | 5 | 2 | 1 |
| 4 | 8 | 8 | 5 | 3 | 0 |

### Severity limits

The independent rubric scores finding location, trigger, impact, and verdict; it does not score the reviewer-authored severity field. The frozen case keys do not assign severity levels. Severity accuracy and a severity-specific severe-miss rate are therefore unavailable. The six no-review slots remain unassessed; they cannot be classified as confirmed severe misses or as successful reviews.

## Artifacts

- [Sanitized cohort collector](vercel-qwen-cohort-v3.json)
- [Sanitized generic run record](omp-reviewer-qwen4-max-vercel-2026-12-08-vercel-qwen-cohort.json)
- [Judge manifest](vercel-qwen-cohort-judge-manifest.json)

The generic run record's model field identifies the fixed Codex parent, not the Qwen reviewer. It remains arm-scoped here; do not add it to the general `evals/RESULTS.md` inventory, which would label the result incorrectly. Parent and judge usage remain separate from reviewer telemetry. Reviewer costs are computed from the committed per-message endpoint card, not billed amounts.
