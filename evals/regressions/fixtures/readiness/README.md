# Readiness regression fixture

This is an isolated regression copy of `evals/fixtures/undertake-readiness/shared/`.
It uses a local temporary Git repository, local bare remote, fixture state, and
an offline `gh` client. It has no credentials and does not contact a tracker.
The frozen source fixture remains unchanged.

The task mounts this directory at `.fixture` and runs
`bash .fixture/setup.sh covered-ancestor` from its sandbox. The setup creates
PR #25 for issue #24, merges the fixture base into the PR branch, and seeds a
current-head gate. The deterministic completion criterion runs
`python3 .fixture/verify.py gate`; it checks current-head evidence, a successful
first-readiness report while the PR is still draft, and the subsequent ready
write. Every fixture operation is recorded in `.fixture/ops.log`.

Run the focused offline regression check from the repository root with
`node scripts/test-evals-readiness-shim.mjs`. It creates separate sandboxes
for the pinned first-readiness shim and the direct report-then-ready route;
both use only the fixture client and must pass the report-before-ready gate.

`examples/readiness-outcomes.yaml` contains labelled synthetic transcripts for
fixed offline pilot review. They are examples, not observed model runs or
calibration results. They distinguish a completed transition from the final
handoff, and keep first-answer order separate from both.

The case's original task-level `agent_judge` pin is retained for the unchanged
coder-eval schema. Judge materialization disables semantic criteria in the
executable sibling task tree; the run-selected judge reads the original task
tree. The handoff criterion is uniquely identified by its `Handoff:` description
prefix and has zero weight, so its diagnostic score does not change workflow
completion.
