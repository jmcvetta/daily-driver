# Land the pull request

Use this contract only when an invoking workflow and the user's authority permit
landing. Read it and the active harness route below before taking landing reads
or merging. It does not authorize a merge, clear a draft, change readiness, or
replace `pr`'s currency watch, `review-cycle`, or an explicit hold or stop.

## Gate

The landing gate is a read, not a judgement. After the ready transition, take
these reads in order; record the head SHA with the state read. The first
condition that does not hold stops this PR's merge:

1. **The PR is not a draft.** The owning workflow clears the draft through its
   existing ready gate, never through this contract.
2. **Its merge state is `clean`.** Only `clean` is a yes. `behind`, `dirty`,
   `unstable`, and `unknown` belong to the owner or to a wait; `blocked` is an
   unresolved merge gate, not proof a person must approve. For every landing,
   read current-head CI through `review-cycle`'s checks and status routes (and
   workflow runs where supported); pending or failed checks prevent merging.
   Read review requirements and decision, threads, and explicit human
   blockers through the active harness routes. Pending CI is an external wait;
   failed checks remain owner work. Name a required human contribution only
   when evidence establishes it. An unknown cause or unavailable read is an
   unresolved gate, not an approval requirement. Keep existing continuation.
3. **No review thread is unresolved.** Use `review-cycle`'s thread read.
4. **The current head has complete review evidence.** Apply `undertake`'s
   `Review evidence` predicate without a separate author or head-coverage
   rule. Independent human or agent review must cover the relevant content,
   with durable substantive findings and dispositions. An update that leaves
   that content unchanged retains the evidence; a behavioral change needs
   relevant new review. Check CI and threads separately. Missing or stale
   evidence returns to the applicable review stage.
5. **No human action is owed.** The PR carries neither the `human` label nor
   `pr-body`'s human-action blocker.

A failed or unavailable read stops the merge, not independent permitted work.
Record material decisions or exceptions where recoverable and preserve the
invoking workflow's continuation and escalation. Never claim a merge or task
completion from a failed gate. Repeat the whole gate on a later attempt; a
ready transition or earlier CI or review read is not a substitute.

## Conditional merge

When the gate holds and landing is authorized, squash merge the recorded head
in the same turn. The repository is squash-only and the PR title is the squash
subject, load-bearing for release-please. Do not ask again for already granted
merge authority, post a summary first, end on an intention to merge later, or
use GitHub auto-merge. The direct merge must condition on the recorded head SHA;
a changed head fails closed and requires the entire gate again. A denied or
failed call is not a merge. Post a landing record only after observed success;
never manually close the issue as a substitute. Follow `pr`'s `After the merge`
for the resulting head.

## Harness routes

Use the active harness's `review-cycle` reference for checks, statuses, review
threads, reviews and conversation evidence. Read more history only when needed
to establish the review predicate for the recorded head.

- **Claude Code:** `mcp__github__pull_request_read`, method `get`, supplies
  `draft`, `mergeable_state`, `head.sha`, labels and body. For an aggregate
  review decision when available use authenticated `gh pr view <number>
  --repo <owner>/<repo> --json headRefOid,reviewDecision`; report an unavailable
  read. Merge with `mcp__github__merge_pull_request`, `merge_method: squash`,
  `expectedHeadSha: <head.sha>`.
- **Codex and Antigravity:** `gh pr view <number> --json
  isDraft,mergeStateStatus,headRefOid,labels,body` reads the state; diagnose a
  blocked gate with `gh pr view <number> --json
  headRefOid,reviewDecision,statusCheckRollup` and `review-cycle`'s routes.
  Merge with `gh pr merge <number> --squash --match-head-commit <headRefOid>`.
- **Omp:** use those same `gh pr view` state and blocked-gate reads and
  `review-cycle`'s Omp routes. For an authorized merge, use the following
  paginated source-message and provenance procedure, not GitHub's default
  squash body. Run it in the PR repository with `owner`, `repo`, `number`,
  `gatedHead`, and `gatedBody` set from the gated reads. Do not run it for a
  by-hand landing.

```js
const query = `query($owner: String!, $repo: String!, $number: Int!, $endCursor: String) {
  repository(owner: $owner, name: $repo) {
    pullRequest(number: $number) {
      commits(first: 100, after: $endCursor) {
        totalCount
        pageInfo { hasNextPage endCursor }
        nodes { commit { oid message } }
      }
    }
  }
}`;
const pages = JSON.parse(await sh`gh api graphql --paginate --slurp -f query=${query} -f owner=${owner} -f repo=${repo} -F number=${number}`);
const connections = pages.map(p => p.data.repository.pullRequest.commits);
const nodes = connections.flatMap(c => c.nodes);
if (!nodes.length || connections.some(c => c.totalCount !== nodes.length) ||
    connections.at(-1).pageInfo.hasNextPage ||
    new Set(nodes.map(n => n.commit.oid)).size !== nodes.length ||
    nodes.at(-1).commit.oid !== gatedHead) {
  throw new Error("Incomplete or changed PR commit list; repeat the gate");
}
const result = await tool.daily_driver_commit_message({
  body: gatedBody,
  sourceMessages: nodes.map(n => n.commit.message),
});
const current = JSON.parse(await sh`gh pr view ${number} --json headRefOid,body`);
if (current.headRefOid !== gatedHead || current.body !== gatedBody) {
  throw new Error("PR changed; repeat the gate and prepare again");
}
const path = (await sh`mktemp`).trim();
try {
  await Bun.write(path, result.details.body);
  await sh`gh pr merge ${number} --squash --body-file ${path} --match-head-commit ${gatedHead}`;
} finally {
  await sh`rm -- ${path}`;
}
```

The GraphQL cursor route reads all PR commit messages; the REST pull-request
commit list is limited to 250. If a verified configured Omp co-author exists,
supply it as `coAuthor` under [`provenance`](../../provenance/references/omp.md#commits);
never invent one. Fail closed on unavailable pages, GraphQL errors,
inconsistent counts, or a changed head or body. Repeat the entire gate and
preparation for a changed head, never reuse a stale body. The conditional merge
protects the remaining head race and leaves the PR-title-based squash subject
unchanged. Keep merge authorization, CI and review gates; do not use the GitHub
body-write wrapper for this commit message.
