# The gate — the complete reads

Take these reads in order. At the first unmet condition, keep the PR draft and
state the reason. Reuse evidence while its inputs remain valid; recheck dynamic
PR state on return. Changed inputs invalidate affected evidence, and every
changed head needs current-head CI. The PR-level review, finding, CI, human
blocker and explicit-hold rules are shared with
[`review-cycle`](../../review-cycle/references/readiness.md); that skill owns
the ready write after this undertaking-specific gate and report succeed.

1. **Whole head.** The task worktree has no uncommitted changes, the branch has
   no unpushed commits, each issue acceptance item has concrete evidence, and no
   further branch change is planned. During body cleanup, compare the PR body
   with the diff under `pr-body`'s **Change diagrams** rules: correct an
   applicable missing or stale diagram, leave an accurate body unchanged, and
   omit diagrams for trivial or nonvisual changes. Report a confirmed generator
   limitation once; it is not a readiness predicate or reason to delay other
   work. Otherwise keep the PR draft, name the unmet acceptance item, and
   return to `Implement` in the same turn to do the available work, such as
   adding the missing test. This is neither a stop nor a question. Green CI and
   a clean review do not substitute for a complete head.
2. **Branch against base.** `behind` invokes `Keep it current`; `dirty` follows
   its conflict procedure; `unknown` waits. `draft`, `blocked`, and `has_hooks`
   do not establish a currency failure; assess CI and actual review requirements
   separately. `clean` is not required.
3. **CI on the head.** `review-cycle` establishes green current-head CI or
   records that no remote CI applies, using its check-run and commit-status
   reads. Pending or missing expected checks retain the continuation.
4. **Shared PR-level gate.** Apply all conditions in
   [`review-cycle`'s readiness gate](../../review-cycle/references/readiness.md),
   including current draft and head, base currency, current-scope independent
   review evidence, all finding dispositions and resolved threads, no human
   blocker, and no explicit hold.

When the reads agree and no explicit user hold applies, publish or find the
first readiness report under [`the-milestone.md`](the-milestone.md) before
`review-cycle` performs the ready write. A failed report write leaves the
pull request draft with no ready attempt. If the ready write fails, preserve
the report and revalidate the gate before retrying. A status question leaves
an explicit hold in force; an agent-authored reminder is not a user hold.
While a hold applies, publish no report and mark nothing ready.

## Review evidence

This predicate also applies to `embark`'s `Land the pull request`. A suitable
independent agent or human must cover the relevant changes; a submitted review
or another durable record may establish coverage. Read enough review history and
dispositions to establish coverage and avoid losing or duplicating findings.
Reconstruct the complete history when resuming without incremental state,
resolving a dispute, or when the available record is insufficient.

For Omp's default delegated review route, a comment written by the implementor
is not review evidence, even when it quotes the reviewer. Require the
reviewer's submitted review object, with the reviewed revision and its inline
findings, for a full review and for each behavioral fix-delta pass. That review
is the durable record the implementor answers on its threads. Human review,
operator-selected methods, and credible existing independent review keep their
current evidence rules; do not impose this object on them.

Identify the reviewed content and compare it to the current head. A merge-only
base update retains evidence when relevant content is unchanged. Behavioral
changes, including fixes and conflict resolutions, require independent review
of the affected changes under `review-cycle`; a material scope change requires
the applicable full review. Obtain missing evidence when coverage or content
cannot be established.

Keep substantive findings durable: fix, reject with a reason, or defer with the
user's agreement. Verification records identify the checked content and result.
Missing, stale or defective evidence returns to the applicable review stage.
