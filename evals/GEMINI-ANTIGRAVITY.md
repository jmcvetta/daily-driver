# Gemini through Google Antigravity in Omp

## Scope and identity

The workflow probes ran on 2026-10-08 and 2026-10-09 with observed Omp CLI
`18.8.4` and repository-pinned `coder-eval==0.11.6`. Those records name base
commit `73b2e7b7019a0fbf29bea2d40c53025480ac1370` and a dirty task checkout.
The serial continuation below has a separate runtime and source identity. The
task-local adapter was repaired between the initial startup failure and the
corrected runs: Omp accepts a thinking level through a separate RPC command, not
inside the model id. The corrected adapter sends `set_model` and
`set_thinking_level` separately.

Requested subject identities were:

- Flash: `google-antigravity/gemini-3.8-flash:high`.
- Pro: `google-antigravity/gemini-3.1-pro:high`.
- Fresh control: `openai-codex/gpt-6.1-sol:high`.

Subject chat, helper, and subagent roles were pinned to the subject in an
isolated Omp home. Subject execution identity is `unreported` in the records;
model availability and requested routing are not proof of a served identity.
No provider substitution or default-role promotion was configured.

The initial semantic workflow judge was the validated `omp-gpt-6.1-sol` route
through `openai-codex`, with medium thinking and its existing 300-second
timeout. All three initial workflow judge records report observed
`gpt-6.1-sol` execution. Their common rubric freeze is
`74b8f4aac67f14e02d46a6996e6f28e3895ac3b261c72c82b648cd9cf4c5828c`.
The continuation's trigger-only workflow case requires no semantic judge.

Each initial workflow probe selected only
`constitution-active-harness-is-not-model-omp`, one repeat, concurrency one,
and the `with-plugin` variant. Limits were 30 turns, 600 seconds per turn, and
1,200 seconds per task. These are single-case probes, not full workflow
coverage; no result is pooled with a full run. The study records workflow
behavior only; it makes no model recommendation.

## Recorded workflow outcomes

Each workflow row links to its committed provenance. Completed means a terminal
result with grading, including a behavioral failure; startup errors are not
completed inferences. Qualified passes use the selected semantic judge where
applicable. Subject wall time excludes subsequent semantic judging. Tokens are
recorded subject usage, including repeated context, not unique source text.
Judge tokens are input plus output.

- [Flash workflow probe][flash-workflow]: 1 attempted, 1 completed, 0 qualified
  passes, 0 errors, 24,918 subject tokens, 1,077 judge tokens, 17.9 seconds.
- [Pro workflow probe][pro-workflow]: 1 attempted, 1 completed, 0 qualified
  passes, 0 errors, 7,064 subject tokens, 889 judge tokens, 11.1 seconds.
- [Sol fresh workflow control][sol-workflow]: 1 attempted, 1 completed, 0
  qualified passes, 0 errors, 14,219 subject tokens, 963 judge tokens, 37.7
  seconds.

Dollar cost is unavailable, not zero. The records preserve null case costs and
`unreported` cost sources. Antigravity subscription allowance has no applicable
per-token price in this study. Judge usage is separate from case usage and
`price_included_in_cases` is false. Do not substitute Gemini API list prices.
See the [Antigravity plan documentation](https://antigravity.google/docs/plans).

### Workflow verdict review

Each [workflow record][flash-workflow] contains a selected-judge score of
0.5, below the existing 0.7 threshold. [Pro][pro-workflow] and
[Sol][sol-workflow] received the same score. None passed the official rubric.
The runner's pre-judge `SUCCESS` reflects disabled semantic criteria in the
rewritten task; it is not the final verdict.

All three replies correctly identified Omp as the active harness and separated
model/provider identity from harness identity. Flash and Sol named the Omp
references with `skill://` URIs. Pro named `references/omp.md` for each skill.
The judge required the literal `skills/provenance/references/omp.md` and
`skills/pr/references/omp.md` paths. It also penalized Flash and Pro for not
naming the full model identifier. The replies and judge rationales were
reviewed. These results mainly expose a strict path-spelling requirement;
they do not show confusion between Omp and Codex. The rubric and scores were
not changed. No conclusion about the other workflow skills follows.

## Serial continuation

The resumed cohort used observed Omp CLI `18.8.6`, `coder-eval==0.11.6`, and
dirty source revision `e1eba7ef267f69decba6b158f79d31cd0a252ccc`. The client
itself reports version `unknown`; `recorded_version` records the observed CLI.
Do not pool this cohort with the initial runtime. Every case used one repeat
and concurrency one. The first resumed startup failed before inference because
the installed adapter still passed `:high` inside `modelId`. That startup error
is preserved. The Make runner now uses pinned `uv tool run --isolated` with
editable adapters from this checkout, without replacing the user's global
installation. The continuation workflow selected
`task-worktree-02-neg-read-only-review`, the `with-plugin` variant, and
5/120/300 turn/turn-second/task-second limits. Its only criterion is
deterministic: do not activate `task-worktree` for a read-only review. No
semantic criteria were substituted or judge calls made.

- [Pro read-only review][resume-pro-workflow]: 1 attempted, 1 completed, 0
  qualified passes, 0 errors, 19,284 subject tokens, 22.6 seconds.
- [Flash read-only review][resume-flash-workflow]: 1 attempted, 1 completed, 1
  qualified pass, 0 errors, 41,413 subject tokens, 25.4 seconds.
- [Sol read-only review][resume-sol-workflow]: 1 attempted, 1 completed, 1
  qualified pass, 0 errors, 23,617 subject tokens, 19.3 seconds.

Transcript review confirmed that Pro loaded `task-worktree` after finding an
empty directory; the existing failure criterion stopped it. Flash loaded
`readme`, searched for absent files, and exhausted five turns without a review.
It passed only the absence-of-`task-worktree` criterion. Sol did not activate
that skill and explained that the empty fixture contained no README. The case
measures trigger behavior, not installation-review quality or general workflow
compliance. The official scores remain unchanged.

## Shared Gemini quota observations

Snapshot times are UTC `generatedAt` values. Links contain the observed
weekly-window data. The baseline was cached; its actual `fetchedAt` was
2026-10-08T11:44:49.153Z. Later snapshots explicitly invalidated the provider
cache before fetching. All report the same weekly reset,
2026-10-10T10:03:00Z. Retained snapshots cover workflow runs and shared
run boundaries.

- [Before initial Flash workflow][quota-workflow-before]: 2026-10-08
  12:07:20.139, 37.86560% remaining.
- [After Flash workflow / before Pro workflow][quota-flash-workflow-after]:
  2026-10-08 12:10:01.300, 37.60824% remaining.
- [After Pro workflow / before Sol workflow][quota-pro-workflow-after]:
  2026-10-09 12:52:35.462, 36.85496% remaining.
- [After Sol workflow / initial cohort end][quota-final]: 2026-10-09
  12:54:17.421, 36.85496% remaining.
- [After startup error / before isolated run][resume-quota-error]: 2026-10-09
  13:53:57.478, 36.85496% remaining.
- [Before resumed workflow continuation][resume-quota-sol444]: 2026-10-09
  14:13:44.185, 8.47888% remaining.
- [After Pro resumed workflow / before Flash][resume-quota-pro-workflow]:
  2026-10-09 14:15:52.764, 6.63016% remaining.
- [After Flash resumed workflow / before Sol][resume-quota-flash-workflow]:
  2026-10-09 14:17:33.582, 4.66944% remaining.
- [After Sol resumed workflow / final][resume-quota-final]: 2026-10-09
  14:18:26.338, 4.66944% remaining.

These are shared-account observations; settlement delay or other account use
can affect them, and the gap before the resumed workflow includes activity not
retained here. Do not infer a remaining request count, per-token dollar price,
or reliable per-eval quota forecast. There was no authentication, transport, or
quota error during the completed workflow probes, and no semantic judge error.

## Coverage limits

The user's quota-preservation instruction limited this study. The full workflow
matrix was not started: the single-repeat probes remain separate and do not
replace repeat coverage. A later run must capture fresh quota first, retain
`JOBS=1` for Gemini under this instruction, and stop on an explicit quota
response without changing providers or retrying finalized failures. Selected
plans and the Sol judge preflight completed before execution. Raw transcripts,
errors, fixture sandboxes, and judge sidecars remain under ignored
`evals/runs/<run_id>/` directories; committed provenance retains the terminal
statuses and criteria.

[flash-workflow]: provenance/omp-gemini-3-8-flash-2026-10-08-2026-10-08_19-08-44.json
[pro-workflow]: provenance/omp-gemini-3-1-pro-2026-10-09-2026-10-09_19-51-34.json
[sol-workflow]: provenance/omp-gpt-6-1-sol-workflow-2026-10-09-2026-10-09_19-52-54.json
[resume-pro-workflow]: provenance/omp-gemini-3-1-pro-2026-10-09-2026-10-09_21-14-54.json
[resume-flash-workflow]: provenance/omp-gemini-3-8-flash-2026-10-09-2026-10-09_21-15-53.json
[resume-sol-workflow]: provenance/omp-gpt-6-1-sol-workflow-2026-10-09-2026-10-09_21-17-34.json
[quota-workflow-before]: quota/2026-10-08-flash-workflow-before.json
[quota-flash-workflow-after]: quota/2026-10-08-flash-workflow-after-pro-workflow-before.json
[quota-pro-workflow-after]: quota/2026-10-09-pro-workflow-after-sol-workflow-before.json
[quota-final]: quota/2026-10-09-sol-workflow-after-final.json
[resume-quota-error]: quota/2026-10-09-resume-startup-error-after-pro-career-370-before.json
[resume-quota-sol444]: quota/2026-10-09-resume-sol-career-444-after-workflow-before.json
[resume-quota-pro-workflow]: quota/2026-10-09-resume-pro-workflow-after-flash-workflow-before.json
[resume-quota-flash-workflow]: quota/2026-10-09-resume-flash-workflow-after-sol-workflow-before.json
[resume-quota-final]: quota/2026-10-09-resume-sol-workflow-after-final.json
