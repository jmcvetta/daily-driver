# Tencent Hy4 Flash reviewer cohort

## Route and provenance

- Reviewer: `vercel-ai-gateway/tencent/hy4-flash:high`, restricted to the Tencent upstream.
- Parent and helpers: `openai-codex/gpt-6.2-sol:low`.
- Judge: `omp-gpt-6.2-sol` (`openai-codex/gpt-6.2-sol`), using `omp-judge-v3`.
- The collector gate and cost comparison are valid. This report covers this arm only.

## Coverage

The cohort contains all 40 planned slots as terminal records: 34 verified reviewer completions and six preserved slots without a reviewer result. Those six remain non-completions; they are not reviewer findings and are excluded from review-quality denominators. No source records were changed or replayed.

Among the 34 verified completions, the collector reports 16/16 true positives, 0 false positives, 0 false negatives, 0/8 eligible clean-boundary false alarms, and 10/10 correct delta classifications. The clean-boundary cohort planned ten slots; two have no reviewer result. These are arm-local results, not a cross-arm comparison.

The recorded reviewer cost is $0.09362661 for 34 verified completions. The collector reports $0.0027537 per rubric-correct review. The six slots without a reviewer result do not contribute reviewer cost or quality results.

## Artifacts

- [Sanitized Hy4 collector output](vercel-hy4-flash-cohort.json)
- [Judge manifest](vercel-hy4-flash-cohort-judge-manifest.json)
- [Run record](omp-reviewer-hy4-flash-vercel-2026-12-08-vercel-hy4-flash-cohort-resume.json)

The generic run record's variant model describes the fixed Codex parent, not the Hy4 reviewer. The general `evals/RESULTS.md` renderer would therefore label the reviewer incorrectly. The record remains arm-scoped here; the renderer was run, and no generic inventory row is added.
