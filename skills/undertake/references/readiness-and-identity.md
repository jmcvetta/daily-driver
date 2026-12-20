# Readiness, class and task identity — detail

Read the body, graph and comments as the handoff. Report contradictions between
comments and body rather than silently choosing one. A comment can add a
constraint, correction or stop. Apply `issue-labels` to an unlabelled issue.

Apply `issue-body`'s readiness test for the effective kind. Repair gaps the
repository answers, preserving valid content. A `task`, `bug`, or `research`
issue may proceed when ready. The `story` marker and parent edge do not override
an open blocker or establish readiness. Stop and report an unready handoff.

For specification-backed work, verify the canonical revision, explicit
operator approval and allocation under `issue-body` before claiming. Read the
exact merged SHA. Missing, ambiguous, inaccessible, unmerged or mismatched
evidence routes to `epic`. Preserve existing record-bound and path-and-SHA
contracts; a parent publication record is optional for new direct bindings.

## Recovery evidence

Before acting on a stop handoff, apply `stand-down`'s `Check recovery evidence`.
Confirm that required records are retrievable from a clean checkout or by an
independent reader with its existing access, and that they are pinned to exact
revisions or stable record identifiers. Revalidate original authority and
limits; a summary or digest does not replace a required source. If a required
record is missing, incomplete or inaccessible, do not repeat dependent work.
Report the gap, the blocked action and the smallest safe recovery step, then
proceed only with independent authorized work.

## Model class

A task carries a model class; research and bug stories, issues with a class
section, and frontier assignments carry one too. Assess missing or legacy
metadata from the grounded handoff using `issue-body`. Preserve an explicit
recognized class and capability requirement even when its rationale is missing.
Report unclear capability needs instead of inventing a class. Kind-specific
readiness and completion tests still apply.

Attempt initial class selection once before the worktree or claim when the
class is grounded, using the active harness's configuration authority. With
`retain`, assess readiness and class but preserve the invoking model, provider
and effort. If selection fails, report the class, attempted target if known,
failure, partial changes and retained route, then continue. Restore only
selector-owned changes. An explicit abort or cancellation remains stopped.
Respect later operator model, provider and effort changes; same-issue re-entry,
resume, retries, fallback and worker dispatch do not reselect the class.
Use finish only for truthful completion, keeping previous active work
cancellable.

## Resume branch

Search the issue record in this order and take the first source naming a branch:

1. The head of an open PR linked to the issue or referencing it in its body.
2. The `Branch:` line of a stand-down handoff.
3. The branch link in the latest claim; `Branch: none` names no branch.

A claim branch is a resume branch when the user handed the issue over to
continue it. Otherwise apply the collision rule in `claim.md`. For a valid
recorded resume branch, fetch its exact remote ref and attach the task worktree
to it, rather than recreating it from the base or using a fresh designation;
follow `task-worktree`'s recorded-branch route and its branch-selection and
collision rules. The claim names the adopted branch, and `Open the draft`
reuses the existing PR carried by that branch, opening no second pull request.
Report multiple distinct task branches and ask which to resume. Stop for a fork
PR that the session cannot push to.
