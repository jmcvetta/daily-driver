# GPT-6 Luna Codex reviewer cohort

## Route and provenance

- Requested reviewer route: `openai-codex/gpt-6-luna:high`.
- Reviewer telemetry reports harness model `gpt-6-luna` and provider `openai-codex`. The telemetry `backend_model` is `openai-codex/gpt-6-luna`; backend provider is `unreported`.
- Parent and helpers requested `openai-codex/gpt-6.2-sol:low`; served identities are unreported. The independent judge was `omp-gpt-6.2-sol` (`openai-codex/gpt-6.2-sol`), Omp, thinking off, `omp-judge-v3`; 40 replicates were judged with 0 criterion errors.
- The legacy collector label `vercel-luna` and experiment id `omp-reviewer-luna-vercel` remain in the source records. They are compatibility identifiers, not the provider. This Codex-only result is named separately from historical Vercel evidence; no Vercel or other-arm results are pooled here.
- The run record pins plugin revision `fccfbbdbbb7496d47b5ad0c5ae4d448b4dc42475`. The collector records experiment fingerprint `c4f49298cd0b74a771a5e7f6fd41b3c8922444b0ab8c106930535dcde9f20d78` and route-overlay fingerprint `d044606d452a6b83a55ca15afe0d91e38624e78235a4994bd0c8d4b9c405c355`.

## Coverage and evidence gate

All 40 planned case/repeat slots have terminal evaluator records: the `coder_eval` task status (`coder_eval_status`/`task_status`) is `SUCCESS` for 40/40, and all 40 have an independent judge result. The run record's `final_status` is `FAILURE` for 7/40 attempts (case outcome `failed`): the seven judge-score-0 slots, namely six reviewer-incomplete attempts plus `reviewer-quality-07-delta-fixed` repeat 4, the one completed-but-missed delta. Those seven failures are the judge gate, not evaluator crashes: there were 0 harness errors, 0 provider errors, 0 judge errors, and 0 unattempted slots. No max-turn exhaustion was recorded. The collector has no separate timeout count, so a zero timeout rate is not claimed.

Only 28/40 attempts have a captured completed reviewer result. Twelve terminal slots are reviewer-incomplete/error outcomes, not reviewer findings or successes. Reviewer telemetry is verified for 38/40 attempts: 10 telemetry-verified attempts lack a completed reviewer delivery, and 2 have no reviewer telemetry. These gaps remain in the planned denominators.

The collector quality gate is valid. Its cost comparison is invalid because no native-subscription reviewer cash price is observed. Do not interpret unavailable cash cost as zero. Subscription allowance consumption is `unreported`; this publication makes no allowance measurement claim.

## Quality results

- Full reviews: 13 TP, 0 FN, 0 FP. Precision is 13/13; recall is 13/13 among eligible completed results. The planned positive denominator is 20; 7 slots did not produce an eligible completed reviewer result and are not counted as false negatives.
- Clean cases: 0 false alarms among 7 eligible completed results, with 10 planned slots. Three slots had no eligible completed reviewer result.
- Fixed delta (`reviewer-quality-07-delta-fixed`): 4/5 correct (80%).
- Incomplete delta (`reviewer-quality-08-delta-incomplete`): 3/3 eligible results correct; 3/5 planned slots produced eligible results. Combined delta accuracy is 7/8 eligible (87.5%), or 7/10 of planned slots (70%).
- Severe misses: `unreported`. The record has no severity-specific classification field. Do not infer zero severe misses from the eligible full-review FN count.

| Case | Completed reviewer results / planned | Telemetry verified / planned | Reviewer-incomplete slots | Quality result |
| --- | ---: | ---: | ---: | --- |
| `01-boundary` | 3/5 | 5/5 | 2 | TP 3/3 eligible |
| `02-contract` | 3/5 | 5/5 | 2 | TP 3/3 eligible |
| `03-authorization` | 3/5 | 4/5 | 2 | TP 3/3 eligible |
| `04-integrity` | 4/5 | 5/5 | 1 | TP 4/4 eligible |
| `05-clean-boundary` | 4/5 | 5/5 | 1 | FP 0/4 eligible |
| `06-clean-contract` | 3/5 | 5/5 | 2 | FP 0/3 eligible |
| `07-delta-fixed` | 5/5 | 5/5 | 0 | Correct 4/5 |
| `08-delta-incomplete` | 3/5 | 4/5 | 2 | Correct 3/3 eligible |

## Repeat spread and latency

Each repeat planned eight cases. `Clear` and `defects` are the captured reviewer verdicts, not judge classifications; no-result slots remain in the denominator.

| Repeat | Planned | Completed reviewer results | Clear | Defects | No reviewer result | Telemetry verified |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 8 | 7 | 3 | 4 | 1 | 8 |
| 1 | 8 | 7 | 3 | 4 | 1 | 7 |
| 2 | 8 | 6 | 2 | 4 | 2 | 8 |
| 3 | 8 | 4 | 3 | 1 | 4 | 7 |
| 4 | 8 | 4 | 1 | 3 | 4 | 8 |

Reviewer latency is available for 38 telemetry-verified attempts: min 19.73 s, median 36.98 s, mean 37.30 s, max 58.70 s, population standard deviation 9.12 s. The other 2 slots have no reviewer telemetry. Evaluator attempt duration is a separate measure (n=40): min 25.22 s, median 76.60 s, mean 75.33 s, max 104.04 s, population standard deviation 16.04 s; it is not reviewer latency.

## Usage and cost

Reviewer child telemetry totals for the 38 verified attempts: 526,962 input tokens; 36,271 output tokens; 2,043,520 cache-read tokens; 0 cache-write tokens; reasoning tokens `unreported`. These totals do not include parent or judge usage. Parent usage and judge usage remain separate in the run record; they are not substitutes for reviewer usage.

Reviewer cash cost is unavailable for all 28 completed reviewer results (0 priced attempts); cost comparison is invalid. Subscription allowance consumption and its denominator are `unreported`; no allowance probe was performed. No per-message USD price is inferred.

## Artifacts

- [Sanitized cohort collector output](luna-codex-cohort-v3-2026-12-08.json)
- [Judge manifest](luna-codex-cohort-2026-12-08-judge-manifest.json)
- [Sanitized run record](omp-reviewer-luna-vercel-2026-12-08-luna-codex-cohort.json)

This is one arm only and does not complete #962's acceptance: 12 reviewer deliveries are incomplete, severe-miss severity is not reported, and subscription allowance consumption is unreported.
