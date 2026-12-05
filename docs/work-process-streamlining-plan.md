# Work-process streamlining plan

**Status:** proposed, 2026-12-05.
**Decision source:** maintainer review of the ceremony audit on 2026-12-05.
**Research companion:** [#1184](https://github.com/jmcvetta/daily-driver/issues/1184) decides skill packaging separately.

This plan removes repeated confirmation and hand-maintained status records. It does not change what the workflows decide, what they require approval for, or what they verify. Poetry is intentional and stays everywhere it appears today.

## Decision record

| Item | Decision |
| ---- | -------- |
| Session title | Required. Remove downstream re-confirmation, not the requirement. |
| Workflow step numbers | Remove numbering. Keep stable step names and their order. |
| Empty watch reminder | Emit only when a watch exists or a key is due. |
| Status records | Derive from live GitHub state. Keep the collision signal and `Landing: by hand`. |
| Single-rule skills | Research first in #1184. No packaging change in this plan. |
| Named references | Load only on the conditional paths that need them. |
| Provenance | One hook per harness. Provenance records must keep appearing. |
| Verse | Out of scope. No changes to haiku, couplets, salutations or elegies. |

## 1. Keep the title gate; stop re-confirming it

**Evidence.** `skills/session-title/SKILL.md:142-144` states that the harness denies the first issue comment and first dispatch until the title is set; this session hit that gate on its first dispatch and GitHub write. `skills/undertake/SKILL.md:112-123` owns `Title the session` and reads only the issue title before the body. The same check is then restated in `skills/undertake/SKILL.md:194-197`, `skills/undertake/references/claim.md:16`, and `skills/embark/SKILL.md:165-166`. `.omp/skills/fix-daily-driver-bugs/SKILL.md:22-29` requires one fixed coordinator title.

**Change.** Keep the gate, the `Title the session` step, the 30-character budget and the fixed bug-triage title. Remove the repeated prose verification from `undertake/SKILL.md`, `undertake/references/claim.md` and `embark/SKILL.md`; `session-title` remains the one place that states the denial. Downstream steps say only what they do after the gate has been satisfied.

**Acceptance.** A claim or dispatch still fails before a title is set and succeeds once it is set. No downstream skill restates the title check as an action to perform.

## 2. Remove workflow step numbering

**Evidence.** Numbered step tables: `skills/undertake/SKILL.md:72-90`, `skills/epic/SKILL.md:81-89`, `skills/embark/SKILL.md:68-78`, `skills/review-cycle/SKILL.md:63-66`, `skills/stand-down/SKILL.md:66-71`. `docs/notes/0005-steps-are-cited-by-name.md:36-39` decided that numbers stay for ordering, and `:48` names `scripts/check-step-names.py` as their enforcer. That check is wired into `Makefile:13,118,313-314`, `.github/ci-filters.yml:3-4`, `.github/workflows/ci.yml:76-77`, `docs/quality-controls.md:161`, `scripts/ci-select.mjs:156` and `evals/tasks/constitution/short-question-after-tool-heavy-work.yaml:181`.

**Change.** Drop the number column and numeric heading prefixes from those workflow tables; keep the stable step names and the order they appear. Replace range headings such as `6–11 — The pull-request stages` with a named section. Retire `check-step-names.py` and every wiring point above. Add a short decision note that supersedes note 0005 on this point only: names remain authoritative, numbers are gone. Numbered lists that are not workflow steps and are not cited across files, such as `session-title`'s four cuts and `conventional-commits-type`'s tests, are out of scope.

**Acceptance.** No numbered workflow step tables or numeric step citations remain in shipped skills. `make check` passes without the retired leg, and cross-file references use step names alone.

## 3. Emit the watch reminder only when a watch exists or a key is due

**Evidence.** `extensions/watch-continuation.mjs:6` defines the rule text that was injected on every turn of this session with `{"watches":[],"dueKeys":[]}`. `scripts/watch-continuation-cases.mjs:12` mirrors it, and `scripts/check-omp-embark-title-live.py:284` holds its first sentence.

**Change.** Emit the context only when a watch record exists or a due key is present. Keep the authority wording in the watch-owning skill and in the extension's active path. Update the cases that assert current injection behavior.

**Acceptance.** No reminder appears with empty watches and no due keys. The rule still appears for an active watch, and existing stop and hold behavior is unchanged.

## 4. Derive status from live GitHub state

**Evidence.** `skills/undertake/references/claim.md:7-90` hand-authors branch identity, provenance and verse as the collision signal. `skills/embark/SKILL.md:183-205` hand-maintains a muster roll with worker links, ownership transitions, `Landing: orchestrator|by hand` and verse. `skills/embark/SKILL.md:221-231` repeats subscription, archive and record work on every wake; `:273-295` defines five landing reads and a post-merge landing record. `skills/task-worktree/SKILL.md:80-84` already enforces one writer per worktree.

**Change.** Read worker ownership, replacements and retirements from live session and pull-request state. Render wave status from the issue graph and PR state instead of editing the epic body. Stop posting archive and landing records that only repeat what GitHub already records. Keep hand-authored where it carries information GitHub cannot express: the claim comment with its branch identity and verse, the `Landing: by hand` opt-out, and the one-time reports that remain user-facing artifacts. Keep all five landing reads and the rule that a successful merge call precedes any landing report.

**Acceptance.** A competing writer is still visible. The `Landing: by hand` opt-out is still honored. All five landing checks are unchanged. No state is recorded twice by hand.

## 5. Load named references only on conditional paths

**Evidence.** `skills/undertake/SKILL.md:36-40`, `skills/epic/SKILL.md:35-38`, `skills/embark/SKILL.md:35-38` and `skills/issue-body/SKILL.md:54-65` require reading a named reference before each governed action. The 86 reference files total 6,620 lines.

**Change.** Keep one short checklist per skill in its `SKILL.md`. Fetch a reference only when its conditional path is taken: resume, fork, discovery, specification binding, or the first harness-specific call. Keep the harness reference mandatory before that first call, since it names operations the skill does not restate.

**Acceptance.** A routine path needs no reference file beyond the owning skill file. Conditional paths still load their contract before acting. No rule moves to a second home.

## 6. One provenance hook per harness

**Evidence.** `skills/provenance/references/omp.md:11-43` already appends the four-line block to every body-bearing Omp GitHub write and preserves one block per distinct `(Model, Provider, Harness, Session)` tuple. `:49-65` prepares commit trailers through `daily_driver_commit_message`. The issue opened for #1184's companion research carried `Model`, `Provider`, `Harness` and `Session` as expected. Other harnesses still compose the block from prose.

**Change.** Give each harness one tool or hook that composes the same four-line block and the same commit trailers; callers supply only the substantive body. Preserve the exact field shapes, the distinct-tuple deduplication, historical blocks and reviewer attribution.

**Acceptance.** Provenance records keep appearing on issue bodies, pull-request bodies, comments, reviews and commits on every supported harness. This plan's own issue write and commit are checked as evidence. No caller adds a duplicate block.

## Research companion

#1184 asks whether merging single-rule skills reduces total instruction cost without losing routing precision or harness coverage. Its answer decides whether a packaging change is worth an implementation issue. No skill is merged or renamed under this plan.

## Non-goals

- No change to verse in claims, issue bodies, pull-request bodies, muster rolls, epic close, or close elegies.
- No removal or relaxation of the session-title requirement.
- No change to the eight issue kinds, the `story` marker, or the body readiness tests.
- No change to approval boundaries, production and destructive-operation prohibitions, independent review, the fix-delta pass or the CI gate.
- This pull request publishes the plan only. Implementation follows separate issues and pull requests.

## Sequencing

1. Empty-watch reminder, title re-confirmation and step numbering: local instruction and runtime edits with narrow checks.
2. Conditional references and live-state derivation: instruction edits across orchestrating skills, with focused review of ownership and resume behavior.
3. Provenance hook: harness tools plus their tests, last so the record shape is stable while other writes change.
4. Skill packaging only after #1184 answers the research question.

## Verification

Run `make check` after each implementation step, plus the focused legs for the files touched: `check-omp-embark-title-live.py`, `watch-continuation-cases.mjs`, `check-title-gate.py`, `check-ask-in-chat.py` and the issue-body and step-name case files where they still apply. Confirm on a live Omp write that the provenance block and commit trailers still appear. Record observed results, never expected ones.
