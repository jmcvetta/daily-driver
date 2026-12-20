# Stops, wrap-up and reporting — detail

## The wrap-up

A stand-down wrap-up from the given orchestrator, or one naming this task when
no orchestrator address was supplied, is the user's stop. It preempts the
current step. In the same turn:

1. End the watches described under `The stop`.
2. Commit and push work in progress to the existing task branch under
   `stand-down`'s `Secure the work`; push even when nothing is new.
3. Secure portable recovery evidence using `stand-down`'s `Check recovery
   evidence`: record exact, accessible revisions or durable references for
   required non-secret setup, decisions, authority limits, work state and
   proof. A checksum does not replace a required source. Keep credentials and
   private instructions private. If required evidence is unavailable, still
   stop; include the missing item, blocked action and smallest safe recovery
   in the final output for the orchestrator's task handoff. Do not post a
   separate issue handoff or report.
4. End the turn. The orchestrator writes the handoff; open no PR, mark none
   ready, and send no separate report.

## The stop

A direct user stop preempts the current step. Before a worktree exists, report
that no branch was established and stop. Otherwise:

1. End the `Keep it current` wake slot, CI watches and PR subscriptions using
   the active harness route.
2. Secure the work through `stand-down`'s `Secure the work`, within current
   authority: commit and push work in progress on the existing branch,
   including a push when unchanged.
3. Apply `stand-down`'s `Check recovery evidence` to the records needed by a
   receiver to continue safely. Link exact revisions or stable records, not
   mutable branch names alone; verify that a clean checkout or independent
   reader with its existing access can retrieve required non-secret setup,
   decisions, original authority and limits, work state, and evidence of
   completed or failed checks. Do not publish credentials or private
   instructions. If a required source is absent or inaccessible, a digest or
   agent summary is not a substitute: still stop, and identify the missing
   record, the dependent action, and the smallest safe recovery step. Resume
   must revalidate current authority and evidence; do not replay completed
   work from a handoff summary.
4. Read issue comments and post one concise `Handoff — undertaking stopped
   <UTC timestamp>` comment. Verify the exact remote head through the active
   harness route and include it in the handoff with the actual PR state,
   outstanding work and resume action. Include applicable recovery facts:
   branch and worktree, verified remote head, local-only commits, unsecured
   work or failed push, PR state, required setup, last completed stage, next
   action, original authorization and stop limits, and worker state when it
   affects recovery. Report a failed push or an unavailable remote-head read
   without claiming success or substituting local `HEAD`; record local-only
   commits with their worktree path. An equivalent handoff after the latest
   claim, or anywhere if there is no claim, replaces a new comment only when
   pushed head, unsecured work, recovery evidence and residuals, worker state
   and stop limits still match.
5. Stop without marking ready, closing the issue, or claiming completion; leave
   readiness and issue state unchanged. An embark-dispatched implementor also
   reports a direct stop to the orchestrator.

### A wake after the stop does no work

Answer a later timer, PR event, CI result or check-in in one line that the work
is stood down. A repeated wrap-up repeats its procedure, including a failed
push. An orchestrator correction, new user instruction, or resumed undertaking
in a new session restarts work.

## Reporting to an orchestrator

For an embark-dispatched undertaking, report every stop, draft opening and
ready transition to the given orchestrator. Deliver the first readiness report
once through an available user-facing route; a child whose output reaches only
its orchestrator returns that report to the orchestrator for visible relay.
Include the task, PR, successful transition and material limitations. Record
questions on the issue or PR as well. Report a delivery failure once without
undoing readiness.

## Where it stops and waits

Report the unfinished condition and actual resume path; send each stop to the
orchestrator when one is named. For a genuine unresolved human handoff, use the
harness notification route before the chat handoff, with a stable semantic key
for the required contribution rather than the attempt. The notification
supplements the durable record and chat. A child reports to its orchestrator
instead. Ask only for unresolved intent, a scope decision, a required
confirmation, or a contribution the agent cannot supply.

- An open blocker, ambiguous issue or request too vague to specify: identify it
  and wait.
- An `epic` or `discovery`: route coordination to `epic` or `embark` and name
  eligible ready tasks. A `proposal`, `specification`, `human`, or two managed
  kinds also stops; route a specification to interactive `specification`.
- Multiple task branches or branch designations, or an inaccessible fork: report
  the collision or access gap before claiming.
- Pending CI or another external wait: retain the existing continuation.
- A base conflict: resolve a mechanical conflict; if both sides change the same
  logic, name the files and wait for the decision.
- A genuine human dependency: apply operational escalation and keep an affected
  PR draft. For an ordinary access or capability gap, finish independent
  permitted work, attempt the separate route within authority, and report only
  the observed gap and missing proof; a capability gap is not automatically a
  human action.
- A review trade-off or non-converging corrections: follow `review-cycle` and
  `judgement-call`.

Before an unfinished stop, follow `execution-policy.md` and
`operational-escalation.md`. Each user-facing blocked reply names the stopped
operation, concrete failure or restriction and source, smallest contribution,
and action that follows it. Keep private sources out of public reports.
