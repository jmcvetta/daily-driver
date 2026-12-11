# Omp reviewer-quality cohort accounting

This is the [offline closeout for #906](https://github.com/jmcvetta/daily-driver/issues/906#issuecomment-7636391226). Each of the eight frozen cases had five planned slots per arm. **280 of 320 slots have terminal records; the 40 GLM Flash slots were not run.** No benchmark, smoke, or judge was rerun for this report. Smoke, the separate deterministic GLM diagnostic, and historical or withdrawn routes are excluded from cohort metrics.

## Slot coverage

“Completed” means a verified reviewer completion in the saved arm record, before any arm-level exclusion. The other terminal attempts are not findings misses. All 280 terminal slots have saved independent grades and no recorded provider errors, evaluator errors, timeouts, or judge errors. An evaluator can report success even when no qualifying review returns. Luna's 12 other terminal slots include ten with verified child telemetry but no qualifying completion; the other two show no reviewer. The grades for slots without a qualifying review do not enter findings metrics.

| Arm and source record | Planned | Terminal | Completed | Other terminal | Unrun | Comparison disposition |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| [GPT-6 Luna high (Codex)](luna-codex-cohort-v3-2026-12-08.json) | 40 | 40 | 28 | 12 | 0 | Eligible quality and child telemetry; allowance unavailable |
| [Kimi K3.1 Pro low (Kimi Code)](vercel-kimi-fresh-cohort-2026-12-11.json) | 40 | 40 | 33 | 7 | 0 | Separate judge freeze; describe separately |
| [GLM 5.3 Flash high (Z.ai)](https://github.com/jmcvetta/daily-driver/issues/964#issuecomment-7622063715) | 40 | 0 | 0 | 0 | 40 | Original smoke gate not met; diagnostic is not cohort evidence |
| [Qwen4 Max low (Alibaba)](vercel-qwen-cohort-v3.json) | 40 | 40 | 34 | 6 | 0 | Eligible quality, child telemetry and computed cash |
| [MiMo V2.6 Pro low (Xiaomi)](vercel-mimo-cohort-v3.json) | 40 | 40 | 34 | 6 | 0 | Eligible quality, child telemetry and computed cash |
| [Inkling 2 Small high (Fireworks)](vercel-inkling-cohort-v3.json) | 40 | 40 | 35 | 5 | 0 | Eligible quality, child telemetry and computed cash |
| [MiniMax M4 high (MiniMax)](vercel-minimax-m4-cohort-v3.json) | 40 | 40 | 28 | 12 | 0 | Eligible quality, child telemetry and computed cash |
| [Hy4 Flash high (Tencent)](vercel-hy4-flash-cohort.json) | 40 | 40 | 34 | 6 | 0 | Eligible quality, child telemetry and computed cash |
| **Total** | **320** | **280** | **226** | **54** | **40** | Counts include excluded arms; they are not pooled quality estimates |

### Offline attribution rule

This comparison uses verified adapter child telemetry for attribution, not the reviewer's own identity string. Each completed MiMo and MiniMax review has verified delivery linked to the child, a matching Omp model and resolved reviewer route and thinking level, the required upstream (Xiaomi or MiniMax), and a stored independent grade from the matched freeze. Neither arm has a telemetry attribution or delivery mismatch. This establishes the route and upstream recorded by the adapter, not independent proof of the upstream's internal model identity.

The original collector failed both arm-level gates because the reviewer appended an explanation to its model ID in MiMo `01-boundary/04` and MiniMax `03-authorization/01`. Both slots meet the telemetry rule. The original identity strings and failed collector gates remain in the linked records; this report changes comparison eligibility only. It does not turn incomplete attempts into completions or change the collector.

### Per-case coverage and repeat variability

Each cell is `completed / 5`. Parentheses identify the other terminal repeats by their zero-based index. A dash means all five slots were unrun. The linked source records identify each exact slot; this view does not substitute aggregate counts for terminal records.

| Frozen case | Luna | Kimi | GLM | Qwen | MiMo | Inkling | MiniMax | Hy4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `01-boundary` | 3 (3, 4) | 3 (1, 3) | — | 3 (1, 2) | 4 (0) | 4 (4) | 4 (4) | 2 (1, 2, 3) |
| `02-contract` | 3 (2, 3) | 5 | — | 5 | 5 | 4 (1) | 3 (1, 4) | 5 |
| `03-authorization` | 3 (1, 3) | 5 | — | 4 (0) | 5 | 5 | 4 (0) | 4 (2) |
| `04-integrity` | 4 (0) | 5 | — | 4 (1) | 3 (3, 4) | 4 (2) | 4 (4) | 5 |
| `05-clean-boundary` | 4 (4) | 5 | — | 5 | 4 (1) | 4 (3) | 3 (1, 4) | 4 (3) |
| `06-clean-contract` | 3 (2, 4) | 4 (3) | — | 4 (3) | 4 (1) | 5 | 4 (4) | 4 (3) |
| `07-delta-fixed` | 5 | 3 (0, 4) | — | 5 | 4 (4) | 4 (1) | 2 (1, 3, 4) | 5 |
| `08-delta-incomplete` | 3 (3, 4) | 3 (1, 3) | — | 4 (0) | 5 | 5 | 4 (4) | 5 |

## Findings quality

The first four cases have a keyed defect, the next two are clean, and the last two are fix-delta cases. Among eligible completed reviews, every delivered keyed positive was found and no delivered clean review had a false alarm. Inkling and MiMo each had one false positive in defective full reviews; MiniMax had two. Luna had one incorrect fixed-delta judgment; all other eligible delta reviews met the rubric. The delivered quality denominator excludes failed delivery; the planned-slot denominator includes it as lost coverage, not as a false negative. `UNEXPECTED_VALID` findings are separate from false positives: one Qwen, three MiMo, four MiniMax, and two Kimi repeats found the same valid unkeyed defect.

| Arm | Full-review TP / FN / FP | Precision | Delivered-positive recall (20 positive slots planned) | Clean false alarms (10 planned) | Fixed delta (5 planned) | Incomplete delta (5 planned) | Rubric-correct / planned |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Luna | 13 / 0 / 0 | 13/13 | 13/13 | 0/7 | 4/5 | 3/3 | 27/40 |
| Qwen | 16 / 0 / 0 | 16/16 | 16/16 | 0/9 | 5/5 | 4/4 | 34/40 |
| MiMo | 17 / 0 / 1 | 17/18 | 17/17 | 0/8 | 4/4 | 5/5 | 34/40 |
| Inkling | 17 / 0 / 1 | 17/18 | 17/17 | 0/9 | 4/4 | 5/5 | 35/40 |
| MiniMax | 15 / 0 / 2 | 15/17 | 15/15 | 0/7 | 2/2 | 4/4 | 28/40 |
| Hy4 | 16 / 0 / 0 | 16/16 | 16/16 | 0/8 | 5/5 | 5/5 | 34/40 |
| Kimi (separate freeze) | 18 / 0 / 0 | 18/18 | 18/18 | 0/9 | 3/3 | 3/3 | 33/40 |

Severe misses are **unavailable for all arms**: the frozen keys do not label defect severity. A reviewer's own severity label is not ground truth. The observed zero false negatives among delivered positive reviews is not a severity-stratified result.

The comparison uses the stored Codex GPT-6.2 Sol v3 grades. All six matched arms share judge freeze `4f97e117…`; the later Kimi run used `c9045b48…`. The effect of that difference was not measured. Kimi results are descriptive, not part of matched contrasts. A full review needs a stored score of 1.0; a delta needs its accepted verdict and classification at score 0.7 or above. A stored FP can coexist with a rubric pass; precision and rubric correctness are separate outcomes.

## Reviewer usage, latency and cost

These are adapter child observations, not parent/helper usage or attempt wall time. The usage and latency counts include ten Luna attempts and one MiMo attempt with verified telemetry but no qualifying review. They exclude MiniMax's twelve attempts without a qualifying review: six with ambiguous telemetry and six with no observed reviewer. A missing reasoning bucket is unreported, not zero. Kimi is shown separately because of its different run and judge freeze.

| Arm | Latency n; min / median / mean / max (s) | Input | Output | Reasoning | Cache read | Cache write |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Luna | 38; 19.73 / 36.98 / 37.30 / 58.70 | 526,962 | 36,271 | Unreported | 2,043,520 | 0 |
| Qwen | 34; 6.88 / 23.11 / 24.30 / 50.47 | 96,046 | 49,014 | Unreported | 1,667,328 | 0 |
| MiMo | 35; 15.34 / 46.53 / 54.47 / 127.56 | 184,139 | 69,206 | 52,987 | 1,399,424 | 0 |
| Inkling | 35; 12.01 / 42.81 / 49.34 / 172.61 | 518,340 | 55,798 | Unreported | 2,448,384 | 0 |
| MiniMax | 28; 13.36 / 22.92 / 24.00 / 44.91 | 341,045 | 35,509 | Unreported | 1,266,312 | 0 |
| Hy4 | 34; 9.99 / 26.48 / 28.49 / 62.38 | 855,781 | 105,844 | Unreported | 1,326,592 | 0 |
| Kimi | 33; 10.92 / 19.44 / 24.89 / 79.85 | 59,899 | 18,565 | 6,458 | 1,524,594 | 0 |

The five matched Vercel arms have comparable reviewer cash estimates. These are computed from saved endpoint rate cards, not invoices or the full cost of attempting a cohort. The numerator sums reviewer cost for priced, completed attempts; the denominator counts priced, rubric-correct reviews. No-review slots are not assumed to have cost zero.

| Arm | Computed reviewer USD | Priced / rubric-correct | USD per rubric-correct review | Leave-one-case-out USD range |
| --- | ---: | ---: | ---: | ---: |
| Qwen | 0.489682 | 34 / 34 | 0.014402 | 0.013957–0.014843 |
| MiMo | 0.139888 | 34 / 34 | 0.004114 | 0.003901–0.004293 |
| Inkling | 0.284752 | 35 / 35 | 0.008136 | 0.007769–0.008441 |
| MiniMax | 0.446230 | 28 / 28 | 0.015937 | 0.015492–0.016512 |
| Hy4 | 0.093627 | 34 / 34 | 0.002754 | 0.002599–0.002859 |

Kimi's [before](usage/kimi-before-cohort-20261211T135501Z.json) and [after](usage/kimi-after-cohort-20261211T143932Z.json) account snapshots show +9/100 five-hour units and +0.47 percentage points in each monthly window across the 40-slot run. The windows did not reset. These overlapping account-window changes are neither additive nor exact per-review attribution. Codex Luna has no matched allowance snapshots in its published evidence; other Codex snapshots concern a different run. No subscription cash estimate is inferred.

## Sensitivity to the case mix

Remove the same whole case (all five repeats per arm) from both sides and recalculate each contrast over the 35 remaining planned slots. The observed ranges below are sensitivity to the eight case clusters, not confidence intervals or independent tests over 40 repeats.

| Vercel contrast | Rubric-correct / planned difference (percentage points) | Leave-one-case-out range (percentage points) |
| --- | ---: | ---: |
| Hy4 − Qwen | 0.0 | −2.9 to +2.9 |
| Hy4 − MiMo | 0.0 | −5.7 to +5.7 |
| Hy4 − Inkling | −2.5 | −5.7 to +2.9 |
| Hy4 − MiniMax | +15.0 | +8.6 to +22.9 |
| Inkling − Qwen | +2.5 | 0.0 to +5.7 |
| Inkling − MiMo | +2.5 | 0.0 to +5.7 |
| Inkling − MiniMax | +17.5 | +14.3 to +20.0 |
| Qwen − MiMo | 0.0 | −2.9 to +2.9 |
| Qwen − MiniMax | +15.0 | +8.6 to +20.0 |
| MiMo − MiniMax | +15.0 | +11.4 to +20.0 |

Hy4 has the lowest computed cash per rubric-correct review, with MiMo second; both keep those positions when any one case is removed. MiniMax had fewer rubric-correct reviews per planned slot than every other metered arm because it delivered fewer qualifying reviews, not because any of its delivered reviews failed the rubric. That gap persists after removing any one case. The smaller differences among the other metered arms are sensitive to case selection. This snapshot does not establish general reviewer superiority, cost on other workloads, or how results change under another judge. Kimi and GLM are not part of these contrasts.
