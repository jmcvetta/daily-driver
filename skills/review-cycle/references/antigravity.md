# Antigravity CLI routes — review-cycle

Use `invoke_subagent` with `TypeName: self` for an independent reviewer. Include the appropriate existing `agents/<role>.md` contract in the prompt, the base, head, relevant review history and the requested full review or bounded fix-delta scope. Do not register Omp agents or invent a native Codex review surface. Record findings and dispositions on the PR. Read checks and statuses with `gh api /repos/{owner}/{repo}/commits/{sha}/check-runs` and `gh api /repos/{owner}/{repo}/commits/{sha}/status`; paginate review and thread reads. Use GraphQL reviewThreads for thread IDs, and its resolveReviewThread mutation to resolve; reply through the comment replies endpoint. Publish reviews or comments with `gh api` or `gh pr comment --body-file <path>` and provenance.

Use Antigravity's native `schedule` tool for a wake-up when checks remain pending. A schedule is conversation-scoped, not durable beyond the conversation; report unfinished work if continuation cannot be observed. Never replace a wake with sleep or claim CI passed without evidence.

For every direct body-bearing GitHub write, apply the observed Antigravity provenance in [`provenance`](../../provenance/references/antigravity.md).
