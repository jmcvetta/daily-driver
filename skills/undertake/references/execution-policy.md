# Execution policy outside the issue sequence

Read these policies before their action, including ordinary work without an
issue. Reading them does not start the sequence in `SKILL.md`.

**Delegation.** Choose a bounded handoff when its expected reduction in
execution and coordination cost exceeds handoff and review overhead. Prefer
one `routine` worker for a coherent, settled slice that would otherwise make
the owner run a long mundane implementation loop. Keep requirements
interpretation, design, decomposition, risky integration proof, scope and
authorization control, integration, and acceptance with the owner. Use one
substantial worker by default; parallelize only genuinely independent slices
with disjoint files. Do not delegate isolated commands, tiny edits, or
individual findings. The `Implement` and `Fix, answer, resolve, push` stages
carry the complete brief, worker boundary, and review rules. Point the worker
brief to the retry rule below for an expensive failed check rather than
restating it.

**Expensive failures.** After an expensive verification failure, isolate the
failing stage before repeating unrelated setup and checks. Do not repeat a long
run merely to confirm the reported failure. Use the observed failure to
identify the smallest meaningful check: exercise the same failing code or real
integration independently where possible. A browser-driver error can be
diagnosed through its startup and log access without rebuilding an unchanged
application. Reuse compatible, verified nonsecret inputs when permitted, while
respecting clean-state, identity and isolation requirements. When a focused
route is missing, expose it if practical and within scope. Run the necessary
broader check instead when the failure depends on the full interaction, inputs
changed, or a narrower check would not answer the question; state why. Keep
focused diagnostic results distinct from completion evidence. A narrower check
does not waive mandatory clean runs, exact-revision verification, CI or honest
reporting of failed or unrun checks: a failure that depends on installation
order still runs the affected order from a clean environment, and the final
proof still runs in full. Do not invent a prerequisite, stop work, require a
new test framework or add an approval step.

**Errors and unfinished stops.** Diagnose errors, repair within scope, revise
the plan, and continue permitted work. A failed command or approach alone is
not a blocker. Suspected Daily Driver defects use `issue`'s attribution and automatic-reporting route; target-repository defects use their normal route. Pause only for a contribution you cannot supply. Before an unfinished stop, finish independent permitted work and attempt any separate route within authority, reporting only the observed gap and missing proof, unless safety or explicit cancellation requires an immediate stop. A capability gap is not automatically a human action. Report the blocked operation, observed failure or exact prohibition, original authorization checked, actions attempted, smallest external contribution, completed or actionable independent work, and actual resume path. Use `Where it stops and waits` for classification, even outside an undertaking. Never probe a prohibited operation to prove a blocker.
