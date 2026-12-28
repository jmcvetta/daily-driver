# Omp routes — pr

`SKILL.md` names each operation in words. This file names the call, for a
session running in Oh My Pi. Claude Code's routes are in
[`claude.md`](claude.md), Codex's in [`codex.md`](codex.md).

The [opt-in supervisor](../../../docs/pr-supervision.md) has a shadow ledger,
fenced active controller and verified parent-mediated Omp child recovery.
For new PR work without `DAILY_DRIVER_PR_SUPERVISOR`, use the live
Remembrancer route below. Configuration alone does not transfer existing
work. The service and journal instructions are for existing legacy owners,
not a fallback for a missing executable, denied read or lost session.

Live PR responsibilities
------------------------

Use the installed `rmb` provisioned by the documented Omp setup entry point,
or an absolute `DAILY_DRIVER_RMB` override, with the GitHub API token in
`RMB_GITHUB_TOKEN`, `GH_TOKEN` or `GITHUB_TOKEN`. For an enterprise host
set `RMB_GITHUB_ENDPOINT` to the matching API root. Do not put credentials in
the request.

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

Supply known required workflows on `ci`, `landing`, and standalone review
registration as `required_workflows:["build","integration"]` alongside
`responsibility`, using the actual workflow names or file stems. Inspect
the saved list; registration does not replace a prior inventory. Missing
required results are unknown, not green.

Also register `currency` with `examine`, `review` with `wait-review` and
`landing` with `wait-merge` under the same key. Use `observe` except when
this PR's assignment explicitly authorizes keeping the branch current.
In that case use `clean-branch-update` on `currency` alone. Never infer
authority from a review, a CI check or a landing decision. Use a currency
hold to suspend updates; a landing hold does not suspend them. Rust verifies
the expected-head update, then sends an Operator Notice through the UI only.
Inspect `record.ministration` before acting on a failure. Never repeat an
unresolved request or retry because the UI was unavailable. A borrowed
review uses this run's `review`, not a standalone registration. Do not
start a detached updater, CI service, journal continuation, PR reminder
or other watcher for this work. Do not transfer a legacy or managed PR.
If coverage is unavailable, report the gap and restore the same route.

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

Opt-in active supervision
------------------------

With that configuration, every created or adopted PR, including drafts and
direct PR work, uses **one operation**:
`daily_driver_pr_supervise({url:<exact PR URL>})`. Its default `reconcile`
idempotently ensures the registration, keeps the recorded owner, task, hold and
stop, and returns fresh evidence, actual coverage and the next unmet action.
`daily_driver_gh_write` runs the same registration after a PR create or edit;
if that registration fails, it still reports the completed write and its URL.
Retry only the registration through this operation; never repeat the write.
Pass `worktree` only for initial adoption. Another session's call only
observes; it never takes over.

Read `coverage` literally: `managed-active`, a verified legacy route, or a
concrete `gap`. Configuration, a database or a successful write is not
coverage. Until an operator records an authorized handoff
(`scripts/pr-active-supervisor.py authorize-handoff`), keep existing
maintenance and its one owner continuation. The recorded owner's next
`reconcile` then performs that handoff: it refuses on an incomplete inventory
and reports the gap. An authorized lifecycle manager must run the loaded
plugin's `scripts/pr-active-supervisor.py --database <private absolute path> run`.
Do not install a live watch or mutate a real PR merely as integration proof.
Bind reminders that maintain this PR with `daily_driver_schedule`'s `prUrl`;
an unbound reminder naming the PR makes a handoff inventory incomplete.

Once coverage is `managed-active`, **do not run the legacy currency service,
structured PR fallback, owner reminder or independent CI watcher for this PR**.
A supervisor delivery asks for this operation first. Its fresh evidence is the
work input; do not inventory GitHub before the call or act first and call
afterward. A `fenced` or `unknown` outcome grants no work. Record progress
through the same call with a `continuation`: exactly one `nextAction` or
`waitFor: {kind: ci|feedback|human|merge, ref}`, plus `evidenceRefs` that name
an `observationId` or the `toolCallId` of a native result that establishes the
fact for this PR. Unchanged waits stay quiet; a turn that ends with unfinished
actionable work is delivered again within the same retry budget. Ready is not
terminal: supervision continues until merge, close or an explicit stop. The
agent still owns substantive fixes, review, conflict decisions and the
complete current-head readiness gate; an acceptance is not green CI,
independent review or readiness.

Use `stop` before a stop-time push and `hold`/`release` for explicit holds,
each with a nonempty `reason`. Only `control.drain: "complete"` permits a
stop-time push; release cannot clear a stop. `inspect` reads stored state
without GitHub, including a damaged record, which `stop` can still fence. On a
route change after recovery, use `rebind` with a reason. A held or unknown
owner or parent is never taken over. A rollback restores only the recorded old
maintenance and reports the old route's cold-recovery limitation.

The legacy service/continuation sections below apply only while that route
remains authoritative. Do not install their wakes alongside an active supervisor.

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

Base currency checkpoint
========================


Resolve the exact PR URL in its repository and invoke the loaded plugin's
`scripts/pr-supervisor.py currency --url <exact-PR-URL>`. It reads the actual
base ref and head. The PR's `base.sha` is pinned and is not the live branch
tip: read `branches/<URL-encoded base ref>` in the base repository before and
after the compare request. Matching live-tip SHAs bracket a stable comparison;
a valid compare against that tip proves currency or staleness. Terminal and
conflict states stop updates; unavailable, changed or inconsistent evidence
is unknown, not permission to write. Draft, blocked and unknown merge-state
labels are not ancestry evidence.

For a proven stale nonconflicting open PR, revalidate authority, PR state,
head, base ref and live branch tip, then repeat the bracketed comparison
immediately before a server-side update. Only the same head and base ref with
matching live-tip reads around a still-stale comparison permits the
expected-head update-branch request. Do not wait for CI, rebase, force-push,
or locally merge. Current-head CI remains independent and must be assessed
after any head change. A 202 is accepted, not completed: retain its head
identity and observe without replay until settled; compare again after a later
base advance.

After a head change, read check runs, commit statuses and matching workflow
runs for the resulting SHA before assessing the PR. Old-head CI is not current
evidence. Report a failed update or conflict as unfinished work.

For an open PR without a conflict, after the checkpoint start or reuse the
detached watch below, including when CI is in flight. Merged, closed, or
user-stopped PRs start no watch. A conflict waits for resolution before
restart. `undertake` retains its own gate, not a second currency watch.

The watch is a detached Omp service
===================================

Start the loaded plugin's `scripts/pr-keep-current.sh` after PR creation or
update. Resolve its absolute path from the loaded `skills/pr/SKILL.md` path,
not from an unrelated target repository. Use Bash service mode with `name`
`keep-current-<number>`. The command is
`cd <shell-quoted-absolute-task-worktree-path> && printf 'keep-current-started\n'; exec bash <absolute-script-path> <number>`
and `ready` is `{"log": "keep-current-started"}`. Use a literal path in the
leading `cd`, not a variable, subshell, or later shell-internal directory
change: Omp records that leading directory as the native service directory.
Do not use `cd --` here, even though the task-worktree route uses it for finite
Bash calls: Omp may record the session project instead of the task worktree.
If observation reports this mismatch, inspect the owned service and reconcile
its PR and authority before stopping and relaunching it with the form above.
Do not pass a `cwd` parameter. Omit `async` and `timeout`.
The marker proves launch only, not a successful update.

Read `proc://<name>` before starting. Reuse a running watch; restart an exited
one only after inspecting and fixing its reported failure. Immediately after
launch read it again. If it already exited, handle the exit as described below.
Otherwise write `detached` to `proc://<name>/mode` and read it back to confirm
`detached=true`. On mode failure or missing confirmation, kill the service
and report the failure. Never claim durability without confirmation.

Before recording the service in a watch registration or checkpoint, inspect
`omp ps list --json --dir <session-project-directory>`. Require exactly one
matching service with the registered key, the task worktree as `cwd`, the
current session as `owner`, and a nonblank state. If the directory is wrong,
reconcile the PR and authority, stop the owned service, and relaunch it using
the exact leading `cd <worktree>` form above. Repeat the inventory check before
recording it. Missing or ambiguous identity is not permission to stop another
session's service or establish a quiet wait.

The script ticks every two minutes and requests an expected-head update only
for proven stale ancestry, including while CI is in flight. It never judges CI,
reviews, or readiness. Exit 0 means merged or closed; exit 3 means a conflict
needs the owner. After resolving and pushing it, restart the watch. Thirty
consecutive failed reads exit 2. Exit 4 means no update is permitted because
checkout-local pending state is unavailable, malformed or unsafe, or, with
supervisor configuration, the registration or worktree could not be verified
or a stop, hold or epoch change fenced the watcher. Exit 5 means the
installation that launched the watch was removed or superseded by a plugin
upgrade: the watch did no currency work once its helper was gone, so restart
it from the loaded plugin and report the interval that had no watch. When the
user stops maintenance, kill `proc://<name>` and stop any separate CI watcher
through `review-cycle`'s route.

**A service exit is not a failure report by itself.** Ignore delayed exit
events for a watch already stopped by the user; do not report or restart it.
Otherwise use `gh pr view <exact-PR-URL> --json state` before classifying an
exit, even if its code is nonzero. A verified merge or close needs only the
terminal cleanup below, with no unsolicited failure or status message. Do
not restart a terminal watch. If the PR is still open or its state cannot be
verified, report an actual service failure with its diagnostics and any
coverage gap. Investigate failed reads before restarting.

Without `DAILY_DRIVER_PR_SUPERVISOR`, the expected head admitted for an update
is retained in the checkout's Git common directory under
`daily-driver-pr-currency/` and guarded by a per-PR process lock. A detach,
restart or overlapping launch observes the retained request and never repeats
the same expected-head request until a changed head, current ancestry or
terminal PR settles it. An unavailable read or a conflict on the retained head
does not settle it or authorize replay. This state is checkout-local: it does
not coordinate independent clones and cannot retroactively account for
requests made by older code. Corrupt, unreadable or unsafe state exits 4 and
permits no update.

With `DAILY_DRIVER_PR_SUPERVISOR` configured, register the PR first through
`daily_driver_pr_supervise` and use the same leading `cd` command form with
its registered task worktree as the literal path. The script then binds the
record's current shadow authority epoch and sends every update through the
supervisor store. An accepted, failed or interrupted request is retained
across restart and is never sent again until a changed head, current ancestry
or terminal PR settles it. Inspect the supervisor status; a release needs a
new launch, which still honors any retained request. Killing the service does
not prove that GitHub settled a request; use the supervision `stop` operation
before a stop-time push.

The detached service supplies mechanical updates across client exits. It does
not replace `review-cycle`'s bounded CI watcher or the owner continuation below.

The owner continuation
=======================

Before an ordinary pause, finish or handoff on an active locally owned PR
watch, reconcile every unfinished PR and borrowed-review obligation against
current evidence and the original authority, including scoped holds and
execution limits. Continue independent permitted work that has no coverage;
a blocked operation does not cover its siblings. Unknown ownership requires
reconciliation, not a competing writer. Check whether an earlier job is still
live before retrying it.

For each unfinished item, a live owner covers it only with a matching live
job or continuation and a result wake. A queued action needs an actual
delivery route for that item. A wait needs a specific event or deadline, or an
evidenced external prerequisite and its resume path. A service, saved
`nextAction`, checkpoint, handoff note or elapsed timeout alone proves
neither coverage nor permission. Bind the workflow's disposition to the
active registration and current evidence; use the observation receipt and
typed wait below where applicable. Do not retire the watch for an ordinary
disposition while runnable work is uncovered. Genuine completion, by-hand
handoff and ownership transfer retain their existing cleanup rules.

If the owner turn ends with an unresolved gap or without a disposition, the
active watch requests prompt reconciliation through its existing managed
callback and coalesced hidden wake, not a nested turn or a new owner. Prefer
pending native or user input, answer direct questions first, and recheck
coverage before delivery. One unchanged gap gets at most one extra wake;
material item or evidence changes can make it eligible again. Verified quiet
waits retain their existing cadence and thresholds. The wake requests
reconciliation only: it does not dispatch work or grant authority. Preserve
stops, cancellation, holds, transfer and newer decisions across delayed
reads and callbacks; never revive a stopped record.

For the structured route, call `daily_driver_watch({action: "observe", key})`
and reconcile its `snapshot` and exact `items` list. Submit
`daily_driver_watch({action: "disposition", key, receipt, items})` with one
assessment per returned item. Item IDs are `currency`, `review` and `landing`
for a PR owner, including borrowed review; standalone review uses `review`.
Each assessment has `item` and `kind`:

- `job`: `jobId` and `event: "job-result"` for a matching observed running
  native job and its result delivery.
- `queued`: `event: "watch"`, a future `deadline`, `evidence` of the queued
  item and `resume` action. The existing owner timer delivers by that deadline.
- `wait`: `event` is `ci`, `review`, `human`, `feedback`, `merge`, `wave`,
  `dependency`, `capacity`, `hold`, `deadline` or `external`; supply
  `evidence` and `resume`, plus a future `deadline` when applicable.
  A `deadline` event requires its timestamp; `hold` evidence must match the
  saved hold, `dependency` evidence an open `<repo>#<number>` blocker, and
  `capacity` a live observed `jobId`.
- `complete` needs `evidence`; `handoff` and `transfer` need `evidence` and
  `resume`. `uncovered` and `unknown` need only `item` and `kind`, and request
  reconciliation; unknown ownership is not permission to dispatch.

A disposition may report gaps while remaining active. Add `finish:
"complete" | "handoff" | "transfer"` for ordinary terminal cleanup only when
every exact item is terminal. Optional `wait` and `delaySeconds` retain the
existing quiet cadence. A fully covered disposition with the typed `wait`
below replaces the receipt-backed quiet checkpoint for this route. An ordinary
checkpoint updates metadata; it does not establish item coverage.

Explicit control stops, cancellation and safety stops take effect immediately,
without waiting for observation or ordinary reconciliation. A scoped hold
blocks its operation, not independent work. This contract also applies to
active Omp embark and standalone review watches; managed PR supervision keeps
its own retry owner and must not acquire a second fallback.

**Keep one structured owner continuation alongside the detached service.**
Register with `daily_driver_watch({action: "register", key: <key>,
delaySeconds: 120, state: <state>})`, using
`pr:<host>/<owner>/<repo>#<number>` with lowercase host and repository. State
uses workflow `pr`, host, repository, PR number, branch and worktree, optional
ownerIssue, nextAction and authorityRefs. New registrations may omit `holds`,
`workers`, `services` and `observations`; omitted collections are stored as
empty arrays. Supply any recorded facts in those collections. State is
reference data, not new authority. Explicit user holds persist until released.
Record service names, CI head, window and deadline, and the exact values
compared below in named observations. Keep references to original authority,
not policy dumps, private source quotes or credentials.

Use `get` for the latest state. After relevant current reads or permitted work,
`checkpoint` the updated state and effective delay; an unrelated question or
event alone is not reconciliation. Omit `state` to retain the recorded snapshot.
When replacing it, supply the complete snapshot, including `holds`, `workers`,
`services` and `observations`, and preserve all recorded facts. Registration
defaults do not apply to checkpoint replacements. Registration maintains the fallback without
rearming on each turn, and a native service result can consume a coincident
timer after reconciliation. `review-cycle` borrows this same `pr:` record,
not a second review record. A standalone review owns its own record.

When a complete read leaves no report or permitted action owed, call
`daily_driver_watch({action: "observe", key})` and reconcile its exact snapshot.
Submit a fully covered disposition with its `receipt` and
`wait: {kind: "ci" | "review" | "human" | "feedback" | "merge",
deadlines: [<UTC milliseconds>, ...]}` only while that condition remains unmet.
Include every current CI-window deadline; CI waits require at least one. The
receipt is single-use and bound to the watch revision and observation inputs.
An unavailable or changed observation requires ordinary reconciliation; a
checkpoint without a receipt clears the quiet baseline. The timer can then
advance a verified unchanged wait without delivering an agent wake. A
`feedback` wait records waiting for review feedback and uses the same quiet
path as `review`; a `merge` wait records waiting for a merge-state change and
uses the same non-CI eligibility and backoff. Both persist the supplied kind in
the quiet baseline. The kind records what the owner is waiting for; it does not
establish readiness, approve a merge or bypass reconciliation. `wave` stays
embark-only, and embark rejects `feedback` and `merge`.

For live cutover cancel the exact known legacy owner `triggerId` first with
`daily_driver_cancel_schedule`; if cancellation fails, retain that owner,
report the failure and do not register another. An unknown trigger ID is not
silently migrated. Never cancel unrelated requested reminders. If an
authoritative [opt-in active supervisor](#opt-in-active-supervision) is present, use it instead of registering a
second PR fallback.

**An unchanged look is silent and backs off.** Compare the PR's head SHA,
base currency, state, draft flag, labels, requested reviewers, check states,
review threads and comments, and service state with the exact observations
recorded at the previous look. With no change or available action, emit no
chat, toast, repeated GitHub status comment or "still watching" message, and
checkpoint at double the previous delay, capped at 1800 seconds. A changed
value, action taken, or missing comparison resets the delay to 120 seconds.
While current-head CI is pending or unregistered, retain 120 seconds. A
backed-off look can delay reporting a service conflict by up to the cap.
Meaningful progress, a changed required human contribution and whole-operation
completion may be reported concisely; always answer direct user questions.

Store waits as conditions and the next unmet action, not permanent instructions
to keep the PR draft. Completed preparation remains complete unless its
evidence is invalidated. Reconcile earlier state with current evidence and user
instructions; a satisfied condition no longer holds readiness.

If the detached service exits 3, or managed supervision delivers
`resolve_conflict`, reconcile the exact open PR under its existing owner and
check controlling restrictions first. For a legacy owner, verify the exact PR
is still open and its current base and head match the owner continuation; use
recorded service evidence and preserve all existing holds, stops, restrictions
and local-work safeguards.

Before choosing a merge route, check whether this owner and destination may
use the [opt-in conflict publisher](../../../docs/pr-supervision.md#opt-in-mechanical-conflict-publication).
When no applicable restriction bars it, call
`daily_driver_pr_conflict` with `operation: "preview"` and the exact PR URL,
without resolutions. Do not infer authorization from the policy file's
presence. If the result says the operator policy is absent, the default-off
grant is missing: name `/etc/daily-driver/pr-conflicts.json` and link the
operator setup section above. An administrator can grant this base repository,
allowed login and head repository with a root-controlled trusted Git config;
do not create or edit the policy, inspect or quote its contents, or ask the
owner to disable selective commit. Distinguish an absent policy from denied or
unverified policy access and from a present policy that does not authorize
this owner or destination. A refusal by the owner or Omp execution approval is
an owner/permission refusal, not missing opt-in; report it as observed and do
not retry the publisher through another executor. An independently permitted
local merge remains governed by the local-route paragraph below. Report the
actual refusal reason; none of these means the publisher tool failed.

The first preview inspects Git-derived conflict stages. If the inventory or
resolution is unsupported (including modify/delete, binary, relocated or
synthetic stages, or overlapping edits), that is an ineligible conflict, not
a missing opt-in or tool failure. Do not present opt-in as its remedy. A
conflict that needs a behavior choice follows the existing owner decision
route. For an eligible conflict with a valid grant, prepare exactly the
complete mechanical resolutions from those stages, then preview again with
`resolutions: [{path, text}, …]`. Inspect the complete patch, tree and ordered
parents; complete only that inspected `previewId`. After success, resume the
same managed obligation or legacy continuation and watch; review the changed
content and check CI on the returned head. Do not restart an already running
watch. A tool error must name the failed phase and observed error. If delivery
is uncertain, reconcile completion with the same preview ID; never prepare a
replacement publication or push separately.

When there is no authorized eligible publisher route, retain the existing local
merge route below only when the governing session independently permits Git to
create the merge commit. Thus an absent or inapplicable grant does not block an
independently permitted local merge; nor does a known unsupported conflict
become eligible through a grant. If no local merge route remains, hand off the
specific obstacle—missing grant, denied or unverified access, inapplicable
owner/destination policy, unsupported conflict, controlling restriction, or
actual publisher error—and its applicable next route. For a missing grant,
point to the operator setup section rather than giving a generic manual-merge
instruction. Do not use another executor or disable selective commit to escape
a restriction.

If the detached service exits 3 for a conflict, inspect its recorded output
and the local task worktree. For a plain mechanical conflict, finish the base
merge locally in that worktree; do not ask the user to commit it. Start from
the PR's actual base with a clean index. Leave unrelated unstaged work in place:
do not stage, reset, stash, restore, or commit it. Resolve only the mechanical
conflict already established by the existing policy, and stage each resolved
path explicitly with `git add -- <path>` — never use `git add .`, `git add -A`,
or `git commit -a`. Before committing, confirm no unmerged paths remain and
the index contains only the conflict resolutions. If unrelated staged work
appeared, preserve it and coordinate rather than committing or resetting it.
Once all conflict paths are resolved and staged, prepare the intended merge
message with `daily_driver_commit_message` as described by
[`provenance`](../../provenance/references/omp.md#commits). Pass the
substantive merge body as `body`, read `result.details.body`, and write a
private message file containing the merge subject, a blank line, and that
prepared body. Run `git commit --file <message-file>` to conclude the
in-progress merge, then remove the temporary file. This is the narrow exception
to Omp's selective-commit helper, which refuses commits during an in-progress
merge. Do not skip hooks or signing. Push the task branch normally, restart the
maintenance watch, and send the changed content through `review-cycle`.
A resolved merge is a content change: it still requires current-head CI and
review.

Recovering an unpublished task commit
------------------------------------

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
and report repeated movement rather than looping. Reuse the existing
maintenance owner and watch, and apply `review-cycle` and current-head CI to
the actual result.

Runtime timers stop on session shutdown; same-session resume restores journaled
deadlines, but no watch runs across shutdown. If registration or checkpoint
fails, diagnose and report the exact continuation gap; do not claim an armed
owner. Keep supervising an existing CI service where possible.

On merge or close, use the ordinary terminal disposition above and stop owned
services; completion of implementation is not terminal PR cleanup. On a user
stop, stop the matching `daily_driver_watch` record and owned services
immediately. Stop before a stop-time push. A stale wake cannot clear a hold,
do work or recover itself. Before any recovery, inspect the service, reconcile the exact
PR's current state and owner/issue identity, and check applicable user stops
and scoped holds. Use `daily_driver_watch({action: "recover", key: <prior key>})`
only for the exact same owner/issue/PR continuation whose journal records an
internal retirement cause. Recovery takes the stopped key and validated
snapshot, not caller-supplied state, cause or authority; it keeps prior
tombstones and scoped holds. An already-active exact continuation is reused.
Explicit stop, cancellation, terminal cleanup, transfer retirement, conflicting
ownership, damaged or incomplete evidence, and a legacy stopped row without
independent cause evidence cannot be recovered through this route. Do not
infer why an old actor stopped. Report the exact recovery gap, then continue
independent work permitted by the original assignment, including readiness
when its existing gate holds. Recovery does not supply CI, review or readiness
evidence and does not create new task authority.

Only a later explicitly authorized invocation may create a fresh run after an
explicit stop or cancellation. The active supervisor's authorized handoff and rollback route
remains separate and authoritative; generic recovery cannot replace it.

The catch-up look
-----------------

Check user interruptions before catch-up: answer a direct question from known
evidence before tools, and obey a stop through the workflow's stop procedure.
A stale wake after a user stop does no work.

Before resuming PR work, read `proc://keep-current-<number>` and reconcile
any service exit as described above. For ongoing PR work, run the `Base
currency checkpoint` and assess current-head CI through `review-cycle`'s
three-source read and renewable bounded wait. Reuse
these results in the ready gate in the same turn; do not start another
catch-up look merely because the next action is marking ready.

Continue from the first unmet condition, not the start of the workflow.
Retain completed acceptance and runtime evidence with its artifact, head,
configuration and other relevant inputs. Rerun it only when those inputs
change or the evidence is incomplete, failed, expired under its contract, or
contradicted. Dynamic GitHub state still needs current reads: a changed head
needs its own CI, and new checks, comments, threads or blockers need assessment.
Do not edit an accurate PR body merely to narrate a gate pass or refresh
watch state; such edits can trigger new checks.

Known-running CI retains the structured owner continuation or supervised wait;
a detached service alone is not an owner continuation. Checkpoint only after
actual reconciliation, not merely because a turn occurred.

For an undertaking, continue its review, ready gate, and milestone through
[`undertake`'s route](../../undertake/references/omp.md). A direct PR has no
undertaking claim or first readiness report to publish.
