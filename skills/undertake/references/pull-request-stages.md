# Pull-request stages — detail

Read this at `Open the draft` and the PR stages after it, before pushing the
branch, opening or adopting the draft, running the review round, marking
ready, or maintaining currency. `SKILL.md` carries the stage outline and
gates; this file is the complete procedure for `Open the draft`, the
`review-cycle` invocation, `Ready for review`, `Keep it current`, and the
draft rule for a round after ready.

6 — Open the draft
------------------

This step and the following PR steps run only on the repository-change route.
The issue-only research route closes at `Implement` after recording its
complete answer on the issue.

Push the branch, then invoke `pr`: it owns the branch guard, the existing-PR
check, draft state, ongoing currency, and whether there is an issue to
reference — there is, and it is this one. The body closes it, and
`issue-deps` treats that line as the write into the graph. Its evidence test
has nothing to weigh here, because the edge is given by the assignment rather
than inferred: the issue being implemented is the issue the pull request
closes.

**On a resume the pull request is adopted, not replaced.** Pushes go to the
adopted branch, `pr`'s existing-PR check finds its open pull request and
updates it, and no second pull request is opened.

**Opening or reusing the draft starts supervision.** `pr` starts or reuses
common currency maintenance. The undertaking retains assessment of CI, review,
`The gate` while draft and after ready. Its active harness reference names the
continuation and any owner-resume limitation.

**The body is `pr-body`'s, and so are blockers that go with a Tofu diff.**
Where the branch changes the infrastructure Tofu stack — `pr-body`'s test, the
OpenTofu configuration under `infra/` rather than a provider-lockfile-only
diff — the body carries `pr-body`'s apply-and-state blocker and the pull
request the `human` label while that action remains outstanding. A plan is a
separate operation: it is not a human action by default, and `Implement`'s
escalation gate decides whether its target, route and restrictions permit this
session to run it.
`issue-labels`' `human` kind remains an issue classification, not this
temporary pull-request state.

**Undertake owns operational escalation.** The complete contract is
[`operational-escalation.md`](operational-escalation.md); read it before
classifying a blocked operation, requesting a contribution, transferring
work, or clearing a blocker at this step, at `Ready for review`, or any
operation that might need a person. `pr-body` publishes the decision and
evidence established here; it does not infer inability from a missing tool,
credential, network route, a Tofu diff, or an old blocker.

**The push runs the project's gates.** The constitution's validation rules
send them to CI. A red check returns to `Fix, answer, resolve, push`.

7–9 — `Review the head`, `Fix, answer, resolve, push`, `Verify the fix delta`
----------------------------------------------------------------------------

Invoke `review-cycle`. It owns CI observation, full review, the finding
protocol, and independent targeted verification. Review the stable pushed head
while CI runs; record the reviewed SHA and every finding disposition. Batch
all fixes, including observed CI and bot fixes, and push them. Run `Verify the
fix delta` when pull-request content changed behavior, contracts, or workflow
rules; it may overlap CI. It is one pass for the batch, never one per commit
or finding. Readiness requires current-head green CI or the evidenced
no-applicable-CI result defined by `review-cycle`.

A pass that finds defects returns to `Fix, answer, resolve, push`, and the
correction pushed from there earns the pass that confirms it — every time,
because an unverified fix is what the round exists to prevent. The loop ends
on the first clean pass; evidence of repeated unresolved defects or a failed
approach may instead stop progress, with evidence and a resume path recorded
on the pull request. Distinct repairable defects and late bot findings alone
do not establish non-convergence. An unavailable reviewer or an incomplete
pass keeps the pull request draft and reports the missing verification.
Initial execution and a resumed session read the durable review record before
acting.

Only a material scope change runs a new `Review the head` round. A base merge
or history rewrite with unchanged pull-request content does not. `review-cycle`
owns the content comparison and rejected-finding evidence rule.

10 — Ready for review
---------------------

The harness pull-request client takes it out of draft only after `The gate`
below holds. `review-cycle` supplies the review evidence the gate consumes.
After the ready write succeeds, ordinary undertaking reports completion.
In `merge` mode, readiness is not completion: retain ownership, re-read the
shared landing gate, and report completion only after observed merge success.
A failed write or unmet gate never produces a success report.

Before reporting completion, confirm the requested work and required review
and approval are complete. Report checks, attributed judgments, failures,
risks and unknowns accurately; keep private sources out of public text.

Once an ordinary undertaking's pull request is ready, finish the Omp
undertaking through its harness route before reusing the session. In `merge`
mode finish only after the merge succeeds.

Marking a draft ready is a natural moment to reach for a review, and the
branch was already reviewed at `Review the head` — whether that review is
stale is `review-cycle`'s provenance test and is answered inside the round,
not here.
Where `review` is live rather than in `attic/skills/`, this is also what
discharges the leaving-draft trigger in its description: it fires on exactly
the moment this step occupies, and a round already run on this head is that
trigger already answered.

Apply `Open the draft`'s operational escalation to outstanding dependencies.
A genuine human dependency or unmet capability keeps the pull request draft;
complete independent permitted work and publish the required handoff before
pausing. On resume, revalidate the evidence and return through the gate.
Pending CI and other external waits use their existing continuation.

When the gate clears, mark the pull request ready. Existing supervision
continues without a second owner. For ordinary undertaking report the task,
linked pull request, successful `Ready for review` transition, and material
limitations once. In `merge` mode proceed to `Merge the pull request` instead.
If a child's output reaches only its orchestrator, the orchestrator must visibly
relay it to the user. A failed delivery does not undo readiness or cause a retry.

11 — Keep it current
--------------------

Invoke `pr`'s `Keep it current` and its active harness route. That skill owns
the base merge, cadence, post-update CI assessment, conflict handling, and
watch lifecycle for every agent-opened PR. `Open the draft` starts maintenance;
this step reuses it rather than waiting until ready or starting a second actor.

When it looks
-------------

Take `pr`'s catch-up look before resuming work on the open pull request.
Answer direct user questions first under the constitution. A catch-up look
already taken in this turn also serves `Ready for review`; do not repeat it
without a relevant state change. Currency is not proof of completion.

After currency settles, assess CI on the resulting head through
`review-cycle`'s `How to wait`, then continue review and the ready gate when
their conditions permit. Missing logs remain an evidence blocker. A
non-converging correction, human action, or evidence blocker reports the
outstanding condition and actual resume path; it does not call the undertaking
complete. Where the harness has no owner continuation, report that limitation
at `Open the draft`.

12 — Merge the pull request
---------------------------

Only an explicit `merge` invocation reaches this step. Read
[`pr`'s shared landing contract](../../pr/references/land-the-pull-request.md)
and use the active harness route. Re-read the entire landing gate after the
ready transition, then conditionally squash the recorded head in the same turn.
The invocation authorizes the direct merge, not auto-merge. An unmet gate or
failed merge retains the existing continuation and is not completion. Follow
`pr`'s `After the merge` after observed success; never close the issue by hand.

After the merge
---------------

Follow `pr`'s `After the merge` for current-head CI and its continuation
route. Failed checks return to `Fix, answer, resolve, push`.

An unchanged-content merge retains applicable review evidence under
`review-cycle`'s content comparison. A fix pushed after red CI is reviewed
and verified as required for its changed content.


A round after ready goes back to draft
--------------------------------------

**Return the pull request to draft before any push that changes
pull-request content** — a fix, a conflict resolution, a new commit — and so
before `Review the head` runs. Ready again through `The gate` below when the
round closes — the same gate, not a second one. A ready pull request is liable
to be merged without notice. Pushing to it first leaves unreviewed content on
a pull request that says it is ready. A pull request under review is not ready for
review, and a reviewer must not be reading a branch that is changing
underneath them.

**A clean base merge at `Keep it current` is the exception.** It changes no
pull-request content, earns no round under `After the merge`
([`0022`](../../../docs/notes/0022-the-merge-is-mechanical.md)), and does not
return the pull request to draft. A merge resolved by hand changes content
and is not the exception.


