# Close the epic — detail

Read this at `Close the epic`, before reading the acceptance evidence,
classifying an unsupported outcome, or closing. `SKILL.md` carries the
outline; this file is the complete procedure, including the gap
classification and the notification rule.

8 — Close the epic
------------------

Reached from `Take the wave`, when no child issue of the epic is open.

Read the epic's stated acceptance condition and the disposition evidence for
every child, each by its own kind's evidence. A merged pull request can
evidence a task's or bug's contribution; an evidenced answer recorded on the
issue can evidence a research story's, including its follow-on issue
specifications. Confirm that each story's specified outcome was delivered.
Bounded inconclusive research is complete under its own contract but does not
settle a downstream requirement. Closing a child alone does not prove the epic
outcome. A canceled child does not satisfy it unless the accepted condition
explicitly permits that result. No open-child count stands in for this read.

**An unsupported outcome is unfinished work, not automatically a human
dependency.** Leave the epic open and classify the gap before selecting a stop:

- **Missing evidence:** gather it through available routes.
- **Repairable defect within agreed scope:** route repair through the existing
  task workflow. The orchestrator may instead take explicit ownership of an
  ordinary repair without opening a replacement issue or redispatching it.
  First establish that the worker has stopped editing and hand off the branch
  and relevant context; then the orchestrator owns the repair through
  verification and review by an independent reviewer, not the repair's author.
  Do not reopen correctly completed children merely because integration work
  is missing.
- **Invalidated design assumption:** diagnose the failed premise and prepare a
  bounded repair through `epic`. Do not rotate workers through the unchanged
  disproved plan or automatically escalate to frontier.
- **Changed scope, missing authority or required human action:** prepare the
  diagnosed gap and concrete next action; ask only for the changed decision or
  contribution. Invoke `epic`'s `Agree the plan` and `Open the issues` where
  decomposition or replacement issues require agreement. Do not write them
  or execute a gated operation before its applicable gate clears.
- **External wait or unavailable capability:** retain a supported continuation
  when available; otherwise name the precise prerequisite and actual session
  resumption or authorized-agent handoff route. Do not call all remaining work
  human-only or promise monitoring or wakeup across shutdown.
- **Exhausted recovery:** report execution failure and the resume requirement;
  do not retry automatically or claim completion.

Apply `undertake`'s operational escalation policy: preserve
the owner, evidence, original authority and limits, outstanding requirements,
recovery counts and next action. Complete independent permitted work first
unless safety requires an immediate stop. On resume recheck current evidence
and authority; clear only stale blockers and continue the next permitted action.
Cancellation prevents continuation. Do not probe a prohibited target or turn
an agent record into approval.

Keep a supported continuation while permitted recovery is active. When a
genuine human decision is the only remaining prerequisite, cancel unnecessary
polling and name the actual resume trigger. An unchanged prerequisite earns no
duplicate recovery action, issue, message or status comment.

When the acceptance condition is evidenced and the roll says
`Landing: orchestrator`, post one comment describing the evidence, then close
the epic with `state_reason: completed`. The comment carries `provenance`'s
block and a homecoming verse, last — a short stanza in the manner of a sea
shanty, each line wrapped in single asterisks (`*line*`), one verse line per
line, with no blank lines between the verse lines and a blank line separating
the verse from surrounding prose.
When the roll says `Landing: by hand`, report that the evidenced epic is ready
and leave it open. On completion or the by-hand stopping point, stop the
backstop and drop every pull-request subscription through the harness route.
Preserve the existing conditional merge and archive permissions.

Use the active harness's notification route, where supported, only after
that cleanup for the whole completed operation or by-hand stopping point.
Do not notify for an individual child or wave. For a genuine unresolved human
handoff, notify before the chat handoff with a stable semantic key for the
specific action; child reports go to the orchestrator. Recoverable errors,
CI and external waits, reminders, progress and ordinary final replies are not
notifications. The notification does not replace the record or chat handoff.


