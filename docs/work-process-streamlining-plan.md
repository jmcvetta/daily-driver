# Work-process streamlining plan

**Status:** proposed, 2026-12-05.
**Decision source:** maintainer review of the ceremony audit on 2026-12-05.
**Research companion:** [#1184](https://github.com/jmcvetta/daily-driver/issues/1184) decides skill packaging separately.
**Revision:** 2026-12-05, after review comment 7438887037: authority and recovery, conditional references, cross-harness coverage and checker scope are explicit acceptance criteria.

This plan removes repeated confirmation and hand-maintained status records. It does not change what the workflows decide, what they require approval for, or what they verify. Poetry is intentional and stays everywhere it appears today.

## Decision record

| Item | Decision |
| ---- | -------- |
| Session title | Required. Remove downstream re-confirmation only where both title denials are observed on the harness; otherwise keep a one-line pointer. |
| Workflow step numbers | Remove numbering. Keep stable step names and their order; replace the numeric-citation check with a named-reference check. |
| Empty watch reminder | Emit only when `watches` is non-empty or `dueKeys` is non-empty. |
| Status records | Derive what GitHub and the harness record from live state. Keep authored ownership, opt-out and recovery records; define authority and restart recovery per field. |
| Single-rule skills | Research first in #1184. No packaging change in this plan. |
| Named references | Load only the references the selected path needs; the harness reference stays mandatory before the first harness-specific call. |
| Provenance | One hook per harness. Verify by harness and write surface before removing any caller-side instruction. |
| Verse | Out of scope. No changes to haiku, couplets, salutations or elegies. |

## 1. Keep the title gate; stop re-confirming it

**Evidence.** The Omp denial is recorded in `skills/session-title/SKILL.md` under `When to set it` and was hit by the cited plan-authoring session on its first dispatch and GitHub write. That skill names Claude Code and Omp as harnesses with a title surface and denial; it does not assert the same for every supported harness. `skills/undertake/SKILL.md` owns `Title the session`; the check is restated in `skills/undertake/SKILL.md`, `skills/undertake/references/claim.md:16`, `skills/embark/SKILL.md` and `.omp/skills/fix-daily-driver-bugs/SKILL.md`.

**Change.** Keep the gate, the `Title the session` step, the 30-character budget and the fixed bug-triage title. Record which supported harnesses deny both the first issue comment and first dispatch before a title is set. Remove the repeated prose verification only in skills whose harness coverage is recorded; elsewhere keep a one-line pointer to `session-title` instead of deleting the reminder. Downstream steps say only what they do after the gate has been satisfied.

**Acceptance.** For each supported harness, an observed first issue comment and first dispatch are denied before the title is set and succeed after it; the observation is recorded with the harness name. No downstream skill drops its title reminder without that evidence. A harness with no title surface keeps its documented limitation and its one-line requirement.

## 2. Remove workflow step numbering

**Evidence.** Numbered step tables: `skills/undertake/SKILL.md:72-90`, `skills/epic/SKILL.md:81-89`, `skills/embark/SKILL.md:68-78`, `skills/review-cycle/SKILL.md:63-66`, `skills/stand-down/SKILL.md:66-71`. `docs/notes/0005-steps-are-cited-by-name.md:36-39` decided that numbers stay for ordering, and `:48` names `scripts/check-step-names.py` as their enforcer. That script's `:18-49` says it flags numeric citations in prose and does not check that a cited step name still exists. The wiring is in `Makefile:13,118,313-314`, `.github/ci-filters.yml:3-4`, `.github/workflows/ci.yml:76-77`, `docs/quality-controls.md:161`, `scripts/ci-select.mjs:156` and `evals/tasks/constitution/short-question-after-tool-heavy-work.yaml:181`.

**Change.** Drop the number column and numeric heading prefixes from those workflow tables; keep stable step names and their order. Replace range headings such as `6–11 — The pull-request stages` with a named section. Replace `check-step-names.py`'s numeric-citation scan with a check that every cross-file step reference resolves to a named step in its owning skill; keep the self-test discipline and update every wiring point above. Add a short decision note superseding note 0005 on this point only: names remain authoritative, numbers are gone. Numbered lists that are not workflow steps and are not cited across files, such as `session-title`'s four cuts and `conventional-commits-type`'s tests, are out of scope.

**Acceptance.** No numbered workflow step tables or numeric step citations remain in shipped skills. Cross-file references use step names alone and are checked against the owning skill's step names, with a stale-name case. `make check` passes with the replacement leg.

## 3. Emit the watch reminder only when a watch exists or a key is due

**Evidence.** `extensions/watch-continuation.mjs:6` defines the rule text injected on every turn with empty `watches` and `dueKeys`; review comment 7438887037 records the same empty reminder arriving in that session. `scripts/watch-continuation-cases.mjs:12` mirrors it, and `scripts/check-omp-embark-title-live.py:284` holds its first sentence.

**Change.** Emit the context only when `watches` is non-empty or `dueKeys` is non-empty. Keep the authority wording in the watch-owning skill and in the extension's active path. Update the cases that assert current injection behavior.

**Acceptance.** A case with both fields empty produces no reminder. An active watch or a due key still produces the rule, and existing stop and hold behavior is unchanged.

## 4. Derive status from live GitHub state

**Evidence.** `skills/undertake/references/claim.md:7-90` hand-authors branch identity, provenance and verse as the collision signal. `skills/embark/SKILL.md:183-205` posts the muster roll; `:203-205` already states that the roll records ownership, not graph status, forbids editing the epic body for wave status, and derives eligibility from the graph. `:190-192` requires a resumed coordinator to read the latest transition per task, then the claim and harness lifecycle. `:194-198` records the landing mode. `:221-231` repeats subscription, archive and record work on every wake; `:273-295` defines five landing reads and a post-merge landing record. `skills/task-worktree/SKILL.md` enforces one writer per worktree. GitHub shows PR state, not ownership surrender or archive success.

**Change.** Derive from live state only what GitHub or the harness actually records: issue-graph eligibility, PR state, and session lifecycle where exposed. Keep the authored record where it carries information those sources cannot express: the claim comment with branch identity and verse, the muster roll's ownership, replacement and retirement transitions, the `Landing: by hand` opt-out, and one-time user-facing reports. Before deleting any record, fill the authority-and-recovery table below with an authoritative source and a restart-recovery procedure for each field. Stop posting archive and landing records that only repeat an observable state. Keep all five landing reads and the rule that a successful merge call precedes any landing report.
| Field | Authority | Restart recovery |
| ---- | --------- | ---------------- |
| Branch ownership and claim | Claim comment plus latest muster transition | Read latest transition per task, then claim and harness lifecycle |
| Worker replacement, retirement, surrender | Latest muster transition; not in the graph | Read the latest transition per task |
| Claim collision | Existing claim comments | Scan claims before posting a new one |
| Wave eligibility and status | Issue graph and PR state; never the epic body | Re-read the graph |
| Archive success | Harness lifecycle where exposed; otherwise the one-time report | Read lifecycle; never infer from merge |
| Landing mode | Latest muster `Landing:` value | Read the latest muster record |

**Acceptance.** Every field above names one authority and one restart-recovery procedure before its record is removed. A competing writer remains visible. The `Landing: by hand` opt-out is still honored. All five landing checks are unchanged. No ownership or archive record is deleted without a documented recovery path, and no state is recorded twice by hand.

## 5. Load named references only on conditional paths

**Evidence.** `skills/undertake/SKILL.md:36-40`, `skills/epic/SKILL.md:35-38`, `skills/embark/SKILL.md:35-38` and `skills/issue-body/SKILL.md:54-65` require reading a named reference before each governed action. Harness references carry operations the skill file does not restate, and mandatory safety contracts live in those references. The 86 reference files total 6,620 lines.

**Change.** Keep one short checklist per skill in its `SKILL.md`. Fetch a reference only when its conditional path is taken: resume, fork, discovery, specification binding. Keep the harness reference mandatory before the first harness-specific call and name it in the checklist. List every mandatory safety contract with the action it governs; keep each contract discoverable before that action. No rule moves to a second home.

**Acceptance.** A routine path loads only the owning `SKILL.md` plus the harness reference before its first harness-specific call. Every other reference loads only on its selected conditional path. Every mandatory safety contract is discoverable before the action it governs, and no contract is removed from its current home.

## 6. One provenance hook per harness

**Evidence.** `skills/provenance/references/omp.md:11-43` appends the four-line block to every body-bearing Omp GitHub write and preserves one block per distinct `(Model, Provider, Harness, Session)` tuple; `:49-65` prepares commit trailers through `daily_driver_commit_message`. The issue opened for #1184's companion research carried the four fields. One Omp write and commit show only Omp coverage; other harnesses still compose the block from prose.

**Change.** Give each harness one tool or hook that composes the same four-line block and the same commit trailers; callers supply only the substantive body. Preserve exact field shapes, distinct-tuple deduplication, historical blocks and reviewer attribution. Before removing any caller-side instruction, demonstrate the hook on every supported harness and on every body-bearing surface: issue bodies, pull-request bodies, comments, review submissions and replies, edits that preserve historical attribution, and commit messages. Keep the caller-side instruction on any harness or surface not yet demonstrated.

**Acceptance.** For each supported harness and write surface, an observed write shows the four-line block, retains one block per distinct tuple and preserves historical blocks; reviews and edits keep prior attribution; commits carry the trailers. No caller-side provenance instruction is removed before that harness-and-surface coverage is recorded.

## Research companion

#1184 asks whether merging single-rule skills reduces total instruction cost without losing routing precision or harness coverage. Its answer decides whether a packaging change is worth an implementation issue. No skill is merged or renamed under this plan.

## Non-goals

- No change to verse in claims, issue bodies, pull-request bodies, muster rolls, epic close, or close elegies.
- No removal or relaxation of the session-title requirement.
- No change to the eight issue kinds, the `story` marker, or the body readiness tests.
- No change to approval boundaries, production and destructive-operation prohibitions, independent review, the fix-delta pass or the CI gate.
- No loss of safety-contract discoverability, ownership-recovery evidence or named-reference checks.
- This pull request publishes the plan only. Implementation follows separate issues and pull requests.

## Sequencing

1. Empty-watch reminder, title re-confirmation where enforcement is recorded, and step numbering with its named-reference check: local instruction and runtime edits with narrow checks.
2. Ownership-and-recovery table and conditional-reference contract first, then instruction edits across orchestrating skills with focused review of ownership and resume behavior.
3. Provenance hook: harness tools plus their tests, with cross-harness and write-surface coverage recorded before caller-side instructions are removed.
4. Skill packaging only after #1184 answers the research question.

## Verification

Run `make check` after each implementation step, plus the focused legs for the files touched: `check-omp-embark-title-live.py`, `watch-continuation-cases.mjs`, `check-title-gate.py`, `check-ask-in-chat.py`, the named-reference checker and the issue-body case files. Record title-gate observations per harness, ownership-recovery evidence, and provenance coverage by harness and write surface. Confirm on a live Omp write that the provenance block and commit trailers still appear. Record observed results, never expected ones.
