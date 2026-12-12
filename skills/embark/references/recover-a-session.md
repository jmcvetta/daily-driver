# Recover a session — detail

Read this at `Recover a session`, before steering, messaging, reopening or
replacing a worker. `SKILL.md` carries the outline; this file is the complete
procedure, including the same-branch replacement rule and the cancellation
limits.

7 — Recover a session
---------------------

Reached from `Watch the wave`, and it returns there.

- **Steer a running session**: interrupt it first, then send the correction.
  A message to a session mid-turn queues behind whatever that turn is doing,
  which is usually the thing being corrected.
- **A session is addressed by the address the muster roll records** beside its
  link; the harness's reference file says what that address is. Reachability
  is read from the send: a send that errors is the signal.
- **A session whose send errors is not thereby stopped.** Read its session
  first. Reopen only one reported archived, failed or not found. A running or
  idle one is interrupted, left unarchived and not reopened; name the task,
  session link and pull request and leave the decision to the user.
- **A message is sent, not a conversation.** A successful send does not prove
  the session received or acted on it. Read the result of a correction from
  the pull request, the same as everything else this watch reads.
  A sent or unconfirmed message does not transfer ownership. Confirm a
  receiver through the supported route before treating a handoff as complete;
  preserve the agreed result, original authority references and recovery
  counts. Do not create concurrent writers.
- **Reopen a session that cannot be recovered**: archive it, and open a fresh
  one on the same task issue, pushing to the **same branch** rather than to one
  of its own. The branch is recorded twice already — in the claim comment
  `undertake` posted on the task issue, and as the head of the pull request if
  one is open — and either is read rather than guessed. Given that branch the
  replacement picks the work up where it was left: `pr`'s existing-PR check
  finds the open pull request rather than opening a second one, and the commits
  already pushed are on the branch it is handed.
  Do not automatically replace an owner after cancellation or exhausted
  recovery, or reset a bound by changing workers. An explicit user resumption
  may start recovery after reading the stop handoffs and confirming no writer
  remains live; it preserves the original authority and narrower limits. A wake
  alone is not resumption. An unchanged external prerequisite is not a reason
  to reopen a session.
- **Validate recovery evidence before dispatch**: apply `stand-down`'s `Check
  recovery evidence` to the task's durable handoff. Confirm required non-secret
  setup, decisions, original authority and limits, work state, and check
  evidence are retrievable at exact revisions or stable record identifiers by
  a clean checkout or independent reader with its existing access. A digest or
  agent summary does not replace a required source. Keep credentials and
  private instructions out of the handoff. If required evidence is missing or
  inaccessible, do not dispatch work that depends on it: preserve the gap,
  name the blocked action and smallest safe recovery step, and dispatch only
  independent work within the original authority.
- **A fallback implementor is recovered the same way, through the messaging it
  asks for help with.** A correction goes to the subagent's identifier. After
  the harness confirms that it ended, recover an implementor whose open draft
  still has permitted work through a replacement on the **same branch**.
  Failed agents and finished agents with no pull request across two check-ins
  use that same route. Re-read the claim, handoff and PR head first; do not
  relaunch while another writer is active or only a real prerequisite remains.
  Post the replacement to the epic like any other.
- **The replacement claims the task again, and that is correct.**
  `undertake`'s `Claim the issue` suppresses a second claim only for a session
  re-entering its own sequence, and reports a claim from any other session as a
  collision. The replacement is another session, so it does both — and the
  collision it reports is a true statement about the task, which now carries
  two claims because the first session is gone.
- **Post the replacement to the epic.** One comment naming the task, the
  session retired and the session that took over. The muster roll is what
  `Take the wave` reads at-sea status from, so a recovery nobody wrote down is
  a record pointing at an archived session — and the next watcher follows it.
- **A session that stopped to ask is answered here when its question is
  visible** — in its report, on its pull request, or on its task issue — by
  sending the answer to the address the roll records; that is the case
  `Watch the wave` already sends through. If unreadable everywhere, name the
  story, session and pull request where one exists, and hand the question to
  the user without guessing.
