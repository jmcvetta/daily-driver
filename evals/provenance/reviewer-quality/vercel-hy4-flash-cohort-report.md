# Tencent Hy4 Flash reviewer cohort

## Route and provenance

- Reviewer: `vercel-ai-gateway/tencent/hy4-flash:high`, restricted to the Tencent upstream.
- Parent and helpers: `openai-codex/gpt-6.2-sol:low`.
- Judge: `omp-gpt-6.2-sol` (`openai-codex/gpt-6.2-sol`), using `omp-judge-v3`.
- The collector gate and cost comparison are valid. This report covers this arm only.

## Coverage

The cohort contains all 40 planned slots as terminal records: 34 verified reviewer completions and six preserved slots without a reviewer result. Those six remain non-completions, not reviewer findings, and are excluded from review-quality denominators. No source records were changed or replayed.

Full-review cases have 16 attributable graded results among 20 planned slots: 16 true positives, 0 false positives, and 0 false negatives. The rubric supplies no separate severity label, so a separate severe-miss count is unavailable. Clean-boundary cases have 0 false alarms among 8 eligible results of 10 planned slots; two slots have no reviewer result. Delta classification is correct for all 10/10 planned slots. These are arm-local results, not a cross-arm comparison.

Observed reviewer verdicts by repeat retain the planned denominator:

| Repeat | Planned | Verified reviews | Clear verdicts | Defects verdicts | No reviewer |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 8 | 8 | 3 | 5 | 0 |
| 1 | 8 | 7 | 3 | 4 | 1 |
| 2 | 8 | 6 | 3 | 3 | 2 |
| 3 | 8 | 5 | 1 | 4 | 3 |
| 4 | 8 | 8 | 3 | 5 | 0 |

`Clear` and `defects` are the recorded reviewer verdicts, not judge classifications. No-review slots remain in each repeat's denominator.

For the 34 verified reviewer completions, median reviewer latency was 26.48 s (mean 28.49 s; range 9.99–62.38 s). Recorded token usage was 855,781 input, 105,844 output, 1,326,592 cache-read, and 0 cache-write tokens; reasoning usage is unreported.

The recorded reviewer cost is $0.09362661 for 34 verified completions. The collector reports $0.0027537 per rubric-correct review. The six slots without a reviewer result do not contribute reviewer cost or quality results.

## Artifacts

- [Sanitized Hy4 collector output](vercel-hy4-flash-cohort.json)
- [Judge manifest](vercel-hy4-flash-cohort-judge-manifest.json)
- [Run record](omp-reviewer-hy4-flash-vercel-2026-12-08-vercel-hy4-flash-cohort-resume.json)

The generic run record's variant model describes the fixed Codex parent, not the Hy4 reviewer. The general `evals/RESULTS.md` renderer would therefore label the reviewer incorrectly. The record remains arm-scoped here; the renderer was run, and no generic inventory row is added.
