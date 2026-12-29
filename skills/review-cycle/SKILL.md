---
name: review-cycle
description: >-
  Use for `/review-cycle` whenever a pull request is reviewed, alone or then
  answered, its threads replied to or resolved, or its checks awaited. Supplies
  the CI wait on the pushed head, the review invocation and level, a durable
  review record, the finding response protocol, bounded independent fix-delta
  verification, and the test for whether a later push changes the full-review
  scope. Not for opening or updating a pull request (`pr`), maintaining its
  base, or merging it.
---

# Review cycle

The round owner follows this procedure. A dispatched reviewer works from its
brief, which is its complete contract. Read the active harness route before
waiting: [`claude.md`](references/claude.md), [`omp.md`](references/omp.md),
[`codex.md`](references/codex.md), or
[`antigravity.md`](references/antigravity.md).

`pr` owns base maintenance; keep the same Remembrancer run active through
review.
`review-cycle` owns the final draft-to-ready transition after a successful
review cycle, whether invoked directly or by `undertake`. Read the shared
[`readiness gate`](references/readiness.md) before applying it. `undertake` retains
its additional whole-head, issue-acceptance and first-readiness-report steps;
its report must succeed or already exist before the transition. An explicit
user hold on draft state still applies. For a specification-backed task, review the
allocation and exclusions against the referenced requirement IDs at the exact
recorded commit, and check the delivered revision and evidence in the PR body.
A changed governing specification or mismatched allocation is a finding routed
to `epic`.

## Choose the entry point

- Existing findings to answer enter at [Fix, answer, resolve, push](#2--fix-answer-resolve-push).
- A new review enters at [Review the head](#1--review-the-head). Whether run
  directly or through `undertake`, the cycle works findings and failures
  through [Fix, answer, resolve, push](#2--fix-answer-resolve-push), verifies
  any behavioral fix delta, then applies the shared readiness gate and marks
  an eligible draft ready. An explicit review-only request or an explicit user
  hold on draft state or readiness limits the run to review publication and
  reporting: no code fix, no thread resolution, no draft-state change, and no
  merge.
- A question about an existing review calls for an answer, rather than a round.

## 1 — Review the head

Read [`review-record.md`](references/review-record.md) before briefing a
reviewer, publishing a review or finding, or recording a result. Use its
independent-review, method selection, history, anchoring, freshness and
durable-record contract. Reuse a credible existing review covering the
relevant current content. The harness route supplies the invocation and
publication operations.

Review a stable pushed head while CI is pending, running, or unknown; an
unavailable CI wait also leaves review available. Bind the result to the
reviewed SHA. Reuse an existing review or CI watch for that head. A CI failure
enters [Fix, answer, resolve, push](#2--fix-answer-resolve-push).

### How to wait

Read the current head and all check runs and commit statuses for that SHA on
each wake. Where the harness route names workflow-run observations, read those
as well: a nonterminal run or incomplete inventory leaves CI pending or
unknown. An event or watcher exit is a wake, rather than a verdict. Pending or
unknown CI is never green.

An empty inventory remains unknown until no-applicable-CI is established from
complete current workflow configuration, required checks including branch
rules and rulesets, other providers, and the event, base, head and changed paths
that select workflows. A check that may still register keeps the result pending;
a missing required check or a denied, malformed, truncated or failed read
leaves it incomplete. Record the evidence and conclusion as **no applicable
CI**, and reassess when the head or relevant configuration changes.

Use the harness route's supported observation mechanism, rather than sleep or
an unmanaged shell wait in an unattended session. Bound each window to fifteen
minutes; on expiry read head and CI again and renew a nonterminal wait through
the supported continuation. Diagnose observation failures and route terminal
failures to fixes. A surface unable to block or wake itself reads once, applies
the absence-evidence rule, and reports its continuation limit when CI remains
pending or unknown. The caller's readiness gate requires current-head green CI
or established no-applicable-CI evidence.

### Name the level

When the review surface accepts an effort level, select `medium` by default,
or `high` for a large diff or one touching authentication, cryptography,
access policy, data migration, identity, provenance, or a security-sensitive
publication path. `xhigh` and `max` require an explicit operator selection for
the round. When the surface has no per-invocation level, retain its configured
model and reasoning depth. Record the actual method and depth controls under
[`review-record.md`](references/review-record.md).

## 2 — Fix, answer, resolve, push

Triage every substantive finding and CI failure. Apply
[`judgement-call`](../judgement-call/SKILL.md) when a fix raises a decision
reserved to the user. Batch the corrections, including CI and bot findings,
then push the batch before verification. A bounded `routine` worker may make
mechanical corrections as one batch; the owner retains integration,
judgment-dependent dispositions, thread answers and scope control.

Record a durable disposition for each finding, on its thread when available or
in a linked follow-up for a summary finding. Reply concisely with the verdict
first, then resolve the thread:

1. **Implemented** — record the fix.
2. **Rejected** — give the reason.
3. **Deferred** — only when the user requests it; record what and where.
4. **Repeated** — link the earlier thread and disposition; preserve a rejection
   unless new evidence defeats it.

Link cross-cutting dispositions to the submitted review rather than replacing
it with an implementor review record. Follow `provenance` for each reply. The
harness route supplies reply and resolution calls: reply uses the numeric
`#discussion_r...` suffix of the comment URL, while resolution uses the
thread's `PRRT_...` node ID.

## 3 — Verify the fix delta

After the batch is pushed, classify the pull-request content delta. A change
to behavior, a contract, or a workflow rule requires one independent
fix-delta pass, including Markdown workflow changes and fixes prompted by CI
or bots. Pure formatting and a clean base merge with unchanged three-dot PR
content require no pass; mixed changes do. Compare content after a rebase,
amend, or squash as well: a missing ancestor establishes no conclusion.

Give the independent reviewer the prior reviewed revision, current revision,
original findings and dispositions. It checks that implemented fixes solve the
findings and that affected behavior has no concrete regressions; it may inspect
surrounding code and callers. The pass is bounded to the delta and regression
risk, rather than a full PR audit or style review. An existing independent
review covering the delta may supply the result. Apply the shared brief and
durable-record contract in
[`review-record.md`](references/review-record.md), and the harness route's
fix-delta invocation. The pass may overlap CI; CI alone cannot verify fixes.

A clean pass ends the fix loop. For concrete defects, batch corrections, push,
and independently verify the new delta. Continue for distinct repairable
defects without a pass-count limit. Preserve enough prior results and
dispositions to recognize repeated unresolved defects and failed approaches.

An incomplete pass or unavailable reviewer leaves verification incomplete:
keep the PR draft and obtain the missing independent verification. Evidence
that corrections cannot converge, such as repeated failure to resolve the same
defect, may stop unattended progress. Record the defect, attempted corrections,
evidence and concrete resume path on the PR; leave it draft and keep the
caller's watch armed. An unavailable reviewer or a distinct repairable defect
alone is not evidence of non-convergence.

## 4 — Does it go again?

A material change to review scope starts a new full round at
[Review the head](#1--review-the-head): new feature work, a scope addition,
a redesign, or a conflict resolution changing the PR's behavior. Comment
reflow, a changelog line, and a clean base merge leave the scope unchanged.
Classify by PR content, including after rewritten history.

## 5 — Ready for review

After a successful cycle, apply the shared
[`readiness gate`](references/readiness.md) to the current PR head and mark an
eligible draft ready. This final step belongs to `review-cycle` for both direct
and undertaking runs. In an undertaking, use the issue context supplied by
`undertake`; its first-readiness report must succeed or already exist before
the ready write. A direct run has no issue claim or report requirement.

An already-ready PR needs no write. Pending or failed CI, incomplete or stale
review evidence, unresolved findings, an owed human action, a closed PR, a
changed head without revalidated evidence, or an explicit instruction to keep
the PR draft leaves it unchanged. Preserve the available continuation and
report the unmet condition. A clean standalone review may proceed directly to
this step without inventing a fix or fix-delta pass.
