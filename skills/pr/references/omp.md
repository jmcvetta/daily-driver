# Omp routes — pr

`SKILL.md` names each operation in words. This file names the call, for a
session running in Oh My Pi. Claude Code's routes are in
[`claude.md`](claude.md), Codex's in [`codex.md`](codex.md).

Omp pull-request responsibilities use the live Remembrancer route below.
Its registration, evidence and control state live in Rust; no standalone
supervisor, inbox or detached watcher is part of the route.

Live PR responsibilities
------------------------

Use the installed `rmb` provisioned by the documented Omp setup entry point,
or an absolute `DAILY_DRIVER_RMB` override. Direct GitHub credentials use
`RMB_GITHUB_TOKEN`, then `GH_TOKEN`, then `GITHUB_TOKEN`. For an enterprise or
custom host set `RMB_GITHUB_ENDPOINT` or `GITHUB_API_URL` to the matching API
root; custom and enterprise roots require a direct token. When all three token
variables are absent and the root is standard GitHub.com, `rmb` can use the
host’s `gh api` access read-only. Direct credentials take precedence, and a
rejected or invalid setting never falls through to another account or the
broker. Do not extract tokens, copy credentials, add a broker or scheduler, or
put credentials in the request.

Register one run `pr:<host>/<owner>/<repo>#<number>:run:<uuid>` with
`daily_driver_watch`. Use one new UUID for this work, not per session,
responsibility, review or delivery. Retain the exact key. Call once per
responsibility, with `request` a JSON **string**. For example:

```js
daily_driver_watch({action:"rmb", key, request:JSON.stringify({
  responsibility:"ci", command:{op:"register", authority:"observe",
    plan:{next:"wait-ci", due:Date.now()}}
})})
```

With an active undertaking, PR registration resolves the registered Git
worktree carrying the PR head branch. The session may remain in the primary
checkout; no session move or extra directory argument is required.
`daily_driver_gh_write` passes its explicit `cwd` into the automatic
registration after a PR create or edit. Registration fails without binding the
primary checkout when the PR head branch has no registered worktree, when the
selected worktree is the primary checkout or is not registered in the session
repository, when an explicit worktree is on a different branch, or when the
branch's push destination does not match the PR repository. Read the error's
branch and worktree before retrying.

Supply known required workflows on `ci`, `landing`, and standalone review
registration as `required_workflows:["build","integration"]` alongside
`responsibility`, using the actual workflow names or file stems. Inspect
the saved list; registration does not replace a prior inventory. Missing
required results are unknown, not green.

Also register `currency` with `examine`, `review` with `wait-review` and
`landing` with `wait-merge` under the same key, each with
`plan:{next:<action>,due:Date.now()}`. Use `observe` except when this PR's
assignment explicitly authorizes keeping the branch current.
In that case use `clean-branch-update` on `currency` alone. Never infer
authority from a review, a CI check or a landing decision. Use a currency
hold to suspend updates; a landing hold does not suspend them. Rust verifies
the expected-head update, then sends an Operator Notice through the UI only.
Delegated `gh api` access is read-only and cannot reserve or send an update.
When a branch is behind and a clean update is authorized, Rust records the
successful read, reports the read-only limitation and surfaces the branch
through the existing on-change Remembrance path. An outstanding update still
verifies and reconciles through reads. Inspect `record.ministration` before acting on a failure. Never
repeat an unresolved request or retry because the UI was unavailable. A
borrowed review uses this run's `review`, not a standalone registration. Do
not start a detached updater, CI service, journal continuation, PR reminder
or other watcher for this work. If GitHub access is missing or denied, live
examinations report `denied` with a safe GitHub-specific notice and preserve
the last success; restore access and the same route. If coverage is
unavailable, report the gap and do not replace Remembrancer.

On return or a Remembrance, inspect each responsibility with the same
request shape and `command:{op:"inspect"}`. `record.last_pr` describes
the last success, not current evidence when coverage failed. Confirm
the live head and base before acting. Apply the normal current-head review,
readiness and landing gates independently. Do not acknowledge the message.
For a change use `command:{op:"change",revision,plan}`. For a hold or
release use `{op:"hold",revision,scope}` or `{op:"release",revision,scope}`
on the affected responsibility. Use its inspected `record.revision`.
A landing hold must leave CI and currency alone. Reinspect after a stale
revision. Use `{op:"stop",revision}` to stop the whole run on instruction.
A ready PR stays active until verified merge, closure or explicit termination.
A stopped run does not restart. Omp shutdown ends all polling. On resume,
Rust reconciles overdue work once. Do not start a headless replacement.

Ordinary pre-push commits
-------------------------

An agent-authored commit made before pushing a PR branch follows the
[`provenance` Omp commit contract](../../provenance/references/omp.md#commits),
including a direct PR with no issue or undertaking. Prepare the message with
`daily_driver_commit_message` and prefer Omp's native selective commit when
its surface is available. Record `HEAD` and staged state, then check
availability before invoking it; a confirmed missing native API or the
helper's identity failure uses the documented guarded Git recovery only when
the unchanged-state check, verified Git identity, and named-path-only staging
all hold. That preference is not an unconditional selective-only rule; a
generic preference for selective commits does not stop the recovery. An
independently imposed prohibition still controls: name the commit and the
dependent push or PR as unfinished, preserve the worktree, and do not demand
an upstream fix or a new approval prompt for a permitted recovery. Resume the
authorized push and PR after the recovery. Do not restate the recovery
procedure here.

- **Checking whether a pull request already exists for the branch.**
  `gh pr view` (or `gh pr list --head <branch>`) finds it.
- **Opening a new pull request.** From the verified task worktree, call
  `daily_driver_gh_write({ args: ["pr", "create", "--draft", "--title",
  <title>, "--body-file", <absolute-path>], cwd: <absolute-task-worktree-path> })`,
  for the initial state this skill requires. `cwd` selects both relative body
  file resolution and the `gh` process directory; absolute body-file paths
  remain valid and make the source explicit.
- **Updating existing metadata.** Inspect the title and body; make no
  metadata write when both are accurate. If only the title is stale, use
  `gh pr edit <number> --title "…"`. If only the body is stale, use
  `daily_driver_gh_write({ args: ["pr", "edit", <number>, "--body-file",
  <path>] })`. If both are stale, one body-bearing wrapper call may carry
  both `--title` and `--body-file`. Keep any necessary PR label update separate.

Base currency and branch updates
================================

Use the registered `currency` responsibility to inspect and reconcile base
currency. Rust may perform only an explicitly authorized clean branch update,
bound to the expected head. A pending or uncertain request is not repeated;
inspect its ministration and reconcile current GitHub state. After any head
change, read current-head check runs, commit statuses and matching workflow
runs. Old-head CI does not apply. The normal readiness and landing gates remain
independent.

Do not create a second currency watcher or owner continuation. If Remembrancer
or its store is unavailable, report that coverage gap and continue only
independent permitted work. Do not substitute an opt-in supervisor, process,
service, journal, recurring reminder or another scheduler.

A stop-time push is allowed only after the exact run is stopped and its
in-flight effects are reconciled. Use `stop` with the inspected revision; a
pending write must be discharged or otherwise settled before pushing. Preserve
the task worktree and report any unknown or incomplete effect instead of
assuming the stop completed.

Mechanical conflict completion
-----------------------------

A conflict with the current PR base is distinct from a rejected push after a
maintenance update. Do not use
[`Recovering an unpublished task commit`](#recovering-an-unpublished-task-commit)
or its GitHub transport to resolve a conflict. Reconcile the exact open PR,
current base and head, active Remembrancer run, and all stops and scoped holds
before choosing a route.

When the conflict is eligible for the opt-in publisher and no applicable
restriction bars it, call `daily_driver_pr_conflict` with `operation:"preview"`
and the exact PR URL, without resolutions. Do not infer authorization from
configuration. Distinguish an absent grant, denied or unverified access,
inapplicable owner or destination, an unsupported conflict, and an observed
owner or execution refusal. For an eligible conflict with a valid grant,
prepare the complete mechanical resolutions from the previewed stages, preview
again with those resolutions, inspect the complete patch, tree and ordered
parents, then complete only that inspected `previewId`. On uncertain delivery,
reconcile using the same `previewId`; never publish a replacement.

A conflict that requires a behavior choice or has unsupported stages is not
eligible for mechanical publication. If no authorized publisher applies, use a
local merge only when the governing session independently permits it and the
conflict is plain and mechanical. Work in the owned task worktree from the
actual PR base with a clean index and no operation in progress. Preserve
unrelated unstaged and untracked work. Resolve only conflict paths; stage each
with `git add -- <path>`, then verify that no unmerged paths remain and the
index contains only those resolutions. If unrelated staged work appears,
preserve it and coordinate rather than committing or resetting it.

Prepare the merge message with `daily_driver_commit_message` under the
[`provenance` Omp commit contract](../../provenance/references/omp.md#commits).
Use the prepared body in a private message file and finish the in-progress
merge with `git commit --file <message-file>`, retaining hooks and signing.
Do not use `git commit -a`, broad staging, a rebase, or a force push. If no
permitted local merge remains, report the specific obstacle and applicable
route instead of choosing another executor. After a successful resolution,
reconcile the same Remembrancer run, inspect the changed content, and require
current-head three-source CI and independent review before readiness.

Recovering an unpublished task commit
-------------------------------------

A normal push can be rejected after a maintenance actor updates the remote
branch while the owner has an unpublished local commit. The server's
`expected_head_sha` fences remote writers, not the owner's local work. This
recovery is separate from a base update and applies to both maintenance routes.

Work only in the owned task worktree. Read the PR's actual head repository,
branch and base; fetch those exact refs and pin their object IDs. Establish the
last known published task tip from the owner's recorded push or actor
observation, not from a guessed merge base. If the remote tip is already an
ancestor of the local tip, skip reconciliation and follow the pre-push content
comparison below. Otherwise require the published anchor to be an ancestor of
both tips. A missing anchor, rewritten branch, changed ownership or incomplete
history is not proof of a maintenance update: preserve the work and report
the evidence gap.

Check every remote-only first-parent commit back to that anchor: it must be a
two-parent merge whose second parent is an ancestor of the freshly fetched
actual base. For each, `git merge-tree --write-tree <first-parent>
<second-parent>` must succeed, and its tree must equal the commit's tree.
Actor observations can identify the update, but a merge-shaped commit alone
does not prove a clean maintenance merge. Any extra task commit, conflict,
manual resolution, unavailable object or mismatch stops automatic recovery.

After that verification, if the local tip is an ancestor of the remote tip,
fast-forward only after the worktree and index are safe; no merge commit is
needed. For divergent tips, continue below.

Before changing the task checkout, require a clean index and no merge, rebase,
cherry-pick or other operation in progress. Preserve unrelated staged work
without resetting it; do not start a merge while it exists. Preflight the
pinned local and remote tips with `git merge-tree --write-tree`; a nonzero
status is not a clean merge. Compare the resulting tree's changed paths with
unstaged, untracked and ignored paths, including directory/file collisions.
Leave disjoint local work untouched; if any path may be overwritten, stop
without stashing, resetting, restoring or staging it.

For a clean, permitted reconciliation, prepare a merge message with
`daily_driver_commit_message` and the `provenance` route. When the governing
session permits Git to create this mechanical merge commit, use
`git merge --no-ff --no-edit --file <private-message-file> <pinned-remote-sha>`
in the task worktree, retaining hooks and signing. Ordinary work commits
still follow the provenance route's native preference and guarded missing-API
or identity recovery; its selective helper cannot complete an in-progress
merge. A higher-priority selective-only instruction is not overridden by this
route: report that restriction rather than bypassing it. Do not use a
squash, rebase, force push, broad staging, or skip hooks. A failed hook or
unexpected conflict is not success; preserve the resulting state and apply
the existing conflict and escalation rules.

### GitHub transport recovery

When the worktree is safe but local creation of a reconciliation merge commit is
not permitted or available, an owner may use GitHub as the merge executor only
when the governing session independently permits updating the PR's actual head
repository and publishing and deleting temporary refs there. This is a remote
merge, not a workaround for a prohibition on server-side merges, branch
publication, or deletion. Do not use it for conflicts or to avoid the
maintenance-only ancestry checks above.

Pin the verified local and remote task tips. In the actual PR head repository,
choose unique temporary branch names and confirm neither exists; never replace
an existing ref. Push the pinned local task tip to a temporary transport branch
and create a separate temporary base branch at the pinned remote task tip.
Call GitHub's merge-branch API (`POST /repos/{owner}/{repo}/merges`) with
the temporary base branch name as `base` and the transport branch name as
`head`, merging the transport branch into the temporary base branch. Do not call the API against the actual PR branch. A missing
permission, a failed API response, or an unavailable API route is not evidence
that a local merge is allowed: leave the PR and local task history unchanged
and report the exact gap.

Fetch the resulting temporary base branch and require its tip to equal the
API's returned merge SHA. Verify the candidate has exactly two parents in
order, remote task tip first and local task tip second, and that its tree equals
the tree from the successful preflight
`git merge-tree --write-tree <pinned-remote-sha> <pinned-local-sha>`.
Any changed input, unexpected parent, tree mismatch, conflict, or uncertain
response stops publication; do not substitute a new merge or resolve anything.

Apply the existing pre-push PR-content comparison and draft rule to that
candidate. Revalidate the real PR head and task branch against the pinned
inputs, then publish the candidate to the actual task branch with an ordinary
non-force push. If the branch moved, keep the temporary refs and repeat only
after the bounded fresh-evidence checks above; never retry a stale candidate.
Fast-forward the local task branch only from the verified published result,
after confirming the worktree and index remain safe. Delete each temporary ref
only after verifying both original tips are reachable from the published task
branch and the ref still points to the exact SHA this recovery created. If any
check or deletion is uncertain, preserve the refs and report them for recovery;
never delete another writer's ref.

Before each push, compare the current published PR content against the
content the local head would publish, using the actual PR base and freshly
fetched refs. If the content changed, return a ready PR to draft before
pushing; if the comparison or PR state is uncertain, stop rather than push.
A clean merge alone does not prove that the PR content is unchanged. Then push
normally. If the remote moves again, fetch and reassess fresh evidence and
repeat the comparison and draft check before another push; bound the attempt
and report repeated movement rather than looping. Continue the same Remembrancer run, and apply `review-cycle` and current-head
CI to the actual result.

Runtime timers stop with the Omp session. On resume, Remembrancer reconciles
overdue obligations once. If it cannot read its store or current evidence,
report the coverage gap; do not start another scheduler or detached watcher.

A merged or closed PR is terminal. Stop the exact Remembrancer run on explicit
user instruction; a stopped run does not restart. A later fresh run requires a
new explicitly authorized invocation. Completion of implementation is not
terminal PR cleanup.

Before marking an undertaking ready, continue its review, gate and milestone
through [`undertake`'s route](../../undertake/references/omp.md). A direct PR
has no undertaking claim or first-readiness report to publish.
