# Daily Driver architecture

Daily Driver is a versioned plugin that gives coding agents a shared engineering
constitution, task-specific workflows, and harness-specific runtime integrations.
It is not a hosted application. Its runtime executes inside a user's coding-agent
environment; GitHub holds the workflow control plane, and Git worktrees hold task
changes.

This document describes the current logical architecture. C4 levels 1–3 show the
system context, containers, and the components with substantial runtime or
delivery behavior. Deployment, sequence, and state views show how those parts
operate. The linked source files and workflow skills remain authoritative for
exact behavior.

## Architectural shape

- **One shared instruction tree.** [`rules/constitution.md`](../rules/constitution.md)
  supplies standing rules. [`skills/`](../skills/) supplies workflows; each
  skill's `references/` files select harness-specific tools.
- **Thin shared-hook delivery, deep Omp integration.** Claude Code and Codex use
  Python hooks. Antigravity converts the Claude plugin and uses the compatible
  hook route. Omp loads the constitution directly and installs a JavaScript
  extension with tools, guards, routing, notifications, watches, and optional PR
  supervision.
- **Local execution, external control plane.** Agents modify dedicated local Git
  worktrees. GitHub owns issues, pull requests, reviews, checks, releases, and
  repository policy. Model providers belong to the hosting harness, not Daily
  Driver.
- **No implicit deployment or persistent service.** Installation is per harness
  environment. Optional PR supervision requires explicit owner-only SQLite
  configuration and external process lifecycle management.
- **Evidence at transition points.** Implementation, review, CI, readiness,
  release, and evaluation are separate evidence paths. A tool receipt, completed
  write, or passed local check does not by itself establish a later gate.

Support is asymmetric: Omp has required evaluation arms and live runtime checks;
Claude Code, Codex, and Antigravity are best effort. See
[Runtime integration and compatibility](harness-integration.md#support-levels).

## C4 level 1: system context

The operator supplies intent and authority. The coding-agent harness executes the
model and tools. Daily Driver supplies instructions and integration behavior; it
does not replace either one.

```mermaid
flowchart LR
  Operator["Operator<br/>Person"]
  Maintainer["Maintainer<br/>Person"]
  Harness["Coding-agent harness<br/>Omp, Claude Code, Codex, or Antigravity"]
  DD["Daily Driver<br/>Agent workflow plugin"]
  Git["Git repositories and worktrees<br/>Local source and task state"]
  GitHub["GitHub<br/>Issues, PRs, reviews, checks, releases"]
  Models["Model providers<br/>Inference and evaluation"]

  Operator -->|"Requests work; answers decisions; stops or holds work"| Harness
  Maintainer -->|"Changes source; reviews and merges; applies repository policy"| GitHub
  Harness -->|"Loads skills, rules, hooks, and extensions"| DD
  DD -->|"Delivers workflows and runtime integration"| Harness
  Harness -->|"Reads and changes task source"| Git
  Harness -->|"Reads issues and PRs; writes attributed contributions"| GitHub
  Harness -->|"Requests model inference"| Models
  DD -->|"Optionally observes PR and CI evidence"| GitHub
  GitHub -->|"Distributes versioned plugin source"| Harness
```

### Context responsibilities

| Element | Responsibility |
| --- | --- |
| Operator | Defines the task, grants or revokes authority, resolves human-only decisions, and controls stop/hold actions. |
| Maintainer | Changes Daily Driver, reviews contributions, operates releases, and manually applies the repository's OpenTofu stack. |
| Coding-agent harness | Owns the model session, tool execution, plugin loading, session persistence, and harness-native permissions. |
| Daily Driver | Owns shared workflow decisions, standing rules, harness routes, adapter-enforced policies, and supporting automation. |
| Git and GitHub | Own source state and remote workflow state respectively. Neither is replaced by plugin session state. |
| Model providers | Supply inference to the active harness or evaluation runner. Provider identity does not identify the harness. |

## C4 level 2: containers

These are logical C4 containers: installable content, executable modules, or
runnable tool groups. They are not all network services, and contributor-only
containers are not installed as part of the ordinary runtime path.

```mermaid
flowchart TB
  Harness["Coding-agent harness<br/>Runtime host"]
  Git["Git CLI and target worktrees"]
  GitHub["GitHub control plane"]
  Actions["GitHub Actions runners"]
  EvalRunner["coder-eval<br/>External evaluation runner"]
  Maintainer["Maintainer workstation"]

  subgraph DD["Daily Driver"]
    Shared["Shared instruction package<br/>Markdown: constitution, skills, routes, agents"]
    Omp["Omp runtime adapter<br/>JavaScript modules"]
    Hooks["Shared hook adapter<br/>Python processes and hooks.json"]
    Supervision["Optional PR supervision<br/>Python controllers and owner-only SQLite"]
    Delivery["Validation and release automation<br/>Make, scripts, and workflows"]
    Evals["Evaluation package<br/>Cases, experiments, adapters, judges, records"]
  end

  Harness -->|"Loads workflow and standing instructions"| Shared
  Harness -->|"Loads Omp extension"| Omp
  Harness -->|"Invokes lifecycle and pre-tool hooks"| Hooks
  Hooks -->|"Reads canonical constitution"| Shared
  Omp -->|"Uses session APIs; guards and augments tools"| Harness
  Omp -->|"Executes Git and gh operations"| Git
  Omp -->|"Reads and writes remote workflow state"| GitHub
  Omp -->|"Delegates configured supervision operations"| Supervision
  Supervision -->|"Reads fresh PR, review, and CI evidence"| GitHub
  Supervision -->|"Binds owner sessions and task worktrees"| Harness
  Supervision -->|"Verifies registered task branches"| Git
  Maintainer -->|"Runs local checks and evaluations"| Delivery
  Actions -->|"Runs selected checks and release workflows"| Delivery
  Delivery -->|"Updates versions and tags through release workflows"| GitHub
  Maintainer -->|"Applies OpenTofu repository policy"| GitHub
  Maintainer -->|"Plans and runs authorized evaluations"| Evals
  EvalRunner -->|"Loads cases and harness adapters"| Evals
  EvalRunner -->|"Launches subject and judge sessions"| Harness
  Evals -->|"Stores committed evidence and rendered results"| GitHub
```

### Runtime containers

| Container | Source | Runtime role |
| --- | --- | --- |
| Shared instruction package | [`rules/`](../rules/), [`skills/`](../skills/), [`agents/`](../agents/) | Standing rules, task workflows, progressive-disclosure references, and model-tier role contracts (also embedded as prompt contracts by Antigravity subagents). |
| Omp runtime adapter | [`extensions/daily-driver.js`](../extensions/daily-driver.js), [`extensions/`](../extensions/) | In-process Omp tools, lifecycle handlers, guards, routing, attribution, model-family prompt selection, mechanical conflict publication, notifications, watches, and supervision integration. |
| Shared hook adapter | [`hooks/hooks.json`](../hooks/hooks.json), [`hooks/`](../hooks/) | Short-lived Python hook processes for Claude Code and Codex; Antigravity uses the converted compatible route. |
| Optional PR supervision | [`scripts/pr-active-supervisor.py`](../scripts/pr-active-supervisor.py), [`scripts/pr-inbox.py`](../scripts/pr-inbox.py), [`scripts/pr-inbox-host.py`](../scripts/pr-inbox-host.py), [`extensions/pr-supervision-inbox.mjs`](../extensions/pr-supervision-inbox.mjs), [`scripts/pr-conflict-publisher.py`](../scripts/pr-conflict-publisher.py) | Explicitly configured observation, fenced owner delivery, persistence, hold/stop, transfer, recovery, and opted-in mechanical conflict publication. |

### Contributor and delivery containers

| Container | Source | Role |
| --- | --- | --- |
| Validation and release automation | [`Makefile`](../Makefile), [`scripts/`](../scripts/), [`.github/workflows/`](../.github/workflows/) | Local checks, path-selected CI, release projection, versioned releases, and component tests. |
| Evaluation package | [`evals/`](../evals/) | Behavioral cases, harness adapters, harness experiments, judging, and auditable result records. Evaluations are not CI merge gates. |
| Repository policy stack | [`infra/github/`](../infra/github/) | OpenTofu management of branch protection, required checks, labels, and repository settings. A person applies it. |

## C4 level 3: shared instruction components

The constitution has one canonical body but two delivery mechanisms. Omp also
appends model-family fragments on each `before_agent_start` event; this
Omp-only path is separate from unconditional shared-rule delivery. Skills stay
shared until a workflow needs an executable tool route; the active harness's
reference file owns that route.

```mermaid
flowchart TB
  Harness["Coding-agent harness"]
  Constitution["rules/constitution.md<br/>Canonical standing rules"]
  Catalog["skills/README.md<br/>Workflow catalog"]
  Skills["skills/*/SKILL.md<br/>Workflow decisions and boundaries"]
  Routes["skills/*/references/<br/>omp, claude, codex, antigravity routes"]
  Inject["inject-constitution.py<br/>Validate, strip frontmatter, render context"]
  Question["ask-in-chat.py<br/>Deny question widgets"]
  Title["title-gate.py<br/>Cloud title gate and small session record"]
  RuleProvider["Omp rule provider<br/>alwaysApply delivery"]
  ModelInstructions["model-instructions.mjs<br/>Per-event model-family selection"]
  ModelFragments["rules/model-families/*.md<br/>Omp-only prompt fragments"]
  Registry["hooks.json<br/>Event registration"]

  Harness -->|"Registered SessionStart and SubagentStart hooks"| Registry
  Registry --> Inject
  Inject -->|"Reads one canonical body"| Constitution
  Inject -->|"additionalContext or injectSteps"| Harness
  Harness -->|"alwaysApply rules"| RuleProvider
  RuleProvider -->|"Reads canonical body"| Constitution
  RuleProvider -->|"Injects shared standing rules"| Harness
  Harness -->|"before_agent_start: active model ID"| ModelInstructions
  ModelInstructions -->|"Appends matching Omp-only fragment"| Harness
  ModelInstructions -->|"Loads matching fragment"| ModelFragments
  Harness -->|"Matches task intent"| Catalog
  Catalog --> Skills
  Skills -->|"Loads only the active harness route"| Routes
  Routes -->|"Executes harness-native tools"| Harness
  Harness -->|"Question widget pre-tool event"| Question
  Harness -->|"Cloud issue-comment or dispatch event"| Title
```

`inject-constitution.py` reports a failed constitution load in model context, a
system message, and stderr. Claude Code uses `SessionStart` and `SubagentStart`
for constitution delivery. Codex registers both hooks in `hooks.json`, but
`SubagentStart` firing on Codex has not been observed and remains unconfirmed
(see [Harness architecture](notes/0016-three-harnesses-one-skill-tree.md)).
Antigravity has no `SubagentStart` or programmable title gate. Exact support
limits are in [Runtime integration](harness-integration.md#runtime-integration).

## C4 level 3: Omp runtime components

`extensions/daily-driver.js` is the composition root. Imported modules separate
major policies; session and repository authority remain with Omp, Git, and
GitHub. The `Watches` and `Obs` nodes implement the structured owner
continuation described under [Watches and continuation](#watches-and-continuation).

```mermaid
flowchart TB
  Pi["Omp ExtensionAPI and session manager"]
  Entry["daily-driver.js<br/>Composition root, tool guards, session tools"]
  Routing["undertaking-routing.mjs<br/>Class selection and recoverable ownership"]
  Roles["role-default-helper.mjs<br/>Model-role defaults"]
  Writes["github-write.mjs<br/>Attributed body-bearing gh writes"]
  Commits["commit-message.mjs<br/>Commit attribution text"]
  Notify["notification-policy.mjs<br/>Explicit notification policy and deduplication"]
  Watches["watch-continuation.mjs<br/>Typed watches and bounded continuation state"]
  PRTools["pr-supervisor-tools.mjs<br/>Managed supervision operation and transfer"]
  Active["pr-active-supervisor.py<br/>Managed supervision backend"]
  Inbox["pr-supervision-inbox.mjs<br/>Durable fenced owner delivery"]
  Conflict["pr-conflict-tools.mjs<br/>Mechanical conflict preview and publication"]
  Publisher["pr-conflict-publisher.py<br/>Opt-in conflict publication backend"]
  Obs["watch-observation.mjs and Python observers<br/>Read-only PR, epic, and service snapshots"]
  ModelInstructions["model-instructions.mjs<br/>Model-family prompt selection"]
  Local["Git, gh, Omp process inventory"]
  GitHub["GitHub APIs"]
  Store["Owner-only SQLite supervision store"]

  Pi -->|"Loads extension and emits lifecycle events"| Entry
  Entry --> Routing
  Entry --> Roles
  Entry --> Writes
  Entry --> Commits
  Entry --> Notify
  Entry --> Watches
  Watches -->|"rmb action: native agent and versioned JSON over stdio"| Rmb["rmb<br/>Bounded Rust process"]
  Rmb -->|"Fenced delivery tickets"| Pi
  Rmb --> Obligations["Private SQLite per obligee"]
  Rmb --> Client["Rust GitHub client"]
  Client -->|"PR status, live base, head CI and feedback"| GitHub
  Client -->|"Authorized expected-head update, then fresh ancestry checks"| GitHub
  Rmb -->|"Verified update: operator UI only"| Pi
  Client --> Projections["Private REST projections per OS user"]
  Rmb -->|"earliest actionable deadline"| Timer["One native session timer"]
  Timer -->|"expiry while connected"| Rmb
  Entry --> PRTools
  Entry --> Inbox
  Entry --> Conflict
  Entry --> ModelInstructions
  Routing -->|"Reads configured roles and session state"| Pi
  Entry -->|"Classifies tool calls and repository mutations"| Local
  Writes -->|"Adds provenance; executes without a shell"| Local
  Local -->|"Performs authorized remote write"| GitHub
  PRTools -->|"Validates owner, worktree, actors, and evidence"| Pi
  PRTools -->|"Runs active supervisor operations"| Active
  Active -->|"Persists fenced supervision state"| Store
  Inbox -->|"Binds persisted owner and admitted generation"| Pi
  Inbox -->|"Stores deliveries and receipts"| Store
  Conflict -->|"Formats attributed commit message"| Commits
  Conflict -->|"Spawns preview or complete"| Publisher
  Publisher -->|"Reads and writes authority update state when configured"| Store
  Publisher -->|"Drafts ready PR, verifies refs, and pushes commit"| Local
  Watches -->|"Schedules or resumes bounded observations"| Pi
  Watches --> Obs
  Obs -->|"Reads PR and epic evidence via Python snapshots"| GitHub
```

Important boundaries:

- The primary-checkout mutation guard is targeted accident protection, **not an
  OS sandbox**. Arbitrary programs and eval kernels are not filesystem-contained.
- `daily_driver_gh_write` attributes a completed body-bearing write. A successful
  write followed by failed supervision registration is reported as two distinct
  outcomes; the write is not repeated.
- `daily_driver_commit_message` prepares text only. It does not stage, commit,
  push, merge, or change configuration.
- `daily_driver_pr_conflict` previews or publishes mechanical conflict
  resolutions for the verified PR owner. It returns a ready PR to draft before
  pushing, stops on conflicts that need a behavior choice, and records publisher
  admission state under `~/.local/state` outside Git. It does not grant authority,
  mark ready, or land a PR. Supervision control checks apply when
  `DAILY_DRIVER_PR_SUPERVISOR` is configured.
- Reminders are process-local and disappear at session shutdown. Optional durable
  supervision uses SQLite and explicit recovery instead.
- Structured watch continuations reconcile unfinished items against an
  observation receipt before ordinary retirement. A coalesced owner wake
  requests reconciliation without granting authority or starting another
  supervisor; explicit stops remain immediate.
- Operator model, provider, effort, cancellation, and approval choices remain
  authoritative over routing defaults.

## C4 level 3: PR supervision components

Supervision is opt-in. `DAILY_DRIVER_PR_SUPERVISOR` enables the managed operation;
`DAILY_DRIVER_PR_INBOX` selects the owner-only SQLite database for the inbox
extension. The inbox extension requires `user_version = 2` and shares the
managed store's authority and delivery tables, as shown below.
`scripts/pr-inbox.py` defines those shared inbox tables and eligibility rules.
The repository does not install or enable a continuously running service.

```mermaid
flowchart LR
  Owner["Recorded Omp owner session"]
  Tool["daily_driver_pr_supervise<br/>Single public operation"]
  Active["pr-active-supervisor.py<br/>Registration, reconciliation, obligations"]
  Ledger[("SQLite store v2<br/>Authorities, obligations, owners, deliveries, fences")]
  Inbox["pr-supervision-inbox.mjs<br/>Admission, delivery, receipt, drain"]
  Host["pr-inbox-host.py<br/>Exclusive cold-recovery pass"]
  GitHub["GitHub PR, base, checks, reviews"]
  Session["Persisted Omp session and native branch"]
  ServiceManager["External service manager<br/>Optional restart ownership"]

  Owner -->|"reconcile, inspect, hold, release, stop, rebind"| Tool
  Tool --> Active
  Active <-->|"Short transactions; fenced revisions"| Ledger
  Active -->|"Bracketed fresh reads"| GitHub
  Ledger -->|"One eligible admitted generation"| Inbox
  Inbox -->|"Delivers owner work; records native evidence"| Session
  Inbox <-->|"Receipts, owner metadata, running state"| Ledger
  Host -->|"Lease check and bounded cold resume"| Session
  Host <-->|"Exclusive recovery and retries"| Ledger
  ServiceManager -->|"Owns controller restart policy"| Active
  ServiceManager -->|"Owns host restart policy"| Host
```

In managed mode the active controller also runs bounded delivery-host passes
in-process (`DeliveryHost`); a separately started `pr-inbox-host.py` is useful
when an external service manager owns cold recovery.

The shadow observer in `scripts/pr-supervisor.py` is a separate consumer mode:
it records normalized evidence and proposals in its own ledger without
activating an owner, and uses read-only GitHub API calls. Its `watch-observe`
subcommand is ledger-free: it prints one PR watch snapshot without opening a
ledger and is what Omp watch observations invoke. A receipt proves transport,
not task completion. Stop and terminal fences take precedence over later
delivery. Network reads occur outside database transactions.

## Watches and continuation

"The watch" in agent output is not one service or one file. It is the shared
colloquial name for the machinery that keeps an agent responsible for open work
while external state — CI, base branches, reviews, subagents — changes. It grew
in layers: bounded watcher Bash services (#245, #510), detached currency
services, session-journaled structured watches with coalesced hidden wakes
(#1065, #1067), and opt-in SQLite active supervision (#1038). Skills call
different layers "the watch", so agents use the same phrase when starting,
reusing, checkpointing, or stopping different mechanisms.

### What agents call "the watch"

| Name in chatter | Implementation | Job | Timer and wake owner | State and lifetime |
| --- | --- | --- | --- | --- |
| Currency watch, detached watch, `keep-current` | Omp service `keep-current-<number>` running `scripts/pr-keep-current.sh` in `detached` mode | Every 120 s by default (`KEEP_CURRENT_INTERVAL`), checks bracketed live-base ancestry and requests a server-side expected-head update-branch merge while stale. Never judges CI, reviews, or readiness, never rebases, and never force-pushes. | Shell loop owns its own ticks; no agent turn per tick | Pending expected-head requests live in Git common directory `daily-driver-pr-currency/` (or the supervisor store when configured) so restarts do not replay requests. Exit 0 = merged/closed, 2 = 30 consecutive failed reads, 3 = conflict for owner, 4 = unsafe state or fence, 5 = superseded plugin installation. Survives client exit but cannot reopen a terminated agent. |
| Bounded CI watch | Named Omp Bash service (`ci-<pr>-<short-sha>-<window>`) running `timeout ... gh pr checks --watch`, plus `gh run watch` for nonterminal runs | Observes CI inside a renewable window (15-minute default deadline). An exit — even 0, or 124 on window timeout — is a wake, never a green-CI verdict. | GNU `timeout` bounds the command; native service result, `wait`, or owner continuation wakes the agent | Named service in `persist` mode (never `detached` on this route). Verdict always re-reads check runs, commit statuses, and workflow runs for the exact head SHA. |
| Structured owner watch, backstop, owner continuation | `daily_driver_watch` tool registered by `watch-continuation.mjs` with `watch-observation.mjs` | Tracks open obligations and typed waits for a `pr`, `review-cycle`, or `embark` key and requires reconciliation before an owner pauses or finishes. Observes and nudges; never does the substantive work itself. | One coalesced Omp-managed timer per session plus hidden agent-attributed wake messages (`triggerTurn: true`) | Records appended to Omp session journal (`daily-driver-watch` custom entries). Timers stop at shutdown; same-session resume restores journaled deadlines, but nothing polls across shutdown. |
| Active supervision delivery | `daily_driver_pr_supervise`, `pr-active-supervisor.py`, inbox/host, SQLite store v2 | Fenced durable owner work, retries, hold/stop, handoff, and cold recovery. | External supervisor process (`run`) on a 120 s reconciliation loop and Omp inbox delivery | Durable owner-only SQLite outside Git. When PR coverage is `managed-active`, it replaces the currency watch, structured `pr:` fallback, owner reminder, and independent CI watcher; `daily_driver_watch` checks supervisor ownership via `watchOwnership` before acting as fallback. |

Related machinery that is not itself a structured watch: `daily_driver_schedule`
reminders (one-shot `ctx.setTimeout` triggers delivering user-attributed custom
messages, cleared at shutdown) and native Omp async jobs or services
(`proc://<id>`, `wait`, auto-delivered results). Embark's "watch the wave" is a
procedure combining subagent job monitoring, bounded CI watches on child PRs,
and one `daily_driver_watch` `embark:` backstop (`delaySeconds: 600` default
route, `wave` quiet condition) to catch dropped events or stalled workers.

### Legacy Remembrancer handoff

The native migration interface is separate from registration. It does not run
at startup or accept tool arguments. Omp supplies the original verified binding,
journal history, Git common directory and any configured supervisor database.
Rust inspects the sources without changing them. Preparation reserves the
subject in private SQLite without scheduling work. Keep the receipt: after a
restart, inspect the reservation and compare revisions before continuing.

Activation requires the exclusive native lease, durable retirement of legacy
actors, drained services, an empty queue and positive proof of turn termination.
An idle session alone proves none of these. A changed snapshot needs a fresh
comparison with the reserved receipt. Stops remain terminal. Uncertain requests,
unknown controls and delivery attempts without a corresponding Remembrance
require reconciliation, not a new registration. Do not repeat an expected-head
write or clear a spent budget to recover coverage. Publication commits the
reservation, responsibilities and stop or request fences together. The normal
scheduler uses fresh evidence before any action.

`python3 scripts/probe-rmb.py --migration` exercises the native boundary with
a disposable journal, local provider and loopback GitHub endpoint.

### Live Remembrancer scheduling

The Omp extension starts one non-blocking, load-scoped check for the managed
Remembrancer executable before journal readiness. Only an absent managed path
builds: a broken symlink, non-regular or non-executable entry and an explicit
`DAILY_DRIVER_RMB` override never trigger a build or a replacement. The plugin
runs locked `cargo install` from its own packaged `rmb/` crate (never the consumer
project or its Cargo configuration) into a private staging directory under the
managed bin directory, with a private Cargo target cache outside the crate, and
publishes only a validated executable by hard link without replacing a concurrent
winner. Staging is always removed. Active sessions await the shared result before
any Rust exchange; cancellation and session changes cancel the waiter, not the
installation. An unavailable result is reported once per load from a live context,
disables Remembrancer for that load without a fallback scheduler, and a later
plugin load can try again.

New PR and standalone review work uses `daily_driver_watch` action `rmb`.
Existing legacy and supervised work stays on its original route. Rust
refuses a competing run for the same PR and checks for existing native
journal watches and tagged PR reminders. Do not register both routes.
The legacy observations and CI services above do not run for this work.

One Rust pass shares GitHub reads, not decisions. The PR owner has separate
currency, CI, review and landing records. A standalone review checks CI
and feedback together. The live driver compares the exact head with the
live base and verifies both again after remote reads. CI checks all three
inventories; the record stores the assessment and a digest of review facts,
not discussion text. A ready PR remains open. Verified closure or merge
ends maintenance unless a prior request still needs reconciliation.
Inspection shows `last_pr` as of `last_success`; a later gap is not a fresh
result. A landing hold cannot suppress a CI failure.

Build with `cargo build --locked --manifest-path rmb/Cargo.toml`. Run
`python3 scripts/probe-rmb.py --pr` for recovery, `--notice` for UI isolation
through compaction and branching, and `--ministration` for controlled updates
and interruption. Each uses a disposable Omp home and loopback endpoints.
`DAILY_DRIVER_RMB=<built-rmb> python3 scripts/probe_rmb_epic.py` exercises
epic child coverage, native worker capacity and absence, holds, blocker
closure, unknown inspection and combined epic+PR timer recovery on one
live timer in a disposable Omp home.

Only explicit `clean-branch-update` authority on PR currency permits a
same-repository branch update. Rust commits the expected head, source,
target and examined tip with a per-PR exclusion in private SQLite before
sending one PUT. A stopped or disconnected request retains its exclusion
until resolved. A rejection allows at most three submissions in all.
Acceptance or uncertainty permits up to five fresh verification passes,
not a second write. Both budgets survive restart and use increasing delays.
A verified head must contain both original commits. It invalidates prior CI
and review conclusions, even when the next read fails. A later base advance
is a separate gap.

Only a verified transition returns an Operator Notice for native Omp
`ui.notify`. The UI result is inspection evidence, not a delivery ticket;
loss or failure does not cause replay. Conflicts and exhausted budgets
use the separate Remembrance route.

Epic coverage uses one `Scope::Epic` obligation on `embark:...:run:<uuid>`
plus one durable `Scope::Child` row per open child in the same run group.
Rust reads current GitHub membership, parents and issue states, and batches
`blockedBy` and `closedByPullRequestsReferences` with per-subject pagination
and failure isolation. A due epic selects its unheld child rows into the
same Considerance, which shares one snapshot of batched facts per full run
identity. Native job facts for trigger Considerances use the same two-pass
`native_sources` continuation (`routed` storage check runs on every pass).
Rust binds worker jobs to children (`assign`), matches only exact native job
IDs, and requires complete open blockers, complete closing PRs and labels,
known non-ambiguous worker state and free native `availableSlots` capacity
and unheld scopes before Intoning the coordinator, formatting one Remembrance
naming the uncovered child numbers. Notice identity is tracked per child
on the epic record and committed only after `BeginDelivery` admission:
already-intoned unresolved subsets stay quiet when a sibling turns unknown or
held, pending/interrupt retries keep their own notice identity and budget, and
only verified-resolved children are pruned individually. Incremental notices
carry only newly uncovered target children (`targets`) so recurrence text names
only the newly uncovered child and never re-sends an unresolved sibling. Worker
bindings come solely from durable `assign` (exact native job IDs). `found: false`
bound jobs, null capacity, unknown blockers/PRs/labels and ambiguous shared
bindings stay `Unknown` and never advance `last_success`;
malformed unrelated rows stay isolated from complete siblings. Closed or
removed child rows are retired (`discharged`) on verified membership and
excluded from selection and timers. Epic completion and discharge require
verified non-empty coordinated outcome evidence (including an explicit
completed epic `state_reason`), never an empty child list. Once Remembrancer
owns an epic, legacy `embark:` watch registration, observation, checkpoint,
disposition and legacy timers are fenced; legacy retirement runs only on
ownership-changing RMB registration, never on read-only inspection.

Omp forwards a session resume, a native result or the expiry of one managed
timer to `rmb`. A successful change to an obligation also refreshes the timer.
An empty or entirely held set needs no timer. Navigation cancels the timer
and the current bounded process. On Linux, the kernel also terminates `rmb`
if the spawning Omp process dies. Nothing launches a session to catch up.

`obligations::schedule` selects due responsibilities from private local state.
It serializes passes per agent but leaves SQLite free for control changes
during external work. Consumers supply facts and decide separately for each
responsibility. Rust commits the evidence, event sequence and next deadline
against the same revision. It rechecks pending effects on resume rather than
replaying elapsed intervals. A missing fact source produces an incomplete
examination, bounded retry and one coverage warning until recovery, not a
successful check. There is no independent wake or fallback scheduler in Omp.

**Remembrance delivery.** A Rust consumer identifies a matter with a stable
UUID. Before sending, Rust commits the running attempt and excludes other
delivery turns for that lineage, including on a fork. The bound Omp extension
reports pending input and native session ownership. Rust checks the revision
and controls again before it returns the text. The extension uses a native
follow-up and correlates its callbacks outside the text. It does not start
another session. A queued message is not conversation admission.

On resume, Rust reconciles admission and terminal observations from the
native journal with the exact running revision. It can withdraw an unsent
reservation, but it cannot withdraw a copy that may already be in Omp.
If the provider context excludes a queued copy, Omp reports that refusal.
A matter deferred behind pending input or another turn is examined again
when the turn ends, without spending an attempt.

Inspection distinguishes the queue reservation, conversation admission,
terminal outcome and independent action evidence. A normal turn needs no
reply and leaves the obligation active. Without confirmed termination,
delivery stays fenced across restarts. After refusal or interruption, the
same matter requires fresh evidence and no unresolved request. The next
Considerance waits at least 5, 10, 20 or 40 seconds respectively before a
retry. Five attempts exhaust the budget. A stop prevents new sends but
retains the outcome of a turn already in progress.

### Structured owner continuation (`daily_driver_watch`)

`daily_driver_watch` is a Daily Driver extension tool, not a separate native Omp
watch API. It accepts seven journal actions: `register`, `get`, `checkpoint`, `observe`,
`disposition`, `stop`, and `recover`. Its parameters are `action`, `key`, and
optional `delaySeconds`, `state`, `receipt`, `wait`, `items`, and `finish`.

The separate `rmb` action uses an explicit `:run:<uuid>` key and a JSON
`request` string, for example
`{"responsibility":"ci","command":{"op":"inspect"}}`. The Omp setup entry
point in [Bootstrapping a repository](bootstrapping-a-repository.md#omp)
installs and upgrades the matching executable at `~/.cargo/bin/rmb`; an
absolute `DAILY_DRIVER_RMB` override is verified and left untouched.
`extensions/rmb.mjs` binds each
version 1 request to the native role, agent, parent and original journal
entries. A native fork retains that lineage; an unrelated session with the
same display name does not. Session IDs only guard the live call.

Rust stores each lineage separately under `$XDG_STATE_HOME/daily-driver/rmb`
(default `~/.local/state/daily-driver/rmb`). `register` needs `authority`
and a `plan` (`next`, `due` in Unix milliseconds). `change`, `hold`, `release`,
`stop` and `discharge` require the current record revision. Holds name a
scope; release requires fresh evidence before resuming that scope. Stop
fences the whole run. Inspection opens existing state read-only. No journal
watch is imported, scheduled or cancelled by this action.

**GitHub reads in the Rust library.** A Considerance shares identical
in-flight questions and successful answers. A required second observation
starts a new request. Submission and resolution of a write each invalidate
earlier reads. While the outcome is unknown, each verification goes to
GitHub. `Reads::read_batch` collects due subject connection reads without
waiting for more obligations, removes duplicates and groups compatible
windows by host, identity, scope, connection and page shape into bounded
aliased GraphQL queries. Equivalent batch subjects share in-flight work and
reusable answers inside the same Considerance and write generation (never
persisted), while `fresh_batch` and write fences force new observations.
Each subject paginates independently and keeps only complete answers,
attributable errors fail only their subject, and unattributable failures or
write fences leave affected answers unknown. These rules are independent of
the obligation commands above.

**Eight Examinations in Rust.** `{"examine":{"subjects":[...]}}` in the same
`rmb` watch action runs the closed `rmb::examination` dispatcher: PR status,
branch currency, CI status, PR feedback, issue status, epic graph, worker
status and service status. Each subject returns typed facts with revision
coverage or distinguishes a failed read from insufficient evidence without
advancing last success. When native inventories are needed, Rust returns
`native_sources` first; the adapter collects owner-checked native job rows
(plus native numeric `availableSlots` only when Omp exposes it) and raw
`omp ps list --json` facts and forwards them on a second pass. JavaScript
neither selects variants nor classifies evidence. Epic graph evidence retains
historical closing PRs separately from current pull request resolution.

`github-cache/` under the state directory holds only bounded REST
projections, keyed by request and access context. Each page needs its own
GitHub validation. GraphQL answers stay in memory. Removing the cache costs
fresh reads, not obligations or pending updates.

Keys have the form `<workflow>:<host>/<owner>/<repo>#<number>` (lowercase host and
repository, optional `:run:<uuid>`) with `workflow` one of `pr`, `review-cycle`,
or `embark`. Item IDs depend on workflow:

- `pr`: `currency`, `review`, and `landing`.
- Standalone `review-cycle`: `review`. A review inside a PR owner borrows the
  existing `pr:` key instead of opening a second watch.
- `embark`: `epic` plus one item per open child issue.

`state` holds workflow identity, `nextAction`, `authorityRefs`, user `holds`,
`workers`, `services`, and named `observations`. New `register` calls default
omitted collections to empty arrays; a replacement `checkpoint` must supply the
complete snapshot. Saving state or checkpointing it proves neither coverage nor
new authority.

The watch extension keeps a session-local read index in memory. Proven appends
advance it from new rows; a changed or uncertain ancestry is replayed from the
journal. Stop tombstones and revision high-water marks apply across the session,
but the current registration for each key follows the active branch. The
journal remains the only persisted watch state.

```mermaid
sequenceDiagram
  autonumber
  participant Agent as Owner agent
  participant Tool as daily_driver_watch
  participant J as Session journal and one timer
  participant Obs as watch-observation.mjs
  participant Ext as Python probes and GitHub

  Agent->>Tool: register key state and delaySeconds (1 to 86400)
  Tool->>J: Append daily-driver-watch entry and arm timer
  Note over Tool,J: One hidden watch-context summary is injected per model call while active watches exist

  alt Ordinary reconciliation before pause or finish
    Agent->>Tool: observe key
    Tool->>Obs: Collect bounded read-only snapshot
    Obs->>Ext: PR snapshot or epic graph plus services and jobs
    Obs-->>Tool: Snapshot and exact open item IDs
    Tool-->>Agent: Snapshot and single-use receipt
    Agent->>Tool: disposition with receipt and every item
    Tool->>J: Persist dispositions and optional quiet baseline
  end

  alt Timer check with unchanged eligible quiet wait
    Tool->>Obs: Fresh observation for regular quiet check
    Obs-->>Tool: Unchanged observation
    Tool->>J: Advance deadline without waking agent or posting chat
    Note over Tool,J: CI waits stay 120 s and embark wave stays 600 s while other PR waits double to a 1800 s cap
  else Owner turn ends with uncovered or undispositioned items
    Tool->>Agent: One coalesced hidden wake with triggerTurn
    Note over Agent,Tool: Reconciliation request only and one unchanged gap gets at most one extra prompt wake
  end

  alt Explicit stop or terminal disposition
    Agent->>Tool: stop key or disposition with terminal finish
    Tool->>J: Persist stopped state so stale wakes and callbacks are fenced
  end
```

Key mechanics and limits:

- **Journal and hidden context.** Records are revisioned `daily-driver-watch`
  custom entries in the session journal. On each model call, a `context` hook
  strips earlier `daily-driver.watch-context` and `daily-driver.watch-wake`
  messages from the outgoing messages and appends one fresh hidden
  (`display: false`) summary containing `{watches, dueKeys, reconcile}` whenever
  active records or stale wakes exist. That JSON block is model input context,
  not a chat post. Receipts and the active timer handle stay in process memory.
- **Dispositions.** Each item returned by `observe` must appear exactly once
  with one kind: `job` (matching live `jobId` and `job-result` event), `queued`
  (`watch` event, future deadline, `evidence`, `resume`), `wait` (an event from
  `ci`, `review`, `human`, `feedback`, `merge`, `wave`, `dependency`, `capacity`,
  `hold`, `deadline`, or `external`, plus `evidence` and `resume` and applicable
  deadline/job ID), `complete` (`evidence`), `handoff` or `transfer` (`evidence`
  and `resume`), or `uncovered`/`unknown` (a reconciliation gap, never
  permission to start a competing writer). A terminal `finish`
  (`complete`, `handoff`, or `transfer`) requires terminal coverage for every
  item.
- **Quiet waits and backoff.** A fully covered disposition may attach a typed
  `wait` (`ci`, `review`, `human`, `feedback`, `merge`, or embark-only `wave`)
  with UTC millisecond deadlines; `ci` requires at least one deadline. Quiet
  eligibility requires an open PR with current currency, CI `in_flight` or
  `success` with no failures, all recorded services `running`/`ready`, and
  unexpired deadlines. On a verified unchanged quiet timer check, the next
  delay stays 120 s for CI waits and 600 s for embark waves and doubles (capped
  at 1,800 s) for other PR/review waits. Any change or action resets the delay.
- **Wake priority and coalescing.** If the owner is busy or has pending native or
  user input, due records are marked pending and retried. Otherwise due
  registrations are combined into one hidden `pi.sendMessage` wake with
  `triggerTurn: true`. An unchanged reconciliation gap fingerprint gets at
  most one extra prompt wake until evidence changes. Stale wake registrations
  for stopped records are labeled stopped and authorize nothing.
- **Bounded observation.** `watch-observation.mjs` calls
  `pr-supervisor.py watch-observe` (30 s budget, ledger-free), invokes
  `watch-embark-observer.py` for epics (bounded to 64 direct children, 96
  GraphQL requests, and a 30 s graph budget), checks named services with
  `omp ps list --json` matched by worktree and session owner, and reads tracked
  jobs via `ctx.getAsyncJobSnapshot()`. The epic observer reads first pages in
  batches of up to four children between two reads of root membership. It
  paginates each child connection independently. Up to three tracked PR reads
  run at once, and a failure stops new reads and drains those already running.
  Child invocations time out at 120 s and cap output at 2,000,000 characters.
  Incomplete or changed evidence returns an error instead of becoming a
  passing observation.
- **Stop and narrow recovery.** `stop(key)` is an immediate control stop
  (`stopCause: control`) and fences delayed callbacks. Ordinary terminal
  disposition records `stopCause: disposition`. `recover(key)` takes only a
  prior `pr:` key and works only for the same session's owned PR continuation
  whose journal proves internal retirement by trusted runtime code
  (`retirePr`, `stopCause: internal-retirement`), reusing an active incarnation
  or opening a `:run:<uuid>` one. Control stops, ordinary terminal finishes,
  and damaged evidence are never recovered through `recover`.

## Workflow components

The principal workflow skills compose rather than duplicate one another:

```mermaid
flowchart LR
  Issue["issue, issue-body, issue-labels, issue-deps<br/>Ready task and graph"]
  Undertake["undertake<br/>Issue-to-result owner"]
  Worktree["task-worktree<br/>Dedicated branch and execution root"]
  Implement["Implementation and project validation"]
  PR["pr, pr-title, pr-body<br/>Draft, currency, and landing contract"]
  Review["review-cycle<br/>Stable-head review, fix-delta verification, and ready transition"]
  Gate["Shared readiness gate; undertaking adds issue checks and first report"]
  Provenance["provenance<br/>Git and GitHub attribution"]

  Issue --> Undertake
  Undertake -->|"Repository-changing work"| Worktree
  Worktree --> Implement
  Implement --> PR
  PR --> Review
  Review -->|"Findings or failed checks"| Implement
  Undertake -->|"Whole-head and issue acceptance checks; first-readiness report when applicable"| Gate
  Gate -->|"Current shared gate evidence"| Review
  Review -->|"Ready; merge only in explicit merge mode"| PR
  Undertake --> Provenance
  Review --> Provenance
```

`epic`, `specification`, `embark`, and `stand-down` coordinate larger or parallel
work without changing this per-task contract. Ordinary coding requests without an
issue or explicit invocation do not start `undertake`.

## Deployment view

There are two deployment concerns: plugin installation into an execution
environment, and repository automation on GitHub. No Daily Driver application
server exists.

```mermaid
flowchart TB
  subgraph Execution["User workstation or cloud execution environment"]
    Plugin["Harness plugin cache<br/>Versioned Daily Driver files"]
    Host["Coding-agent process<br/>Session, model, and tools"]
    Adapter["In-process extension or short-lived hooks"]
    Tools["Local Python 3.12+, Git, gh, and optional Worktrunk<br/>Omp supplies the Bun runtime for JS extensions"]
    Primary["Target repository primary checkout<br/>Preserved"]
    Task["Dedicated non-primary task worktree<br/>Feature branch and edits"]
    Journal["Harness-owned session journal"]
    Private["Owner-only private state<br/>Optional SQLite; credentials stay outside Git"]
  end

  subgraph GitHubCloud["GitHub"]
    Repo["Source repository and marketplace"]
    Control["Issues, PRs, reviews, and branch protection"]
    CI["Hosted Actions<br/>Checks and Release Projection"]
    Release["Release Please<br/>Release PR, versions, and tags"]
  end

  Models["External model providers"]
  Maintainer["Maintainer<br/>Manual OpenTofu apply"]

  Repo -->|"Install or convert plugin per environment"| Plugin
  Plugin --> Host
  Host --> Adapter
  Adapter --> Tools
  Tools --> Task
  Host --> Journal
  Adapter --> Private
  Host -->|"Inference"| Models
  Host <-->|"Task and PR operations"| Control
  Control --> CI
  Repo --> Release
  Release -->|"Publishes versioned source and tags"| Repo
  Maintainer -->|"Applies settings and required-check policy"| Control
```

Installation state and cached bytes are harness-specific. A repository-local
pointer does not install the plugin. Codex keeps registration in
`$CODEX_HOME/config.toml`; Antigravity converts the Claude plugin. Setup and
migration details are in [Bootstrapping a repository](bootstrapping-a-repository.md).

OpenTofu state for this repository is local and committed. It contains repository
configuration, not credentials. Actions secrets and the release-bot credentials
are deliberately outside that stack.

## Dynamic view: session startup and skill selection

```mermaid
sequenceDiagram
  autonumber
  actor Operator
  participant Harness as Coding-agent harness
  participant Rules as Canonical constitution
  participant Adapter as Rule provider or hook
  participant Skills as Shared skill tree
  participant Route as Active harness reference
  participant Runtime as Runtime tools and external systems

  Harness->>Adapter: Start root or subagent session
  Adapter->>Rules: Read canonical body
  Rules-->>Adapter: Standing instructions
  Adapter-->>Harness: Inject constitution or explicit load failure
  Operator->>Harness: Request a task
  Harness->>Skills: Match request to workflow contract
  Skills-->>Harness: Skill decisions and boundaries
  Harness->>Route: Read only the active harness route
  Route-->>Harness: Exact tool calls and support limits
  Harness->>Runtime: Execute with authority, guards, and evidence rules
```

A missing plugin cannot report its own absence. Verification therefore starts
outside the plugin: inspect installation, then observe the delivered rules and
skills in an actual session. Installation alone is not runtime proof.

## Dynamic view: issue to pull request

```mermaid
sequenceDiagram
  autonumber
  actor Operator
  participant Agent as Agent session
  participant GitHub as GitHub
  participant Git as Task worktree
  participant Checks as Local and remote checks
  participant Reviewer as Independent reviewer

  Operator->>Agent: Assign issue or invoke undertake
  Agent->>GitHub: Read readiness, relationships, and existing authority
  Agent->>Git: Establish or reuse dedicated non-primary worktree
  Agent->>GitHub: Record claim
  Agent->>Git: Implement and commit focused changes
  Agent->>Checks: Run applicable local validation
  Agent->>GitHub: Push branch and open or adopt attributed draft PR
  par Validation and review
    GitHub->>Checks: Run required checks on the pushed head
  and
    Agent->>Reviewer: Review the stable pushed head
  end
  loop Until findings and fix deltas are resolved
    Reviewer-->>Agent: Findings and dispositions
    Agent->>Git: Correct and verify the fix batch
    Agent->>GitHub: Push and resolve the review round
  end
  Agent->>GitHub: Apply shared readiness gate (undertaking adds issue checks)
  opt Undertaking only
    Agent->>GitHub: Publish or find first-readiness report
  end
  Agent->>GitHub: review-cycle rechecks current head and marks ready
  opt Explicit merge mode only
    Agent->>GitHub: Re-read landing gate and squash the recorded head
    GitHub->>GitHub: Close linked issue through the merged PR
  end
```

A content-changing push after readiness returns the PR to draft and requires
revalidated review evidence (a new full review or fix-delta pass for changed
behavior) and a reapplied gate. A clean base merge is the exception. Ordinary
mode stops at ready for review; only explicit merge mode reaches landing.

## State view: pull-request workflow

This is the workflow state, not merely GitHub's draft flag. CI evidence and review
evidence attach to a particular head.

```mermaid
stateDiagram-v2
  [*] --> Draft: Push branch and open or adopt draft
  Draft --> Review: Stable pushed head
  Review --> Correction: Finding, failed check, or defective fix-delta pass
  Correction --> Review: Push corrected batch and verify delta
  Review --> Gate: Findings resolved; apply readiness gate
  Gate --> Review: Evidence pending or review coverage unmet
  Gate --> Correction: Content or check gate unmet
  Gate --> Ready: Applicable gate conditions pass
  Ready --> Ready: Maintain base currency and revalidate head CI
  Ready --> Draft: Content-changing follow-up required
  Ready --> Merged: Explicit merge mode and landing gate
  Draft --> Closed: Close without merge
  Ready --> Closed: Close without merge
  Merged --> [*]
  Closed --> [*]
```

A direct `review-cycle` run has no issue claim or first-readiness report; an
undertaking requires its existing first-readiness report before the ready write
and reuses that report on a later draft round. Human-action blockers, unresolved
findings, stale or missing current-head review evidence, and pending or failed
required checks are not readiness. Supervision may retain an obligation while
the workflow waits; waiting is not completion.

## Dynamic view: validation and evaluation

CI and model evaluation are deliberately separate. CI is deterministic and
required; evaluations measure model/workflow behavior and run through authorized
evaluation sessions.

```mermaid
flowchart TB
  PR["Pull-request change"]
  Select["scripts/ci-select.mjs<br/>Maps the diff to leaf checks"]
  Checks["Checks job<br/>Selected Make targets; always reports"]
  Projection["Release Projection job<br/>Title validation and projected tags"]
  Protect["Branch protection<br/>Both required contexts and current base"]
  Merge["Protected merge to master"]

  EvalPlan["Authorized evaluation plan"]
  Preflight["Preflight and judge calibration"]
  Attempts["coder-eval attempts<br/>Subject harness and task fixtures"]
  Judge["Semantic judge and deterministic graders"]
  Record["Committed provenance records"]
  Results["Rendered results and route summaries"]

  PR --> Select --> Checks --> Protect
  PR --> Projection --> Protect --> Merge
  EvalPlan --> Preflight --> Attempts --> Judge --> Record --> Results
  Results -. "Evidence for later changes; not a CI gate" .-> EvalPlan
```

The required `Checks` job has no workflow-level path filter. Step-level selection
allows inexpensive checks to be skipped without leaving the required status
pending. Production dependency audit behavior and component-specific live checks
remain defined by [`.github/workflows/ci.yml`](../.github/workflows/ci.yml).

## Dynamic view: release and installation

```mermaid
sequenceDiagram
  autonumber
  actor Maintainer
  participant GitHub as master and pull requests
  participant CI as Required checks
  participant Release as Release Please
  participant Tags as Version files and tags
  participant User as User harness environment

  Maintainer->>GitHub: Merge a validated change to master
  GitHub->>Release: Push event
  Release->>GitHub: Open or update release PR
  Release->>Tags: Update versions and changelog in release PR
  GitHub->>CI: Validate release PR title and required contexts
  Maintainer->>GitHub: Merge release PR
  GitHub->>Release: Create exact release and tag
  Release->>Tags: Move major and minor tag aliases
  User->>GitHub: Install from marketplace in each harness environment
  GitHub-->>User: Versioned plugin source
```

`release-please-config.json` excludes documentation, evaluation, infrastructure,
and other contributor-only paths from release impact. The release PR workflow
uses a GitHub App when configured; the workflow file documents its fallback and
permission requirements.

## State and persistence

| State | Owner and location | Lifetime and architectural use |
| --- | --- | --- |
| Source and task changes | Git repositories and registered worktrees | Durable task execution state; the primary checkout stays unchanged. |
| Issues, PRs, reviews, checks | GitHub | Authoritative remote workflow and readiness evidence. |
| Session identity and transcript | Harness session manager and journal | Owner binding, native evidence references, routing, and recovery. |
| Structured owner watch records | Omp session journal (`daily-driver-watch` custom entries) plus one in-process timer | Records, holds, dispositions, and quiet baselines are journaled and rebuild on same-session resume. One-use receipts and the timer handle are process-local; timers stop at shutdown and nothing polls across shutdown. |
| Detached currency watch state | Git common directory `daily-driver-pr-currency/` (or supervisor store) | Retained expected-head update requests prevent duplicate server merges across service restarts. Local to one clone unless the supervisor store is used. |
| Reminders | Omp process | Live-session wake-ups only; cleared at shutdown. |
| Title-gate record | Hook scratchpad or temporary directory | Small per-session gate state for the supported Claude cloud route. |
| PR supervision | Owner-only SQLite database outside Git | Optional durable authority, evidence, obligation, delivery, and fencing state. |
| Evaluation runs | Ignored local run directories | Temporary attempts and raw runner output. |
| Evaluation evidence | [`evals/provenance/`](../evals/provenance/) | Committed records used to render auditable results. |
| Repository policy | [`infra/github/`](../infra/github/) and committed OpenTofu state | Manually applied GitHub settings and merge policy; no secrets. |

## Trust and safety boundaries

- **Authority is preserved across delegation and resume.** Session state does not
  grant new approval, and failures do not revoke existing approval.
- **GitHub evidence is re-read at transitions.** A stale green head, transport
  receipt, or proposed action does not establish readiness or merge authority.
- **Attribution is added at execution.** Omp body-bearing GitHub writes carry live
  model, provider, harness/version, and session provenance; commit attribution is
  prepared separately.
- **Protected data stays outside Git and artifacts.** Credentials, device codes,
  and protected instructions use owner-only files and existing authorized access.
- **Worktree guards are not containment.** Harness permissions, operator
  authority, and task isolation remain necessary.
- **Optional supervision fails closed on ambiguity.** Holds, stops, stale
  generations, moved heads, incomplete actor inventories, and unverified owner
  bindings do not authorize work.
- **Harness parity is not assumed.** Shared workflow intent does not erase missing
  events, tools, durable timers, or runtime gates on a particular harness.

## Source map

| Architecture area | Authoritative sources |
| --- | --- |
| Product and installation | [`README.md`](../README.md), [Bootstrapping](bootstrapping-a-repository.md) |
| Runtime behavior and support | [Runtime integration](harness-integration.md), [`rules/omp-runtime.md`](../rules/omp-runtime.md) |
| Workflow catalog | [`skills/README.md`](../skills/README.md), [`rules/constitution.md`](../rules/constitution.md) |
| Task lifecycle | [`skills/undertake/SKILL.md`](../skills/undertake/SKILL.md), [PR stages](../skills/undertake/references/pull-request-stages.md) |
| Review and readiness | [`skills/review-cycle/SKILL.md`](../skills/review-cycle/SKILL.md), [`skills/review-cycle/references/readiness.md`](../skills/review-cycle/references/readiness.md), [`skills/undertake/references/readiness-gate.md`](../skills/undertake/references/readiness-gate.md) |
| Omp adapter | [`extensions/daily-driver.js`](../extensions/daily-driver.js), [`extensions/`](../extensions/), [`extensions/pr-conflict-tools.mjs`](../extensions/pr-conflict-tools.mjs), [`scripts/pr-conflict-publisher.py`](../scripts/pr-conflict-publisher.py) |
| Hook adapter | [`hooks/hooks.json`](../hooks/hooks.json), [`hooks/`](../hooks/) |
| PR supervision | [PR supervision](pr-supervision.md), [`scripts/pr-active-supervisor.py`](../scripts/pr-active-supervisor.py), [`scripts/pr-inbox.py`](../scripts/pr-inbox.py), [`scripts/pr-inbox-host.py`](../scripts/pr-inbox-host.py) |
| Watches and continuation | [`extensions/watch-continuation.mjs`](../extensions/watch-continuation.mjs), [`extensions/watch-observation.mjs`](../extensions/watch-observation.mjs), [`scripts/pr-keep-current.sh`](../scripts/pr-keep-current.sh), [`scripts/watch-embark-observer.py`](../scripts/watch-embark-observer.py), [PR Omp route](../skills/pr/references/omp.md), [Watch the wave](../skills/embark/references/watch-the-wave.md) |
| Validation | [`Makefile`](../Makefile), [Quality controls](quality-controls.md), [Testing standards](testing-standards.md) |
| Evaluation | [`evals/README.md`](../evals/README.md), [`evals/ARCHIVE.md`](../evals/ARCHIVE.md) |
| CI and release | [`.github/workflows/`](../.github/workflows/), [`release-please-config.json`](../release-please-config.json) |
| Repository policy | [`infra/github/README.md`](../infra/github/README.md) |
| Design history | [`docs/notes/`](notes/) |
