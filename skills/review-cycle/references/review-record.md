# Review record, not transcript — detail

Read this at `Review the head`, before briefing the reviewer, publishing any
review or finding, or recording a result. `SKILL.md` carries the stage
outline; this file is the complete recording contract: reviewer brief,
method selection, history reading, anchoring, freshness, and durable
evidence.

Brief and record checklist
-------------------------

This is the common checklist for every new briefed review and every new durable
result, including fix-delta passes. Routes add only their surface-specific
calls.

- **Record method, model, and depth.** At dispatch record the review method,
  model, configured reasoning depth, and any other actual depth controls the
  route exposes. Record the same facts in the durable result; keep configured
  and observed values distinct when they differ. Use `unreported` for an
  unavailable value, and never infer it from transcripts or the publishing
  owner. Do not rewrite prior credible records to add these facts. Record a
  control by what it does: a selected method's review-round count is not a
  reasoning depth.
- **Brief one finding per root cause.** In every full-review and fix-delta
  brief, require one actionable finding per underlying defect: choose one
  valid primary anchor and cite every other affected location within that
  finding. Require a concrete failure or a contradicted requirement. Omit
  speculative hardening, coverage gaps, and documentation nits that do not meet
  that test.
- **Report coverage without inventing it.** In the durable result, state the
  assessed areas, what was ruled out, and coverage limits. Do not label an
  unassessed area as dismissed. A native surface that does not report these
  details states that limitation instead of inventing the lists.
- **Reconcile duplicates before publication.** Deduplicate returned findings by
  root cause before publishing them. Where a native review already published a
  duplicate, or an earlier conversation exists, link the canonical thread and
  its disposition instead of opening another; do not overwrite the native
  review.

Review record, not transcript
-----------------------------

**Independent review needs a bounded scope and a durable result.** A suitable
human or agent reviewer inspects the relevant changes for concrete defects and
unmet requirements. The author cannot substitute self-review. Give an invoked
reviewer the requirements, reviewed revision, relevant prior findings and
dispositions, and a route for recording the result on the pull request.

**Use the active harness route's default review surface unless the operator
explicitly selects another independent review method.** Honor that selection
for its stated scope, including a requested switch away from a running review;
stop the superseded invocation before starting its replacement. Do not silently
fall back or change persistent reviewer configuration. Keep the selected
method and scope clear in the review evidence. An operator-selected method
still needs independent analysis of the relevant content and durable findings;
selection alone is not a completed review. If the method is unavailable or
its coverage is incomplete, report the precise gap. The harness reference
supplies its default invocation and the bounded brief for `Verify the fix
delta`. A missing alternative-specific example is not itself evidence that
the selected method is unavailable.

**Read enough history to preserve decisions and avoid duplicate findings.**
Use the last known review state, new reviews and replies, open findings, and
prior decisions relevant to the delta. Pass that context to the reviewer,
not just the author's verdict. Retain a concise checkpoint or links so the next
round can read incrementally. Reconstruct the full history, including resolved
and outdated threads and their replies, on resume without reliable state, a
dispute, or a gap in that context. Paginate each needed query to completion.

**Keep actionable findings durable and easy to answer.** Prefer inline
threads for line-specific defects when valid diff anchors are available.
Anchor them to the reviewed commit, path, side, and valid line or range.
Use a suggestion block only when it clarifies the replacement; it never
replaces the explanation of the defect. Put cross-cutting or unanchorable
findings in a review summary or pull-request comment; never invent an anchor.
A clean review needs a concise durable result too. No particular account,
GitHub review event, or comment format is required.

Where the active harness route's default delegated reviewer posts the review
itself (Omp), an implementor-authored summary is not a durable result: the
reviewer's submitted review object and its inline comments are the record, and
its absence is incomplete recording. Human review, operator-selected methods,
and a credible existing independent review keep their own evidence rules.

**Use native publication where available; otherwise record the returned
result through the available GitHub route.** Link existing human or agent
review rather than republishing it. Check the relevant existing record and
returned identifiers or links before posting, so a resumed run does not
duplicate findings. A local reviewer result must not remain only in the
author's transcript when a pull request is available.

**Check freshness and anchors immediately before publication.** Keep the
reviewed revision attached to its result; never attribute it to content the
reviewer did not inspect. If the head moved, compare the relevant content.
A previously completed credible record can still cover unchanged content;
behavioral changes require the applicable new review. A head move during an
in-flight dispatch makes that dispatch incomplete, not a completed review.
Revalidate inline anchors, or preserve the findings in a summary with clear
file and code references when inline publication cannot be used.

**Report incomplete recording, never claim it succeeded.** If no durable
GitHub route works, retain the findings and state the publication failure.
An invalid inline anchor alone need not prevent a durable summary.

**One finding has one conversation.** A repeated finding links to the earlier
thread and disposition rather than reopening the argument. A recommendation
that reverses a recorded decision names the decision and its new evidence or
changed constraint. A prior decision is evidence, not immunity from a
demonstrated defect.

**A local review with no pull request still returns its findings and says that
GitHub recording is unavailable.** It does not create a pull request to obtain
a record.

**Keep enough evidence to establish coverage and follow findings.** A review
or linked pull-request comment identifies the reviewed revision or content,
scope, independent source, method, model and depth facts required by the
checklist above, result, and any findings. Replies or linked follow-up records
preserve substantive dispositions. This is evidence, not a required field set
or a separate ledger. Existing credible records need not be rewritten.
Published artifacts follow ordinary `provenance`; missing historical
attribution is not a new review gate.


