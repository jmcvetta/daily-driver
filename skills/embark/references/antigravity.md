# Antigravity CLI routes — embark

Use the shared fallback wave: dispatch each eligible child with `invoke_subagent`, `TypeName: self`, and the relevant existing `agents/<role>.md` role contract in its prompt, alongside the issue and scope. Read claims before dispatch and preserve approval boundaries. Do not register Omp model-tier agents or invent model selection. Read and comment with `gh issue view <number> --json body,comments,state` and `gh issue comment <number> --body-file <path>`; inspect PR checks, review evidence, head and threads through `review-cycle`. Merge only after the shared gate with `gh pr merge <number> --squash --match-head-commit <sha>`. Comment the outcome before `gh issue close <number> --reason completed`.

Use native `schedule` for the wave watch when needed. Its lifetime is the conversation, not a durable fleet service. Report any unobservable dispatch, wake, or child outcome rather than claiming success. Independent review uses a separate self subagent with its role contract.

For every direct body-bearing GitHub write, apply the observed Antigravity provenance in [`provenance`](../../provenance/references/antigravity.md).
