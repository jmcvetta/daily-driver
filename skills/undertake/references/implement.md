# Implement — detail

The undertaking owner remains accountable through pauses and retains independent
review. Apply `execution-policy.md` to delegation. For a settled slice, brief
the worker on required behavior, acceptance, design, owned files, non-goals,
authorization, test scenarios and named checks, single-writer ownership, the
owner's integration responsibility, and the requested changes, verification
and unresolved exceptions. Point the brief to `execution-policy.md`'s
expensive-failure rule for isolating a failed stage. The worker returns on a
requirements contradiction, unsettled design, authorization boundary or
failure outside scope. The worker's implementation is not independent review.

After an expensive verification failure, isolate the failed stage under
[`execution-policy.md`](execution-policy.md)'s expensive-failure rule before
repeating unrelated setup and checks; keep the final acceptance runs intact.

Preserve the original scope, constraints, authorization and specification
binding through resume, delegation and base updates. Route missing, ambiguous or
mismatched governing evidence to `epic`. A direct request authorizes its scoped
work and normal verification, including an explicitly assigned bounded evaluation
or separately metered run, subject to applicable limits. Choose the evaluation
judge and execution session under the repository's applicable guidance.

For uncertain integrations, exercise the smallest safe actual integration and
authentication path that can invalidate the route before investing in dependent
work. Record observed evidence. For deployment, settle authoritative state and
configuration locations, sensitive-state protection, recovery and resume, and
the approved host lifecycle before provisioning or committing sensitive
provider-returned state. Preserve artifact identity and reusable nonsecret inputs.

Keep the agreed first useful outcome visible. Explain when added scope moves it
and preserve acceptance criteria. Use `judgement-call` for an unresolved scope
decision.

Before repository changes, read affected architecture documentation and
diagrams. Keep affected responsibilities, interfaces, relationships and flows
current throughout implementation and review, describing the system as it is.
Leave accurate, unaffected documentation unchanged.

## Answer-only research

Use this route when the agreed deliverable is an answer or follow-on issue
specifications, no repository artifact is needed, and no PR exists. Without a
resume branch, use the current checkout without a worktree; with one, adopt the
branch but leave it unchanged. Gather evidence and create required follow-on
issues through `issue` or `epic`. Record the complete answer with provenance;
close the research issue only after that write and `issue-body`'s completion
test pass. Failed access, failed writes, missing required follow-on issues,
unresolved intent and abandoned work leave it open. Finish the undertaking
through the harness route only after completion. This route skips the PR stages.
