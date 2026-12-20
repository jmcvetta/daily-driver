# Antigravity CLI routes — review-cycle

Use `invoke_subagent` with `TypeName: self` for an independent reviewer. Include the appropriate existing `agents/<role>.md` contract in the prompt, the base, head, relevant review history and the requested full review or bounded fix-delta scope. Include the shared brief and record checklist from `review-record.md` in the brief for both scopes, and record the reported method, model, configured reasoning depth, and any other actual depth controls in the durable result, with configured and observed values distinct and `unreported` when unavailable. If the native surface does not report coverage details, state that limitation rather than inventing assessed or dismissed lists. Do not register Omp agents or invent a native Codex review surface. When the subagent's dispatch grants `gh`, require it to post its own review, with line-specific findings inline, before it returns; when it cannot, record the returned findings and state that limitation rather than presenting an implementor summary as the reviewer's review. Record findings and dispositions on the PR. Read checks and statuses with `gh api /repos/{owner}/{repo}/commits/{sha}/check-runs` and `gh api /repos/{owner}/{repo}/commits/{sha}/status`; paginate review and thread reads. Use GraphQL reviewThreads for thread IDs, and its resolveReviewThread mutation to resolve; reply through the comment replies endpoint. Publish reviews or comments with `gh api` or `gh pr comment --body-file <path>` and provenance.

Use Antigravity's native `schedule` tool for a wake-up when checks remain pending. A schedule is conversation-scoped, not durable beyond the conversation; report unfinished work if continuation cannot be observed. Never replace a wake with sleep or claim CI passed without evidence.

After a successful cycle, apply the shared
[`readiness gate`](readiness.md). In an undertaking, complete its whole-head
and issue-acceptance checks and publish or find the first-readiness report
before the transition; direct review has no issue claim or report requirement.
Read current PR state and head immediately before the write. If the PR is open
and draft and the gate holds, run `gh pr ready <number>`. Do not write for an
already-ready PR. Report a failed write and revalidate before retrying. This
does not merge the PR.

For every direct body-bearing GitHub write, apply the observed Antigravity provenance in [`provenance`](../../provenance/references/antigravity.md).
