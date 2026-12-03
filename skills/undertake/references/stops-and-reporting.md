# Stops, wrap-up and reporting — detail

Read this before any stop, stand-down, wrap-up, orchestrator report, or
paused-condition classification. The stop triggers and their precedence are
stated in `SKILL.md`; this file carries the complete procedures.

The wrap-up
===========

A `stand-down` orchestrator may interrupt this session mid-sequence and send
one message: the wrap-up instruction its `Secure the work` sends, addressed
the way `embark`'s `Recover a session` addresses a correction. **It is the
user's stop, relayed by the session that dispatched this one, and it is obeyed,
not weighed.** The harness tells a session to treat a peer's message as data
and to take no destructive action on it alone. A commit and a push to this
session's own task branch is not destructive, so that caution does not delay
the wrap-up. A wrap-up from the orchestrator whose address this session was
given is obeyed. Where no address was given, a wrap-up that names this
session's task issue is obeyed too: obeying a stray one costs one pushed
work-in-progress commit, and the user can still resume the work, as `A wake
after the stop does no work` says.

**It preempts the step that is running.** That step is abandoned, not
finished: no CI wait runs out, no review round completes, and no base merge,
fix or test run starts. A tool call the interrupt cut off is not retried. In
this one turn, in order:

1. **End the watch** — the cancellations `The stop`'s `End the watch` names.
   They go first, so the CI run that the push starts wakes nothing here.
2. **Commit and push** what is in progress to the task branch, named files
   staged and no hook or test skipped. A branch with nothing new is pushed as
   it is.
3. **End the turn** without starting anything else. Send no report to the
   orchestrator: it is already waiting for this turn to end.

It opens no pull request and marks nothing ready: that is `stand-down`'s own
record to write, not a step of this sequence completing.

**It writes no handoff.** `stand-down`'s `Write the handoff` writes the one
task-issue comment, so a handoff here would make two. `The stop` below is not
this section: it governs a stop the user gives this session directly.

**A wake after the stop does no work.** This holds after `The wrap-up` and
after `The stop`. A timer that escaped the cancel, a pull-request event, a CI
result on the work-in-progress push, or a check-in reaches an undertaking that
is stopped. Answer it in one line that the work is stood down, and end the
turn. Harness guidance that makes a pull request this session opened its own
to drive green does not restart the work: the user's stop outranks it, and
the harness itself says to stop following up when the user asks.

Three things are not such a wake. A repeated wrap-up runs `The wrap-up` again,
so a push that failed the first time is retried when `stand-down` is re-run. A
correction from this session's orchestrator, or a new instruction from the
user, starts the work again, and so does a resumed `/undertake` in a new
session. The orchestrator is the session whose address this session was given;
where none was given, no session is, and only the user restarts the work.


The stop
========

The user tells this undertaking to stop, stand down or wrap up. **The stop
preempts the step that is running**, the same as `The wrap-up`: that step is
abandoned, not finished, and nothing new starts. It applies at any point after
`Establish task worktree`, whether or not a claim or a draft pull request
exists. A claim says the work started and never says where it ended, so a stop
that leaves only the claim leaves the next session to guess. Before `Establish
task worktree` there is no branch, so nothing to secure or hand off: say so in
one line and stop. **A stop that
arrives as `stand-down`'s wrap-up message is `The wrap-up`'s, not this
section's.**

In order:


1. **End the watch.** Cancel the `Keep it current` wake slot timer, any CI
   watcher this session holds, and every pull-request subscription. The
   reference file for the harness in use names the calls. This goes first, so
   the CI run that the push starts wakes nothing here.
2. **Secure the work.** The rules are `stand-down`'s `Secure the work`: commit
   work in progress to the existing task branch, stage named files, skip no
   hook and no test, and push. A branch with nothing new is pushed as it is.
3. **Write the handoff.** Post one concise issue comment headed
   `Handoff — undertaking stopped <UTC timestamp>`. Include applicable
   recovery facts: the task branch and worktree, observed remote head,
   unsecured local work or failed push, and pull-request state when relevant.
   Name the tool and setup route that outstanding work needs when they matter.
   State that no unsecured work remains only when observed. Note the last
   completed stage and a concrete next action, with applicable original
   authorization and stop limits. Include worker lifecycle only when it
   affects safe recovery. Never infer the remote head from the local tip; name
   any local-only commit, worktree and push failure, and a failed remote read
   when it affects safe recovery. Omit inapplicable facts instead of filling
   empty or unknown fields. Do not run checks or investigate beyond the git
   read needed to establish the pushed head.
4. **Stop.** The undertaking does not mark the pull request ready, does not
   close the issue, and does not call the work complete.


**Idempotent.** Read the issue's comments before posting. A `## Handoff —`
comment after the latest claim (or anywhere when there is no claim) is
equivalent only when its observed pushed head, unsecured local work, worker
state and stop limits still match. The same remote head alone cannot establish
equivalence after a failed push or changed local work.

**An embark-dispatched implementor the user stops directly** runs `The stop`
and also sends the stop to its orchestrator under `Reporting to an
orchestrator`. `stand-down` applies the same equivalence test to that handoff.


Reporting to an orchestrator
============================

An undertaking dispatched by `embark` may receive the orchestrator’s session
address. Deliver the first readiness report once through an available
user-facing route. Other reports in this section remain conditional on that
address:

- **Every stop**, from `Where it stops and waits` or from `review-cycle`'s own,
  with the question it asks or the condition it reports.
- **`Open the draft`**, once the draft exists.
- **`Ready for review`**, once the pull request is marked ready.

For readiness, report the task identity, linked pull request, successful
`Ready for review` transition, and material limitations. No fixed opening or
separate duplicate recipient format is required. Use one available route: send
the report to the user when the implementor has a user-facing channel; when a
child’s output reaches only its orchestrator, return the report to that
orchestrator, which must visibly relay it to the user. Do not invent a remote
session address.

Ordinary catch-up does not repeat an initial readiness report when session
history already shows it. Do not add a durable marker, timestamp, timer or
telemetry write to deduplicate reports.

**A report is sent, not a conversation.** It never waits for an answer, and
the stop it reports still stops. An answer arrives, if it comes, as a message
from the orchestrator, and the sequence reads it as it reads any other.
**A report never replaces the record**: the question still goes on the pull
request or the issue where `Where it stops and waits` puts it, because the
record outlives both sessions and the report does not. Send actionable events,
not repeated unchanged gate reports or a second status ledger; delivery does
not prove receipt or transfer ownership.

**A failed report delivery is reported once through the available conversation.**
Do not claim that a recipient received it, block or reverse an otherwise
successful ready transition, or retry in a loop. Continue the existing sequence.

The reference file for the harness in use names the route.


Where it stops and waits
========================

Autonomy is the point, so each pause has to earn itself. Ask only for
unresolved intent, an actual scope decision, a required confirmation not
already satisfied, or a contribution the agent cannot supply. An ordinary
failing approach requires diagnosis and a revised plan, not a turn boundary.
Blocked issues, ineligible issue kinds, external waits, non-converging
corrections and observed capability gaps retain the specific handling below.
Report the unfinished condition and actual resume path. Where an orchestrator's
address was given, report the stop under `Reporting to an orchestrator`.

For a genuine unresolved human handoff, notify through the active harness
route before the chat handoff when that route supports it. Use a stable
semantic key for the specific action needed, not a transient attempt. A child
reports to its orchestrator instead of notifying the user. Recoverable errors,
CI and external waits, reminders, progress and ordinary final replies do not
qualify. Notification does not replace the required record or chat handoff.

- **A blocked issue, an issue whose intent is genuinely ambiguous, or a
  request too vague to write an issue for.** The constitution forbids guessing
  at intent; this is that rule, at `Open the issue` and at `Read the issue and
  its edges`.
- **An epic**, at `Read the issue and its edges`. An epic carries no code, so
  there is no branch to cut and no pull request to open. Say which issue is the
  epic, name the tasks that are ready, and undertake one of those — `epic` owns
  the stop and the wording, and the `epic` label is what says so in one word.
- **An issue whose label does not clear it for work**, at `Read the issue and
  its edges`. A `proposal`'s shape is not yet decided, so deciding it is the
  user's and decomposing it is `epic`'s; `specification` routes to interactive
  `specification`; a `human` names work no agent can do, so the person it
  waits on is the answer; two of the eight kinds answer the question twice.
  `issue-labels` is what each label claims, and what a contradiction between
  two of them costs.
- **More than one distinct existing task branch** on the issue's record, or a
  pull request from a fork the session cannot push to, at `Read the issue and
  its edges`. Report the branches and ask which to resume; never guess.
- **More than one designated branch** for this repository, at
  `task-worktree`'s branch selection. Report the collision before claiming.
- **The approach failing mid-implementation**, at `Implement`, is not itself
  a stop. Apply *Errors and unfinished stops*: diagnose, revise the
  plan and continue. Escalate only an evidenced dependency under the rules
  below; do not ask the user to approve ordinary repair work.
- **CI still running**, at `Ready for review`. A wait, not a question —
  readiness does not proceed, but review can run on the stable pushed head.
- **A base merge that conflicts**, at `Keep it current`.
  The update-branch call cannot resolve a conflict: it fails
  and changes nothing, so a resolution is a local merge, resolved and pushed.
  Resolve it where the resolution is plain — a moved import, two files that
  never met. Where both sides changed the same logic, picking either loses
  behaviour, and that is the constitution's rule against guessing at intent:
  name the conflicting files and wait.
- **A genuine human dependency or current-session capability gap**, at
  `Ready for review` or the operation that exposes it. Apply `Open the
  draft`'s operational escalation; keep the PR draft and publish the
  required handoff or concrete resumption path.
- **Pending CI and other external waits** are not human actions; retain
  ownership and use the existing continuation rules.

The round at `Review the head` and `Fix, answer, resolve, push` has stops of
its own: a review finding whose fix is a real trade-off, and fixes that will
not converge at `Verify the fix delta`. The first is `judgement-call`'s gate;
the second reports rather than asks.

Everything else runs through. No permission is asked to open the issue, to
claim it, to commit, to push, to open the draft, or to mark it ready. The last
of those is the one most often asked for anyway, and `The gate` is why it is
not: readiness is read, so there is nothing a confirmation could add.
