# Implement — detail

Read this at `Implement`, before implementation decisions, delegation,
evaluation, deployment provisioning, or answer-only research completion.
`SKILL.md` carries the step's outline; this file is the complete contract.

**The undertaking owner remains accountable for the agreed result.** The owner
may implement directly, delegate implementation, or share it with a worker.
Keep ownership clear, prevent overlapping edits, and retain the required
independent review; the author of a behavioral change is not its sole verifier.

**Settled slices and routine workers.** Once the owner has settled requirements,
design, and decomposition and can state acceptance precisely, prefer one
bounded `routine` handoff for a coherent slice when it costs less overall than
the owner's long mundane execution loop plus coordination and review. The owner
retains requirements interpretation, design, decomposition, risky integration
proof, scope and authorization control, integration, and final acceptance.

The worker brief states required behavior, acceptance criteria, settled design,
owned files, explicit non-goals and scope limits, applicable authorization
conditions, meaningful test scenarios and named verification commands,
single-writer ownership, the owner's integration responsibility, and the
requested result: changes, observed verification, and unresolved exceptions.
The worker may implement scoped code, tests and documentation, run named
focused checks, and correct ordinary local failures inside the contract. It
returns to the owner on a requirements contradiction, unsettled design choice,
authorization boundary, or failure outside scope; it never expands scope
silently.

Use one coherent implementation worker by default. Parallelize only genuinely
independent slices with disjoint file ownership. Implement directly when
judgment remains dense, the slice is too small to repay handoff, or
requirements and acceptance are not yet precise. `intermediate` remains
available for a bounded slice that needs local judgment beyond routine
execution; it is not the default for ordinary tests, documentation, checks, or
mechanical corrections. A worker's implementation is not independent review of
its behavior.

**Own the agreed result through a pause.** A review-ready pull request is the
result when the assignment stops there; ownership does not add deployment or
first-use acceptance. A component worker may finish its own work before an
epic's outcome is evidenced. A genuine pause retains responsibility for
diagnosis, outstanding requirements and the next executable action; it does
not make the user responsible for finishing the work or imply completion.

For specification-backed work, retain the original binding and allocated
requirements across base updates and amendments. Missing or ambiguous governing
evidence or substantive mismatch routes to `epic`; never silently change
requirements. In-progress work changes binding only by an authorized transition;
independent unaffected work may continue.

On resume or delegation, preserve the original scope, constraints and applicable
authority. Copied handoff prose is not itself approval.

**A direct request authorizes its scoped work and normal verification.** This
includes focused behavioral evaluation through the configured subscription.
An explicitly assigned, bounded evaluation campaign or separately metered
run is also within the assignment; do not request a second grant for the same
operation, target, route and bound merely because it incurs spend. Check the
original authority and applicable limits before declaring an approval gap.

Actual higher-priority restrictions, explicit scope exclusions, and production
and dangerous-operation prohibitions still apply. Ask only for authorization
that is actually missing, including fresh
or narrower approval when an applicable instruction specifically requires it.
The request does not authorize unrelated spend or scope expansion.

Before an evaluation, select its judge and execution session using the
[evaluation runbook](../../../evals/README.md#choose-the-execution-session-first).
Its Omp restriction concerns evaluation controllers on the specified judge
route, not the ordinary issue-implementation handoff described above. Prepare
without treating a missing execution session as missing spending approval.

**Start with the smallest proof that can invalidate the route.** Before
investing in implementation that depends on an uncertain integration, identify
and exercise the actual relevant integration and authentication path. Startup
or health checks alone do not count. Use the smallest safe local proof that
answers the question; it may be the first action in this task, not a separate
research issue by default. Record observed evidence before dependent work.
When a required input or capability is unavailable, state exactly what is
missing and continue unrelated safe work. Never report a promised test as a
completed proof.

**For deployment work, settle continuity before provisioning.** Before the
first paid provisioning or sensitive provider-returned state commit, establish
the authoritative state and configuration locations, protection for sensitive
state, recovery needs, and how another session can resume. Preserve artifact
identity and reusable nonsecret inputs without copying broad credential
stores. Include the approved host lifecycle in acceptance; session shutdown
does not itself authorize teardown. Reuse supported state/security tools and
honor all production, destructive-operation, spending, and approval limits.
Do not prescribe encrypted Git state universally or add an unapproved platform.

**Keep the agreed first useful outcome visible.** An independent improvement
does not become a prerequisite just because it is requested later. Explain
when added scope moves the first delivery; preserve every explicit acceptance
criterion. Use `judgement-call` only for an unresolved scope decision. An
informed explicit choice stands, and does not automatically open a follow-up
issue.

**Issue-only research completion.** Use this route only when the agreed
deliverable is an answer or follow-on issue specifications, no repository
changes are needed, and no pull request exists. Otherwise use the normal PR
route for the existing changes. Keep repository content read-only; never
create or publish a branch. If a resume branch exists, `task-worktree` adopts
it as usual, but this route leaves it unchanged. If no resume branch exists,
this route skips `task-worktree` and stays in the current checkout.

Gather the evidence and prepare the agreed answer. If follow-on issue
specifications are required, create those through `issue` or `epic` under
their existing gates and include their links in the result. If a required
issue cannot be created, leave the research issue open and report the failure.
Post complete findings with provenance supplied by the active route; Omp's
wrapper attaches it automatically. If that write fails, leave the issue open.
Close the research issue as completed only when `issue-body`'s completion test
holds and the answer was recorded. A supported no is a result. Inconclusive
work is complete only under `issue-body`'s bounded-report rule. Failed access,
unresolved blocking intent, or abandoned work stays open and follows `Where it
stops and waits`.

After completion, finish the Omp undertaking through its harness route before
reusing the session for another issue. Do not finish a stopped or incomplete
undertaking.

This route skips `Open the draft`, `Review the head`, `Fix, answer, resolve,
push`, `Verify the fix delta`, `Ready for review`, and `Keep it current`.
Never create an empty PR or mark an incomplete result complete. Repository
notes, code, or other repository artifacts use the normal task-worktree and PR
route, even when research produced the recommendation.

**The review round has its own dispatch.** `review-cycle`'s `Verify the fix
delta` sends a briefed subagent because the author of a delta cannot be an
independent reader.

**Parallelism across issues is `embark`'s.** Where several task issues are
worked at once, that skill opens a session or subagent per task, and each runs
this sequence in its own context. Within one undertaking, the owner may also
delegate useful sequential or specialized work under `Delegation`; issue-level
parallel dispatch does not replace that ownership.

The constitution governs coding and commit discipline. `pr` governs validation and
CI execution. This skill owns execution sequencing and operational escalation.

**Architecture documentation is part of implementation.** Before changing the
system, read its relevant architecture documentation and diagrams. As the
implementation develops, keep affected documentation current on this branch
and in this pull request, including changes made during review or after
integrating the base branch. Describe the system as implemented now, not an
epic's promised future state. Update affected component responsibilities,
interfaces, relationships and important flows, keeping prose and diagrams
consistent; correct stale descriptions in the affected area and add the
architectural explanations needed to understand the change. Do not audit or
clean up unrelated areas. When the architecture is unchanged and existing
documentation is accurate, leave it unchanged; every task need not produce a
documentation diff.

This responsibility applies to repository-changing undertakings, including
standalone issues and epic children. The answer-only research route above
remains read-only and does not acquire documentation changes or a pull request
solely for this responsibility.
