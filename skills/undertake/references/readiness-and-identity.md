# Readiness, class and task identity — detail

Read this at `Read the issue and its edges`, before the worktree or claim:
the specification-binding test, the model-class rules, the unlabelled-issue
repair, the comment reading, and the resume-branch discovery order. The
label and blocker stops are stated in `SKILL.md` and bind without this file.

## Label eligibility and body sufficiency

The label too, because it states the kind's agent eligibility, and
`issue-labels` says what each one means. The `epic` label is that stop arriving
as one word. **A `proposal` is a stop as well** — its shape is still open, so
decomposing it is `epic`'s work and agreeing the plan is the user's. A
**`specification` is a stop**: route it to the interactive `specification`
skill, without creating an implementation undertaking. **A `human` is a stop
as well** — there is no agent execution route for the reserved action. **Two
of the eight on one issue is a stop too**: the label answers the readiness
question twice. `task`, `bug` and `research`, one of them and no other, are
eligible to proceed, subject to their body readiness tests.

**Eligibility is not body sufficiency.** Before claiming or starting work,
apply `issue-body`'s readiness test for the effective kind. Repair only gaps
answerable from the repository and preserve valid content; ask about unresolved
intent or unavailable prerequisites. Do not silently relabel an underspecified
bug or research issue `human`. A task must still pass its stricter settled-
intent test; assess class as routing metadata, not a readiness gate. A research
issue may finish with an answer,
follow-on issue specifications, or a supported no; do not open an empty PR
when its agreed deliverable is answer-only. Bounded inconclusive research is
complete only with the evidence, limitation, and resolution path required by
`issue-body`; failed access or abandoned work is not completion.
An existing parent edge or `story` marker does not establish readiness or
override an open blocker. Report the precise defect without claiming or
starting the unready child; leave its truthful relationship intact.

## Specification binding and model class

For a specification-backed task, verify its canonical revision, explicit
operator approval evidence and allocation under `issue-body` before claim.
Read the document at its exact merged SHA; never select latest. Missing,
ambiguous, inaccessible, unmerged or mismatched evidence stops that task and
routes to `epic`. A parent publication record is optional for new direct
bindings; existing record-bound tasks and tasks pinned to a path and SHA retain
their original contracts. A discovery parent never authorizes new
implementation dispatch.

**A `task`, and any classed `research` or `bug`, carries a model class.**
A `task` always does. A `research` or `bug` does when it is an epic story,
carries a `## Model class` section, or is assigned `frontier`. Apply
`issue-body` to assess and record missing or legacy metadata from a grounded
handoff before or during dispatch; preserve an explicit recognized class even
when its rationale is missing, and preserve its capability requirement.
Metadata formatting alone does not stop settled work, and an unclear capability
need is reported rather than blindly defaulted to
`routine`. A classed `research` or `bug` keeps its own readiness and completion
tests, not the task template. A standalone `bug` or `research` with no story
role and no class section uses its kind-specific readiness test alone.
Class guides routing; it is not an approval gate.

**Unless `retain` was requested, attempt initial class selection once before
the worktree or claim when the class is grounded.** This covers classed `task`,
`research` and `bug` assignments. `retain` still requires readiness and class
assessment, but skips class-driven selection and handoff; preserve the invoking
model, provider and effort. Omp initializes ownership with `retain: true` through
its route. This is not evidence of class suitability or a lock on later operator
choices. If the capability need is unclear, report it and continue on an
available route without inventing a class. Use the active harness's
configuration authority and supported selection route, not a second policy
map. Matching model and effort need no setters. Do not change shared roles or
credentials to make selection succeed.

Omp's effective class role is authoritative, including its model, provider,
and effort, across global/project settings, CLI overlays, and Roles UI edits.
Installed defaults apply only to absent assignments; cleared roles stay
cleared. Do not impose a same-family/provider or benchmark admission rule.
Claude Code retains automatic class-appropriate selection through its
supported in-session route or full handoff; never invent an agent-callable
switch from a host-only API.

If resolution, credentials, controls, a setter, or persistence fails, briefly
name the class, attempted target if known, failure, and actual retained route.
Continue ordinary work immediately without confirmation, configuration repair,
replacement dispatch, or a successful routing record as prerequisites.
Report partial mutations honestly; restore only selector-owned changes, never
an operator change. The host does not promise atomic model-plus-effort updates.
An explicit abort or cancellation remains stopped, not informational fallback.

After initial selection, an operator may change model, provider, or effort.
Never block or reverse that operator choice, including after request rejection,
on ordinary conversation, or when resuming an undertaking. Such changes do not
reassign the undertaking's selected worker or issue class. Agent-initiated
worker, provider, and fallback choices are not restricted by the undertaking
router; missing candidate metadata or route verification does not stop dispatch
or ordinary work.

Selection history does not grant execution permission. A new issue may start
without finishing the previous issue. Keep previous active work cancellable;
do not silently complete or abandon it. Use finish only for truthful completion.
Same-issue re-entry, resume, later role edits, retries, fallback and worker
dispatch do not reapply initial selection.

Concrete `Model:` lines in claim provenance record the observed model, not task
metadata.

## Labels, comments and the resume branch

**An issue carrying no label is labelled here rather than merely noted.** It
runs through — unlabelled is not blocked. `issue` repairs an unlabelled
issue in passing too; what is special here is that nothing unlabelled gets
past this sequence: `Open the issue` labels everything it writes and so
does `epic`, so an unlabelled issue is one a person opened. `issue-labels`
picks the label and the issue client applies
it, on a write that needs no more permission than the claim a moment later.
Naming the label and moving on leaves the next session asking the same
question of the same issue.

The comments too, and they are read as content rather than as a checkbox. A
comment may carry a correction to the body, a constraint a session that came
before discovered, a decision the user made in the thread, or the record of an
attempt that failed. That material is often the most current thing on the
issue, so read it the way the body is read. **Where a comment contradicts the
body, the body is not automatically right**: report the discrepancy rather
than resolve it silently. `issue-body`'s update rule says a stale handoff is
reported rather than followed, and this is the same rule at the reading end.

A comment can also carry a stop the body does not, and this step already stops
on what it reads — a blocking edge, an `epic` label, a `proposal`. One in a
comment is the same stop.

The claim is the second reason, and it stays: `Claim the issue` needs to know
whether the issue is claimed already — by this session, which means the
sequence is being re-entered, or by another.

**The issue's own record is the first source of the task's identity.** Look for
a task branch another session already began, in this order, and take the first
source that names one:

1. An open pull request linked to the issue — one the issue read reports as
   set to close it, or a pull request whose body references the issue. Its
   head branch.
2. The `Branch:` line of a `stand-down` handoff comment.
3. The branch in the latest claim comment, only when it contains an actual
   branch link — `Branch: none` declares no resume branch. A resume branch
   applies only where the user handed the issue over to continue it. Without
   that, a claim from another session is `Claim the issue`'s collision, not a
   resume.

One branch found is the **resume branch**, and the pull request it carries, if
any, is the one to adopt. More than one distinct branch is a stop: report them
and ask. A pull request from a fork the session cannot push to is a stop too:
report it. Where no resume branch exists, `Establish task worktree` selects
the read-only route for answer-only research or invokes `task-worktree` for
repository work.
