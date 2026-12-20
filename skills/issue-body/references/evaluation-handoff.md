# Executable evaluation handoffs

This conditional reference applies when a task body contains an executable
evaluation command. It supplements the main readiness test in
[`../SKILL.md`](../SKILL.md). Execution steps and the supported session route
remain in [`evals/README.md`](../../../evals/README.md).

For an executable evaluation command, resolve the subject and semantic judge
independently from the actual target, experiment, task defaults and explicit
overrides. A subject selector alone does not establish a non-default judge:
when `JUDGE` is unset, the task-pinned `agent_judge` remains in effect. Check
the selected judge's execution session and authorization boundary as well as
route compatibility. When the default route is not authorized, do not present
an unqualified command as executable. The issue body must either use a
supported validated alternative `JUDGE=<id>` in the execution, recording and
rerun paths, or include this exact sentence: “Not ready for unattended
execution; the operator must select an authorized judge before any run.”
Omit the unqualified command or mark it explicitly as non-executable until
selection. A warning outside the body does not make an unsafe command ready.
Do not infer a judge from the subject, invent a selector, alter grading
criteria, disable semantic grading, or treat the handoff itself as approval.
Preserve a caller-supplied valid judge, subject selection, bounds,
rerun restrictions, provenance, approval conditions and required record
fields, including the run identifier, requested and observed identities, and
case outcomes when assigned; carry these through recording and reruns. Keep
explicit completeness checks as acceptance criteria: listing required record
fields does not substitute for checking that each required outcome is present.
An authorized judge remains valid through its supported execution session. This
does not change the default judge or add an approval checkpoint.
