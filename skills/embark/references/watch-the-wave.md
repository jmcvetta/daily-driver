# Watch the wave — detail

Read this at `Watch the wave`, before the first wake is handled, and on every
wake after it. `SKILL.md` carries the watch outline; this file is the complete
contract: completion surfaces, messaging, the landing-gate steer, the backstop
and its cadence, archiving, and the quiet-task tests.

5 — Watch the wave
------------------

**The watch uses each story's completion surface.** For a `task` or a `bug`
delivered by a pull request, read the pull request's checks, review threads, and
merge, then compare the delivered outcome with the story's `issue-body`
completion contract. For `research`, read the evidenced answer recorded on the
issue — the findings, their sources and limits, and any follow-on issue
specifications — against its stated deliverable and stopping rule; an
answer-only result needs no branch or pull request. A bug closed by evidenced
disposition (duplicate, intended behavior, decision not to fix) is read against
its recorded evidence. Session status, an ended session or a closed issue alone
does not prove completion. Bounded inconclusive research is complete only
under `issue-body`'s existing rule and does not settle an unresolved downstream
requirement.
**Messaging is an ordinary tool of this watch, not only of `Recover a
session`'s.** A session can be opened, interrupted, archived and messaged, and
a send still reads nothing back — that is why the watch above runs through
GitHub rather than through the session client, not because messaging is
pointless. A session report can name a child issue, a pull request where one
exists, and the point the implementor reached. A question in it is answered by
sending the answer to the address the muster roll records. A running session
that stopped to ask without a report may leave its question on its pull request
or issue; where this step can read it there, answer it rather than waiting for
`Recover a session` to notice the session went quiet.

**A failed landing gate stops merging, not permitted work.** On each wake,
read what remains unfinished even when CI and review are green. Draft status,
an old blocker or a deployment prerequisite does not establish that every
remaining step needs a person. Use `undertake`'s operational escalation
contract to distinguish already-authorized preparation from the exact gated
operation. Steer the implementor through `Recover a session` with the next
permitted action; do not ask again for authorization the task already carries.
The task session owns its branch and readiness until ownership is transferred;
the orchestrator does not take over its branch or clear its draft implicitly.

The orchestrator owns the agreed epic outcome, not each worker's lifetime.
A worker may complete its component contract without remaining alive until
the whole epic ships; component completion alone does not evidence that
outcome. A pause retains diagnosis and the next executable action without
granting authority beyond the original agreement.

A missing task worktree is an ordinarily recoverable failure, not a reason to
stop the epic. Check the recorded branch, live ownership, pushed state and
evidence of uncommitted work. Re-establish a dedicated non-primary worktree on
the same branch only when safe; never overwrite work, assume a pushed tip
contains local edits, or start a competing writer. Isolate unresolved loss or
collisions to work that depends on them. Before concluding that the epic has
no remaining work, reassess all unfinished stories, including undispatched
eligible siblings, against current dependencies, ownership and scheduling
constraints. Keep the watch active while permitted work remains. An
agent-authored pause does not revoke the original assignment; answer status
questions first, then continue independently authorized work. Preserve any
explicit operator hold on its stated operation.

Before pausing for a real prerequisite, require evidence that independent
permitted work is complete, unless a safety rule requires an immediate stop.
Preserve production prohibitions, dangerous-action rules, and explicit access
or authorization limits. An invocation authorizes the issue's specified
bounded work, including paid evaluation execution, under `undertake`'s
direct-request rule; do not invent a second approval for that same work.
Retain actual exclusions, revocations and fresh-confirmation requirements.
Never probe a prohibited target. Record only the missing contribution and keep
the pull request draft.
When the same action is already in progress, do not send it again. When only
the same prerequisite remains, retain the existing continuation and stay
silent; another draft-status report is not progress.

**A fallback wave is supervised through the harness's subagent lifecycle.**
The orchestrator holds the dispatch handles, and each subagent's result — or
failure — arrives as a wake of its own. No session client and no durable
cross-session timer is required for that, which is why their absence is not a
stop. The GitHub watch runs on top of it unchanged: it is still how work in
progress is told from work stuck. A completion wake does not prove a pull
request merged or an issue result meets its contract. Re-read the child's
issue and pull request where one exists. Where the harness carries no
pull-request event and no durable timer, the close of the wave — the wave
marked `done`, the next one launched — is resumed by the next `embark`
invocation, and that is said once rather than claimed as a watch.
So on every wake:

- **Subscribe to each story pull request** as it appears, once. Events start a
  turn on their own.
- **Read each implementor report that arrived**, as data. A question goes to
  the address the muster roll records. A draft opened is the pull request to
  subscribe to. Ready for review is a reason to take `Land the pull request`
  now, and it is not the gate: the gate is still the reads.
- **Read each open child issue for a visible question or result**, and each
  pull request where one exists. Send visible questions to the address the
  muster roll records.
- **Send each story pull request through `Land the pull request`.** That step
  reads the gate and returns here, whether it merges or waits.
- **Read the epic's graph and child evidence** against the completion
  contracts at the start of this step; report unsupported closure.
- **The batch is in when every child in it has a completed disposition and the
  evidence satisfies its kind's contract.** Return to `Take the wave` and
  derive the next eligible set from the current graph and constraints.
- **A completed child has no session left to run, archived once.** Unless
  landing is by hand, archive its session after reading the issue's completion
  evidence. Do not archive a pull request child while its PR is green but
  waiting on review; `pr`'s `Keep it current` watch remains active and its
  owner must answer the next review comment.
  **Once per child, not once per wake**: read the muster roll's archive record
  before archiving again. In the fallback the ship is a
  subagent that has already ended, so there is no session to archive. **Post the
  muster-roll archive record only after the archive call returns success**; never
  claim an archive that was denied or failed.
**A pull request closed without merging is somebody's decision.** Its story
issue stays open and its session is spent, so nothing here re-dispatches it:
say which child it was, and leave it to the person who closed it.

**This skill does not manage branches automatically.** `pr` owns `Keep it
current` for each agent-opened PR, merging its actual base on the harness's
supported continuation route. A sibling whose base moved is maintained by
that PR's owner by default. A real content conflict stays with that owner
unless the worker explicitly hands off the branch and stops editing; after
that transfer, the orchestrator may resolve an ordinary repair without
redispatching it. One writer owns the branch at a time, and behavioral changes
still require independent review.

**One backstop per orchestrator** covers the wave while it is at sea.
Preserve watch context and fallback coverage through the active harness route;
each implementor's `pr` watch remains separate and `review-cycle` may borrow
that owner's continuation. Native worker and service results are wakes, not
verdicts. Reconcile current evidence after a relevant wake without creating a
duplicate backstop.
**An implementor's report is not this slot.** It arrives on a timer the
implementor armed, so it neither fills the slot nor empties it, and this
session has no report timer to cancel at `Close the epic` or at `stand-down`.
A report can still be in flight when the watch ends, because it fires a minute
or more after it is sent. One that arrives after the epic closed or the watch
stood down is read and dropped: the state it reports is already on GitHub.

**Preserve the watch posture across continuations.** Each pull request is its
task session's to drive by default; a failing check, review finding or conflict
is that session's work unless it explicitly transfers ownership. Read unfinished
work and steer the implementor through already-authorized preparation under
`undertake`'s escalation contract. A real prerequisite pauses only the affected
operation after independent permitted work is complete, unless safety requires
an immediate stop. Landing a merge-ready pull request and closing the epic are
this session's work. On Claude Code, put this posture in the long backstop
prompt because the next wake does not carry it. Other harness references own
their context route and any continuation limits.

An unchanged look has no chat reply, notification, repeated GitHub status
comment or "still watching" message. Answer direct user questions first;
meaningful progress, a changed required human contribution and whole-operation
completion may be reported concisely.

**Ten minutes, not two.** `undertake` checks in every two because its branch
goes stale while it waits and the merge that fixes that is cheap. Nothing here
decays that way: this backstop catches a dropped event and a dead session, the
worst case it bounds is one wave delayed by one interval, and a wave of five is
already holding five two-minute cadences of its own. A second-by-second watch
over the top of them is quota spent on nothing, and `undertake`'s
*Delegation* policy says whose money that is. In the fallback the subagent
lifecycle supplies the wake, and where the harness can hold no timer at all
the wave is read again whenever a result or a pull-request event next wakes
the session — said once, not claimed.

**A quiet task is what the backstop is for.** Three ways one goes quiet:

- Its session is no longer running while its pull request is open and unmerged.
- Its pull request has not moved across two check-ins while its session says it
  is running.
- **A pull-request story has no pull request across two check-ins.** A session
  that died before its draft leaves nothing to watch. Answer-only research and
  a bug closed by evidenced disposition have no pull request by design; their
  signal is the answer or the recorded disposition on the issue.

None of the three is a verdict on its own: a session can be running and stuck,
a pull request can be legitimately waiting on a person, and a large code
change can take two check-ins to reach its draft. Read the child issue, its
pull request where one exists, and its session before acting at `Recover a
session`.

