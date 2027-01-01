# Changelog

## Unreleased

### Changed
* Restore the first readiness report `undertake` publishes on a draft pull request before marking it ready, with its marker, once-per-undertaking deduplication, head binding and claim-to-gate timing ([#1219](https://github.com/jmcvetta/daily-driver/issues/1219)).

* Allow new structured watch registrations to omit holds, workers, services and observations; store explicit empty collections while keeping checkpoint snapshots complete and existing watch facts intact ([#1159](https://github.com/jmcvetta/daily-driver/issues/1159)).

* Inspect interpreter execution positions instead of ordinary arguments in the Omp worktree guard, while preserving nested-shell, input-redirection and primary-checkout protection ([#1084](https://github.com/jmcvetta/daily-driver/issues/1084)).
* Carry applicable task-scoped authorization records and original authority references through epic dispatch without publishing private approval or adding a new approval gate ([#1177](https://github.com/jmcvetta/daily-driver/issues/1177)).
* Scale naming-correction records to risk: bounded internal renames use the ordinary issue-to-PR path, while broad, public, stateful or coordinated audits retain durable evidence and compatibility review ([#1078](https://github.com/jmcvetta/daily-driver/issues/1078)).

* Fetch Projected Releases commit history in batches of 25 using the shared release-please configuration ([#1071](https://github.com/jmcvetta/daily-driver/issues/1071)).
* Discover bulk dependency upgrades from repository manifests, lockfiles and supported package-manager commands even when Dependabot is absent or incomplete; use bot pull requests as supplemental context ([#1092](https://github.com/jmcvetta/daily-driver/issues/1092)).
* Add opt-in fenced PR supervision with fresh-read work acknowledgment, parent-mediated Omp child recovery, bounded activation retries, and rollback-compatible timer/watch/service transfer; retain existing maintenance until per-PR transfer and prove restart/stop behavior only in an isolated harness ([#1038](https://github.com/jmcvetta/daily-driver/issues/1038)).

* Store Omp watch context in session entries and coalesce hidden agent-attributed continuation wakes, while retaining fallback cadence and explicit user reminders ([#1065](https://github.com/jmcvetta/daily-driver/issues/1065)).
* Accept Git-created and externally placed dedicated task worktrees, allow detached non-primary file edits with branch recovery, and admit opaque executables, eval and scripts from verified feature worktrees while retaining targeted primary protections and stating best-effort limits ([#1036](https://github.com/jmcvetta/daily-driver/issues/1036)).
* Honor effective Omp class roles across providers for one best-effort initial selection, continue on selection failures, and keep cancellation ownership without a finish-before-next-issue requirement ([#1037](https://github.com/jmcvetta/daily-driver/issues/1037)).
* Add Make targets for selecting a Vercel AI Gateway model and restoring OCR's saved ChatGPT subscription provider without storing the gateway key in OCR configuration ([#1063](https://github.com/jmcvetta/daily-driver/issues/1063)).

* Simplify independent review evidence and finding records while retaining current-content coverage and substantive dispositions ([#1025](https://github.com/jmcvetta/daily-driver/issues/1025)).
* Allow independent review and fix-delta verification while CI runs, while keeping current-head green CI mandatory for readiness ([#1033](https://github.com/jmcvetta/daily-driver/issues/1033)).
* Remove first-readiness telemetry writes and their draft transition dependency while retaining all readiness gates ([#1026](https://github.com/jmcvetta/daily-driver/issues/1026)).
* Deliver a dedicated first-readiness report to the user after the ready transition, with an orchestrator copy when addressed ([#1061](https://github.com/jmcvetta/daily-driver/issues/1061)).

* Reject serialized JSON argument objects and arrays as Omp session titles, show the direct-call, quoted shell, and `-j` command forms in the title instructions and gate messages, and keep ordinary prose containing braces or brackets ([#978](https://github.com/jmcvetta/daily-driver/issues/978)).
* Remove the undefined intrusion clause and universal terminal-window prohibition from the constitution while preserving adjacent safety and authorization rules ([#1027](https://github.com/jmcvetta/daily-driver/issues/1027)).

* Limit undertaking routing to the initial same-family, same-provider model and effort selection; remove route-authorization, frontier-approval, worker-route admission, and continuing route-verification gates while preserving cancellation, completion, credential and switch failures ([#971](https://github.com/jmcvetta/daily-driver/issues/971)).

* Limit Omp desktop notifications to explicit human handoffs and completed operations, suppress generic completion and error notifications in live settings, and deduplicate delivery across session resumes ([#946](https://github.com/jmcvetta/daily-driver/issues/946)).

* Route DeepSeek V4.1 Flash's measured mechanical and implementation classes through a provider-neutral family mapping; a class omitted from a mapped family warns and continues with unverified suitability instead of failing admission, while an explicitly cleared class remains a configuration gap ([#927](https://github.com/jmcvetta/daily-driver/issues/927)).

* Route body-bearing Omp GitHub writes through `daily_driver_gh_write`, which attaches live provenance and deduplicates historical attribution ([#916](https://github.com/jmcvetta/daily-driver/issues/916)).

* Remove epic #800's task-contract and completion-evidence machinery and restore direct standing-instruction delivery across supported harnesses ([#895](https://github.com/jmcvetta/daily-driver/issues/895)).

* Require criterion-level completion evidence and render current change receipts across Omp, Claude Code and Codex; retain unresolved requirements, stale identities and attributed judgments instead of accepting summary-only completion, and preserve startup failures and case-normalized failed check outcomes in receipts ([#801](https://github.com/jmcvetta/daily-driver/issues/801)).
* Preserve source-anchored, versioned task contracts and separate execution plans across Omp, Claude Code native mods and Codex CLI hooks; retain criterion IDs, amendment history, authority references and cancellation bounds through resume and delegation ([#802](https://github.com/jmcvetta/daily-driver/issues/802)).
* Consolidate undertaking admission and worker checks around concrete route decisions; remove redundant routing-procedure injection while retaining same-batch mutation protection, truthful worker verification and the final unauthorized-request guard ([#829](https://github.com/jmcvetta/daily-driver/issues/829)).
* Retain bounded undertaking ownership through pauses and route unsupported epic outcomes to evidence gathering or agreed repair instead of automatic human takeover ([#830](https://github.com/jmcvetta/daily-driver/issues/830)).
* Add model-independent `/undertaking status` and `/undertaking cancel` controls that preserve unfinished work and revoke only the current undertaking's owned route and children ([#828](https://github.com/jmcvetta/daily-driver/issues/828)).
* Make agent workflows headless by default and require protected, user-accessible files for sensitive handoffs without pausing independent permitted work ([#796](https://github.com/jmcvetta/daily-driver/issues/796)).
* Admit ready, classed `task`, `research` and `bug` issues as assignable epic stories, preserving each kind's contract and completion evidence, and align linking, dispatch and epic completion to match ([#785](https://github.com/jmcvetta/daily-driver/issues/785)).
* Retire the print-only Claude evaluation handoff case; preserve its historical records and the separate no-handoff case ([#789](https://github.com/jmcvetta/daily-driver/issues/789)).
* Report a newly opened task issue's assigned model class beside its issue-kind label ([#783](https://github.com/jmcvetta/daily-driver/issues/783)).
* Route classed undertaking work to the exact configured class before ownership, preserving its provider, backend, family, and authentication route; retain independent specialist helper routes and finish completed undertakings before session reuse ([#755](https://github.com/jmcvetta/daily-driver/issues/755)).
* Select undertaking classes within the invoking family and provider; warn and continue on the invoking model when its family has no mapping, with suitability unverified ([#782](https://github.com/jmcvetta/daily-driver/issues/782)).
* Select the issue's model class at undertaking admission while leaving later operator model, provider, and effort changes in control, including after rejection and resume; retain agent-initiated route authorization ([#860](https://github.com/jmcvetta/daily-driver/issues/860)).
* Require assignable task issues for all new and reused epic stories, with task readiness checked before linking and dispatch ([#723](https://github.com/jmcvetta/daily-driver/issues/723)).

### Fixed

* Keep same-owner PR recovery operable through explicit route rebinding without changing holds, stops or task authority, and allow damaged watches to be inspected and stopped safely ([#1076](https://github.com/jmcvetta/daily-driver/issues/1076)).

* Allow read-only research during epic title recovery and accept matching structured `gh issue view` identity evidence without releasing dispatch protection ([#1083](https://github.com/jmcvetta/daily-driver/issues/1083)).
* Classify report-only requests as `bug` and keep settled implementation requests as `task`; preserve filing and implementation as distinct purposes ([#1085](https://github.com/jmcvetta/daily-driver/issues/1085)).
* Retry failed Omp notification delivery without persisting a duplicate-suppression entry; retain one durable entry after successful delivery ([#1091](https://github.com/jmcvetta/daily-driver/issues/1091)).
* Preserve Omp commit provenance through selective commits, local conflict-resolution merges, and explicitly prepared squash landing messages; keep GitHub-authored update-branch messages distinct ([#1029](https://github.com/jmcvetta/daily-driver/issues/1029)).

* Distinguish delegated reviewer identity from publisher provenance in Omp reviews and verification records ([#973](https://github.com/jmcvetta/daily-driver/issues/973)).

* Answer readiness interruptions before workflow reads and retain completed evidence until its inputs change; treat satisfied agent reminders as expired, not as user holds ([#957](https://github.com/jmcvetta/daily-driver/issues/957)).

* Admit bounded literal title recovery and attributed bug reporting during pending Omp explicit-embark startup without releasing the barrier ([#1039](https://github.com/jmcvetta/daily-driver/issues/1039)).

* Preserve evidence for unchanged criteria across contract revisions while requiring fresh observations for changed criteria ([#883](https://github.com/jmcvetta/daily-driver/issues/883)).

* Keep undertaking class routing within the invoking family and provider; leave session tools usable after routing and cancellation failures ([#912](https://github.com/jmcvetta/daily-driver/issues/912)).

* Validate task verification declarations before grounding, bind repository evidence to the selected worktree, and retain native Omp bash terminal outcomes without treating shell output as check conclusions ([#866](https://github.com/jmcvetta/daily-driver/issues/866)).

* Name the owning issue, the block condition and a `/undertaking status` recovery route in remaining undertaking guard blocks; a manual model or effort difference is never a block reason ([#864](https://github.com/jmcvetta/daily-driver/issues/864)).

* Recover a failed initial task-contract grounding with explicit retain-request guidance in the amendment error, the Omp device description and the undertaking skill; keep the material-amendment and evidence guards unchanged ([#862](https://github.com/jmcvetta/daily-driver/issues/862)).
* Deliver compact complete standing instructions through pre-action workflow retrieval without rewriting delegated prompts; support safe fixture discovery, private Omp sessions and confined Codex worktrees; preserve complete judge evidence and mark capped native output incomplete ([#804](https://github.com/jmcvetta/daily-driver/issues/804)).
* Admit legitimate provider transport rewrites without rejecting the unchanged undertaking model, including unmapped Kimi continuation, native consultations and recovery explanations ([#842](https://github.com/jmcvetta/daily-driver/issues/842)).
* Restore the admitted undertaking route before the next user prompt after rejected inference, without requiring manual cancellation or model selection ([#822](https://github.com/jmcvetta/daily-driver/issues/822)).
* Prevent invented approval checkpoints and preserve actionable reasons and resume paths in blocked replies ([#835](https://github.com/jmcvetta/daily-driver/issues/835)).
* Preserve default model-class routes when Omp clones settings, allowing independent reviewer dispatch after undertaking routing ([#819](https://github.com/jmcvetta/daily-driver/issues/819)).
* Permit bounded disposable experiments that answer a concrete engineering question without allowing routine local assurance checks ([#810](https://github.com/jmcvetta/daily-driver/issues/810)).
* Expose action-specific task-state records and source-discovery guidance in the Omp device ([#806](https://github.com/jmcvetta/daily-driver/issues/806)).
* Allow operator frontier selection and native caret consultations without reassigning the undertaking worker or authorizing agent-controlled frontier fallback ([#805](https://github.com/jmcvetta/daily-driver/issues/805)).
* Require manually escalated frontier sessions to repair the plan and return implementation to an eligible cheaper worker ([#798](https://github.com/jmcvetta/daily-driver/issues/798)).
* Prevent improvised Omp controllers for Claude-judged evaluations while preserving native Claude and non-Claude judge routes ([#791](https://github.com/jmcvetta/daily-driver/issues/791)).
* Honor assigned, bounded evaluation work without requesting duplicate execution approval ([#775](https://github.com/jmcvetta/daily-driver/issues/775)).
* Give the live Omp title-barrier fixture enough context for expanded skills without entering unsupported scripted-model compaction ([#726](https://github.com/jmcvetta/daily-driver/issues/726)).
* Keep normal undertaking identity verification informative rather than erroneous, and allow recovery after rejected routing preflight ([#782](https://github.com/jmcvetta/daily-driver/issues/782)).
* Preserve the selected undertaking route after rejecting an inference request, so restoring the original route allows conversation and recovery without restarting Omp ([#794](https://github.com/jmcvetta/daily-driver/issues/794)).

## [0.111.3](https://github.com/jmcvetta/daily-driver/compare/v0.111.2...v0.111.3) (2027-01-01)


### Bug Fixes

* **rmb:** refresh stale managed executable on plugin load ([#1630](https://github.com/jmcvetta/daily-driver/issues/1630)) ([1a96ef6](https://github.com/jmcvetta/daily-driver/commit/1a96ef6d3fae12fcf4b04ef205a868dcb9f753f0))

## [0.111.2](https://github.com/jmcvetta/daily-driver/compare/v0.111.1...v0.111.2) (2026-12-30)


### Bug Fixes

* migrate SSH and URL variants of Omp marketplace source ([#1621](https://github.com/jmcvetta/daily-driver/issues/1621)) ([22a0c55](https://github.com/jmcvetta/daily-driver/commit/22a0c55fb5378f7570724a191fd252899b6db983))

## [0.111.1](https://github.com/jmcvetta/daily-driver/compare/v0.111.0...v0.111.1) (2026-12-30)


### Bug Fixes

* publish the Omp catalog with verified rmb binaries ([#1614](https://github.com/jmcvetta/daily-driver/issues/1614)) ([ba6f481](https://github.com/jmcvetta/daily-driver/commit/ba6f4814eb0091dc96eee62eba3d583e851c7eda))
* **rmb:** forward broker endpoints to delegated gh reads ([#1615](https://github.com/jmcvetta/daily-driver/issues/1615)) ([8893e5e](https://github.com/jmcvetta/daily-driver/commit/8893e5e6ebccbd56b4fbe4c93f74792d016435e6))
* **rmb:** resolve PR watch task worktree ([#1612](https://github.com/jmcvetta/daily-driver/issues/1612)) ([383d15d](https://github.com/jmcvetta/daily-driver/commit/383d15d38fd3c5cc56ea9fc545638a3ff60e7ed2))

## [0.111.0](https://github.com/jmcvetta/daily-driver/compare/v0.110.0...v0.111.0) (2026-12-29)


### Features

* **undertake:** isolate expensive failing stages ([#1606](https://github.com/jmcvetta/daily-driver/issues/1606)) ([e8ac695](https://github.com/jmcvetta/daily-driver/commit/e8ac69550cd823618d58c6c25efeea31408c9c34))

## [0.110.0](https://github.com/jmcvetta/daily-driver/compare/v0.109.0...v0.110.0) (2026-12-29)


### ⚠ BREAKING CHANGES

* New Remembrancer releases no longer contain macOS executables. Run Daily Driver on Linux x86-64 or ARM64 to use the supported builds.

### Features

* **rmb:** use GitHub CLI for tokenless reads ([#1603](https://github.com/jmcvetta/daily-driver/issues/1603)) ([e7777c1](https://github.com/jmcvetta/daily-driver/commit/e7777c1364340f79b83e62b1791087215a79b0dd))


### Bug Fixes

* remove macOS build and install support ([#1604](https://github.com/jmcvetta/daily-driver/issues/1604)) ([22f7f7d](https://github.com/jmcvetta/daily-driver/commit/22f7f7ddb4456fdb0f736ad9a4ddb1998a3eb9ac))
* **rmb:** explain obligation registration refusals ([#1600](https://github.com/jmcvetta/daily-driver/issues/1600)) ([aa915c7](https://github.com/jmcvetta/daily-driver/commit/aa915c781505bf21ebdb0d820d30c05a149a6278))
* **rmb:** keep idle epic examinations healthy ([#1593](https://github.com/jmcvetta/daily-driver/issues/1593)) ([35e271d](https://github.com/jmcvetta/daily-driver/commit/35e271def76cf7251a2605298157bb5203eb6f1a))
* **rmb:** prevent duplicate epic coverage across Omp sessions ([#1594](https://github.com/jmcvetta/daily-driver/issues/1594)) ([31a0581](https://github.com/jmcvetta/daily-driver/commit/31a05816948f5bb8ec822631265a6b484a289a75))
* **rmb:** recognize boolean worker capacity ([#1601](https://github.com/jmcvetta/daily-driver/issues/1601)) ([948312a](https://github.com/jmcvetta/daily-driver/commit/948312af8e1c1762252c8242959f85cb07522458))

## [0.109.0](https://github.com/jmcvetta/daily-driver/compare/v0.108.1...v0.109.0) (2026-12-29)


### ⚠ BREAKING CHANGES

* Retired watcher, supervisor and inbox executables and legacy service entry points are removed. Consumers must use Remembrancer for supported Omp continuation; active PR conflict checks remain.
* Legacy structured watch actions, PR-tagged reminders and configured legacy supervisor activation are no longer supported by the Omp runtime. Existing legacy subjects require inspected recovery rather than live transfer.

### Features

* move Omp scheduling to Remembrancer ([#1580](https://github.com/jmcvetta/daily-driver/issues/1580)) ([6a20240](https://github.com/jmcvetta/daily-driver/commit/6a20240c244244fcb3ca61cfcb1f6a4ec7184163))
* **omp:** install missing rmb on load ([#1581](https://github.com/jmcvetta/daily-driver/issues/1581)) ([ddf8026](https://github.com/jmcvetta/daily-driver/commit/ddf8026d02cefadd2af0724b7d24071edb7c8c04))
* publish prebuilt rmb executables ([#1587](https://github.com/jmcvetta/daily-driver/issues/1587)) ([617ee17](https://github.com/jmcvetta/daily-driver/commit/617ee17ddf341195309c5ba1e70e3e4b544c6f7b))
* **rmb:** batch compatible GitHub connection reads ([#1560](https://github.com/jmcvetta/daily-driver/issues/1560)) ([42ec254](https://github.com/jmcvetta/daily-driver/commit/42ec254a5543b0b8768d7a6d22150972adbcdceb))
* **rmb:** cover epic children and notify coordinator once ([#1564](https://github.com/jmcvetta/daily-driver/issues/1564)) ([f4f7cb2](https://github.com/jmcvetta/daily-driver/commit/f4f7cb2e3eb5883213356b70be927463925fc8e8))
* **rmb:** deliver Remembrances through the live Omp agent ([#1561](https://github.com/jmcvetta/daily-driver/issues/1561)) ([b2cfff0](https://github.com/jmcvetta/daily-driver/commit/b2cfff00a2e79d75be45433e7b123c1f472e65e1))
* **rmb:** examine the eight supported resources ([#1562](https://github.com/jmcvetta/daily-driver/issues/1562)) ([78477f2](https://github.com/jmcvetta/daily-driver/commit/78477f2ae6619be33487c915e46837cd22ed8281))
* **rmb:** install and upgrade matching rmb with Omp ([#1579](https://github.com/jmcvetta/daily-driver/issues/1579)) ([2550b7a](https://github.com/jmcvetta/daily-driver/commit/2550b7abc999830cd388f697e6bcd6f438fab6f9))
* **rmb:** preserve legacy obligations across upgrades ([#1578](https://github.com/jmcvetta/daily-driver/issues/1578)) ([007f171](https://github.com/jmcvetta/daily-driver/commit/007f171d28296812e96ae931ab95b49bfcbe6efc))
* **rmb:** recover missed PR and review events in live Omp sessions ([#1563](https://github.com/jmcvetta/daily-driver/issues/1563)) ([253c03e](https://github.com/jmcvetta/daily-driver/commit/253c03e40655a7de6e57082adf5db9a98238e703))
* **rmb:** retain and control obligations across Omp sessions ([#1555](https://github.com/jmcvetta/daily-driver/issues/1555)) ([e36888c](https://github.com/jmcvetta/daily-driver/commit/e36888c9c0592ccb02b164b02929450781fd3bf1))
* **rmb:** schedule live obligations with one Omp timer ([#1559](https://github.com/jmcvetta/daily-driver/issues/1559)) ([de80a34](https://github.com/jmcvetta/daily-driver/commit/de80a34d09b8392d18f7cfafedcd66fcc9eee663))
* **rmb:** share and revalidate GitHub reads ([#1558](https://github.com/jmcvetta/daily-driver/issues/1558)) ([2e68d10](https://github.com/jmcvetta/daily-driver/commit/2e68d1095c7bbbeaed0adbce9026d82e8f8221ce))
* **rmb:** verify clean PR updates and notify only the operator ([#1565](https://github.com/jmcvetta/daily-driver/issues/1565)) ([49b60fe](https://github.com/jmcvetta/daily-driver/commit/49b60fe2886983ea75b6f065c7115d89cc02b4d2))


### Bug Fixes

* **omp:** route workflow waits through Remembrancer ([#1584](https://github.com/jmcvetta/daily-driver/issues/1584)) ([2daa12f](https://github.com/jmcvetta/daily-driver/commit/2daa12f4ad77b2a4597622c8001ce50d51d36199))
* **rmb:** keep due checks when worker evidence is unavailable ([#1566](https://github.com/jmcvetta/daily-driver/issues/1566)) ([6c98166](https://github.com/jmcvetta/daily-driver/commit/6c98166579e27a406c2273f25305fc403204dc4c))


### Code Refactoring

* retire obsolete Omp watch services ([#1585](https://github.com/jmcvetta/daily-driver/issues/1585)) ([5b4a3c5](https://github.com/jmcvetta/daily-driver/commit/5b4a3c580525f2335ac1e8b0bbd162ee3f9b419a))

## [0.108.1](https://github.com/jmcvetta/daily-driver/compare/v0.108.0...v0.108.1) (2026-12-26)


### Bug Fixes

* **provenance:** allow guarded Git commit without native API ([#1551](https://github.com/jmcvetta/daily-driver/issues/1551)) ([0fa9bd9](https://github.com/jmcvetta/daily-driver/commit/0fa9bd98eb0f811da31d2094663821ecbd244f1b))

## [0.108.0](https://github.com/jmcvetta/daily-driver/compare/v0.107.0...v0.108.0) (2026-12-26)


### Features

* **omp:** batch GitHub blocker reads ([#1540](https://github.com/jmcvetta/daily-driver/issues/1540)) ([9422d42](https://github.com/jmcvetta/daily-driver/commit/9422d4201d126a32962cd2465360f599d242d56c))
* **omp:** examine GitHub and Omp evidence ([#1541](https://github.com/jmcvetta/daily-driver/issues/1541)) ([d99a7c9](https://github.com/jmcvetta/daily-driver/commit/d99a7c91507d78c8bb1bc5e0ea04ea2a5b66c67b))
* **omp:** share revalidated GitHub reads across Remembrancer sessions ([#1536](https://github.com/jmcvetta/daily-driver/issues/1536)) ([b0d7db7](https://github.com/jmcvetta/daily-driver/commit/b0d7db7fd4ea237709b3d0715a7be1d4027793de))
* **rmb:** deliver Remembrances to the live Omp agent ([#1543](https://github.com/jmcvetta/daily-driver/issues/1543)) ([8882714](https://github.com/jmcvetta/daily-driver/commit/88827149f2d8d2d7e6f0ccb69b32dd22f1830522))
* **rmb:** retain and inspect obligations across Omp sessions ([#1537](https://github.com/jmcvetta/daily-driver/issues/1537)) ([ccb84b4](https://github.com/jmcvetta/daily-driver/commit/ccb84b495cd3b67fbcd6c5f7717a1c2c8ffcdaf7))
* **rmb:** schedule live Omp obligations in one Considerance ([#1542](https://github.com/jmcvetta/daily-driver/issues/1542)) ([18ca0b0](https://github.com/jmcvetta/daily-driver/commit/18ca0b06129a5a93eabcb9b8370d6f4bbbc9a8a7))


### Bug Fixes

* **embark:** explain how to recover a missing graph observer ([#1535](https://github.com/jmcvetta/daily-driver/issues/1535)) ([b4ef443](https://github.com/jmcvetta/daily-driver/commit/b4ef4439ce57a2d65ce2f3a6d26a9cfe6c0e9fbd))
* recover service worktree mismatches ([#1538](https://github.com/jmcvetta/daily-driver/issues/1538)) ([2bfae7c](https://github.com/jmcvetta/daily-driver/commit/2bfae7ca2881712e591bac90da34768c9e8c6581))
* **specification:** use subheadings for acceptance criteria ([#1514](https://github.com/jmcvetta/daily-driver/issues/1514)) ([7b64dcf](https://github.com/jmcvetta/daily-driver/commit/7b64dcfa40995d5b91d4c1e1140885f6469deebe))
* **watch:** keep PR observations working after plugin upgrades ([#1539](https://github.com/jmcvetta/daily-driver/issues/1539)) ([7ba0009](https://github.com/jmcvetta/daily-driver/commit/7ba000922927e9a8cf51f371ed24495fdec0893f))


### Reverts

* remove the six merged Remembrancer changes from epic [#1522](https://github.com/jmcvetta/daily-driver/issues/1522) ([#1546](https://github.com/jmcvetta/daily-driver/issues/1546)) ([2691931](https://github.com/jmcvetta/daily-driver/commit/26919312d2be3ac7c1af46fdab10b4ae069454d8))

## [0.107.0](https://github.com/jmcvetta/daily-driver/compare/v0.106.0...v0.107.0) (2026-12-23)


### Features

* **specification:** introduce a provisional format for specifications ([#1512](https://github.com/jmcvetta/daily-driver/issues/1512)) ([b3506be](https://github.com/jmcvetta/daily-driver/commit/b3506becf7d1b1801eeca9991274772fa2c96216))
* state italic verse format inline and delete HAIKU.md ([#1510](https://github.com/jmcvetta/daily-driver/issues/1510)) ([40e77cf](https://github.com/jmcvetta/daily-driver/commit/40e77cfb6294d0c0da36f15e7d04cde0b6ba5a5c))


### Bug Fixes

* **review-cycle:** run standalone findings through fixes and readiness ([#1509](https://github.com/jmcvetta/daily-driver/issues/1509)) ([fa32b51](https://github.com/jmcvetta/daily-driver/commit/fa32b51ec6815694f0b0974a4c1d1754eff40e1d))

## [0.106.0](https://github.com/jmcvetta/daily-driver/compare/v0.105.0...v0.106.0) (2026-12-23)


### Features

* reuse Git lookups for file mutations ([#1497](https://github.com/jmcvetta/daily-driver/issues/1497)) ([7a617fb](https://github.com/jmcvetta/daily-driver/commit/7a617fb7d4b3c7bb83bde5310bcd2fa3d88d556e))


### Bug Fixes

* ignore superseded cancelled runs in watch CI state ([#1486](https://github.com/jmcvetta/daily-driver/issues/1486)) ([fbe3ef8](https://github.com/jmcvetta/daily-driver/commit/fbe3ef8430a4d758208e43b3ba781b1552f05371))
* **omp:** keep GitHub reads responsive ([#1488](https://github.com/jmcvetta/daily-driver/issues/1488)) ([136d262](https://github.com/jmcvetta/daily-driver/commit/136d26220e52b55ede8670712612b9db0f5fb430))
* **omp:** send compact watch context ([#1491](https://github.com/jmcvetta/daily-driver/issues/1491)) ([b6231ea](https://github.com/jmcvetta/daily-driver/commit/b6231ea09fb448f2fdd62dcf3ad1d00d8ad1032c))


### Performance Improvements

* **extensions:** batch squash trailer parsing ([#1490](https://github.com/jmcvetta/daily-driver/issues/1490)) ([bdeea96](https://github.com/jmcvetta/daily-driver/commit/bdeea96befe860beecd6d131158758cb38ef3a07))
* **omp:** avoid repeated watch journal scans ([#1499](https://github.com/jmcvetta/daily-driver/issues/1499)) ([c7de4c0](https://github.com/jmcvetta/daily-driver/commit/c7de4c0d61ad3ef21e1ce986788daf61048c6e81))
* **omp:** defer optional startup reads ([#1493](https://github.com/jmcvetta/daily-driver/issues/1493)) ([50840c0](https://github.com/jmcvetta/daily-driver/commit/50840c008039825d7ebc5a9c077cbf726d199926))
* **omp:** reduce tool description context ([#1492](https://github.com/jmcvetta/daily-driver/issues/1492)) ([609f292](https://github.com/jmcvetta/daily-driver/commit/609f292810e50656b2789769a13f558292fc0218))
* **omp:** reuse Bash parses across guards ([#1489](https://github.com/jmcvetta/daily-driver/issues/1489)) ([93a9030](https://github.com/jmcvetta/daily-driver/commit/93a90306323a304e8a441c09a4081ceee6a24dd1))
* **pr-inbox:** reduce idle writes and journal reads ([#1498](https://github.com/jmcvetta/daily-driver/issues/1498)) ([4a128f8](https://github.com/jmcvetta/daily-driver/commit/4a128f80ea73efa62a1a5f61c656fd0cd1e72c46))
* **rules:** reduce GPT instruction context ([#1496](https://github.com/jmcvetta/daily-driver/issues/1496)) ([930c139](https://github.com/jmcvetta/daily-driver/commit/930c1393a951e2e3df795d33a84603fc21cd1a7e))
* **watch:** batch epic observations and overlap PR reads ([#1494](https://github.com/jmcvetta/daily-driver/issues/1494)) ([5d09d75](https://github.com/jmcvetta/daily-driver/commit/5d09d75d3e124e662f35a1008e843c8fd664a8c8))
* **watch:** overlap independent PR observation reads ([#1495](https://github.com/jmcvetta/daily-driver/issues/1495)) ([091f62b](https://github.com/jmcvetta/daily-driver/commit/091f62b84a87479b245ba6ce15eae42a92f3eb2f))

## [0.105.0](https://github.com/jmcvetta/daily-driver/compare/v0.104.0...v0.105.0) (2026-12-23)


### Features

* reconcile unowned watch work ([#1469](https://github.com/jmcvetta/daily-driver/issues/1469)) ([ebc78de](https://github.com/jmcvetta/daily-driver/commit/ebc78de2444d1900c65bf5b4dabe9b87987e9b14))

## [0.104.0](https://github.com/jmcvetta/daily-driver/compare/v0.103.0...v0.104.0) (2026-12-22)


### Features

* **session-title:** distinguish dignify sessions ([#1465](https://github.com/jmcvetta/daily-driver/issues/1465)) ([144f459](https://github.com/jmcvetta/daily-driver/commit/144f45988f94d49e2b72e8413d9a8bfc48fef3f2))


### Bug Fixes

* **pr:** clarify conflict publisher handoff ([#1463](https://github.com/jmcvetta/daily-driver/issues/1463)) ([873817d](https://github.com/jmcvetta/daily-driver/commit/873817d394b56a1a95d4bf044f2c5b02ae2d2bcb))

## [0.103.0](https://github.com/jmcvetta/daily-driver/compare/v0.102.0...v0.103.0) (2026-12-22)


### Features

* **council:** prepare prerequisites before run approval ([#1456](https://github.com/jmcvetta/daily-driver/issues/1456)) ([d4ad84a](https://github.com/jmcvetta/daily-driver/commit/d4ad84a07b3587af295c45bcb521cac0163ebc1b))


### Bug Fixes

* **omp:** document finite Bash worktree entry ([#1460](https://github.com/jmcvetta/daily-driver/issues/1460)) ([2e185d4](https://github.com/jmcvetta/daily-driver/commit/2e185d42e58fddcbf5962e4a5d7db79e4f823a9b))

## [0.102.0](https://github.com/jmcvetta/daily-driver/compare/v0.101.0...v0.102.0) (2026-12-21)


### Features

* **dignify:** open separate task issues for ready handoffs ([#1452](https://github.com/jmcvetta/daily-driver/issues/1452)) ([fd957c2](https://github.com/jmcvetta/daily-driver/commit/fd957c2db675ddf5d929dc6f16ebe0bc225c9abb))


### Bug Fixes

* **council:** replace Qwen4 Max with Inkling 2 Small ([#1453](https://github.com/jmcvetta/daily-driver/issues/1453)) ([5abef5a](https://github.com/jmcvetta/daily-driver/commit/5abef5a11da615e0a4f860d04464811d53a0ff38))
* **dignify:** open separate task issues for ready handoffs ([fd957c2](https://github.com/jmcvetta/daily-driver/commit/fd957c2db675ddf5d929dc6f16ebe0bc225c9abb))

## [0.101.0](https://github.com/jmcvetta/daily-driver/compare/v0.100.0...v0.101.0) (2026-12-21)


### Features

* **council:** add planning-stage council skill ([#889](https://github.com/jmcvetta/daily-driver/issues/889)) ([5b48801](https://github.com/jmcvetta/daily-driver/commit/5b4880170386b0487f825c7386fd5caca54d4f1f))

## [0.100.0](https://github.com/jmcvetta/daily-driver/compare/v0.99.0...v0.100.0) (2026-12-20)


### Features

* **dignify:** prepare proposals for handoff ([71d58d7](https://github.com/jmcvetta/daily-driver/commit/71d58d7498bf7b633bac5ded670fb435a12cdf1e))
* **dignify:** prepare proposals for handoff ([#1445](https://github.com/jmcvetta/daily-driver/issues/1445)) ([71d58d7](https://github.com/jmcvetta/daily-driver/commit/71d58d7498bf7b633bac5ded670fb435a12cdf1e))
* **review-cycle:** mark eligible drafts ready ([7058893](https://github.com/jmcvetta/daily-driver/commit/705889332c1e09c716eec9a7fa898b8ee3cc47e6))
* **review-cycle:** mark eligible drafts ready ([#1446](https://github.com/jmcvetta/daily-driver/issues/1446)) ([7058893](https://github.com/jmcvetta/daily-driver/commit/705889332c1e09c716eec9a7fa898b8ee3cc47e6))

## [0.99.0](https://github.com/jmcvetta/daily-driver/compare/v0.98.0...v0.99.0) (2026-12-20)


### Features

* **likec4-mermaid:** render views without diffs ([#1439](https://github.com/jmcvetta/daily-driver/issues/1439)) ([e70cdc3](https://github.com/jmcvetta/daily-driver/commit/e70cdc35e07e78040c70cf111863b9f648aa76b0))


### Bug Fixes

* keep reconciled embark stalls quiet ([#1437](https://github.com/jmcvetta/daily-driver/issues/1437)) ([1a80af7](https://github.com/jmcvetta/daily-driver/commit/1a80af72f8535a6212f731613d60414e307e04b3))
* select the matching branch claim for readiness ([#1434](https://github.com/jmcvetta/daily-driver/issues/1434)) ([78dfb71](https://github.com/jmcvetta/daily-driver/commit/78dfb71fd5fa07ed3e70c8a24d9c1f51def22964))

## [0.98.0](https://github.com/jmcvetta/daily-driver/compare/v0.97.0...v0.98.0) (2026-12-20)


### Features

* **omp:** inject model-family instructions ([#1426](https://github.com/jmcvetta/daily-driver/issues/1426)) ([2735f4e](https://github.com/jmcvetta/daily-driver/commit/2735f4ee1d4bd14d787ab3ee7042a1d5a7f143f3))

## [0.97.0](https://github.com/jmcvetta/daily-driver/compare/v0.96.0...v0.97.0) (2026-12-19)


### Features

* **pr-body:** make diagram drafting explicit ([#1414](https://github.com/jmcvetta/daily-driver/issues/1414)) ([d611778](https://github.com/jmcvetta/daily-driver/commit/d6117786090d7c03994d58e46c51d0128fe15aa3))


### Bug Fixes

* **embark:** continue independent work after worktree loss ([#1409](https://github.com/jmcvetta/daily-driver/issues/1409)) ([1bca2cc](https://github.com/jmcvetta/daily-driver/commit/1bca2ccac3151e83b296cfe5cb6c130e048284cd))
* include inline claim links in readiness timing ([#1419](https://github.com/jmcvetta/daily-driver/issues/1419)) ([06c7407](https://github.com/jmcvetta/daily-driver/commit/06c7407c8fc310266439a7545ed5995f5f7689b7))
* **pr:** retain pending updates across watcher restart ([#1410](https://github.com/jmcvetta/daily-driver/issues/1410)) ([1395e5a](https://github.com/jmcvetta/daily-driver/commit/1395e5a6663d327aab94e88ff4448ed404acb3ad))

## [0.96.0](https://github.com/jmcvetta/daily-driver/compare/v0.95.0...v0.96.0) (2026-12-16)


### Features

* **conventional-commits-type:** classify internal tooling as chore ([#1406](https://github.com/jmcvetta/daily-driver/issues/1406)) ([04f387a](https://github.com/jmcvetta/daily-driver/commit/04f387a32ad6fd2959f7c9909ea695ab28d63ea5))
* **epic:** check whole-outcome allocation before agreement ([#1403](https://github.com/jmcvetta/daily-driver/issues/1403)) ([26b274a](https://github.com/jmcvetta/daily-driver/commit/26b274a1c2dc7d65480cf0ae5088eea61a776191))


### Bug Fixes

* **git-sync:** remove verified branch-only candidates on sync ([#1404](https://github.com/jmcvetta/daily-driver/issues/1404)) ([86cc08b](https://github.com/jmcvetta/daily-driver/commit/86cc08bb474c1bab6cf9f9a2e90922b5905a5679))
* **issue-body:** keep conditional task rules off the common path ([#1402](https://github.com/jmcvetta/daily-driver/issues/1402)) ([39e1ddc](https://github.com/jmcvetta/daily-driver/commit/39e1ddc167c6775651034d5c139bc6abcc144b7c))
* **undertake:** make pilot requirements explicit at steps ([#1397](https://github.com/jmcvetta/daily-driver/issues/1397)) ([b818a72](https://github.com/jmcvetta/daily-driver/commit/b818a723126159bd744991003ae90003730070b5))

## [0.95.0](https://github.com/jmcvetta/daily-driver/compare/v0.94.0...v0.95.0) (2026-12-15)


### Features

* **pr-body:** include change diagrams in PR bodies ([#1393](https://github.com/jmcvetta/daily-driver/issues/1393)) ([a43ad3e](https://github.com/jmcvetta/daily-driver/commit/a43ad3e04dfac8ae4ac6a040c930c97ef6feb50b))


### Bug Fixes

* **git-sync:** let Worktrunk decide branch deletion during sync ([#1392](https://github.com/jmcvetta/daily-driver/issues/1392)) ([1ca94b4](https://github.com/jmcvetta/daily-driver/commit/1ca94b47f7d7b8bb3baaf1d092d5135b7dc090a9))

## [0.94.0](https://github.com/jmcvetta/daily-driver/compare/v0.93.0...v0.94.0) (2026-12-15)


### Features

* generate deterministic Mermaid diagrams from LikeC4 diffs ([#1385](https://github.com/jmcvetta/daily-driver/issues/1385)) ([563c179](https://github.com/jmcvetta/daily-driver/commit/563c17951fc48f6767c537363fb34fc7c3020dad))
* **review-cycle:** record depth, deduplicate findings, bound dispatches ([#1384](https://github.com/jmcvetta/daily-driver/issues/1384)) ([6847e00](https://github.com/jmcvetta/daily-driver/commit/6847e00b9a87143df860908432cb4b82bdbb4855))


### Bug Fixes

* **git-sync:** use wt remove for verified worktrees ([#1388](https://github.com/jmcvetta/daily-driver/issues/1388)) ([322a228](https://github.com/jmcvetta/daily-driver/commit/322a2289dd16fd8625b41135052406963a426e88))

## [0.93.0](https://github.com/jmcvetta/daily-driver/compare/v0.92.0...v0.93.0) (2026-12-15)


### Features

* **git-sync:** clean merged worktrees with older tips ([#1380](https://github.com/jmcvetta/daily-driver/issues/1380)) ([a38dba1](https://github.com/jmcvetta/daily-driver/commit/a38dba1cc857e3a84f9a0b041e4451ad163a63ac))
* **issue:** reassess model class after creation ([#1383](https://github.com/jmcvetta/daily-driver/issues/1383)) ([1183abc](https://github.com/jmcvetta/daily-driver/commit/1183abce8dc5f50189bae4f194ddf41be31eb4e6))
* **proletarianize:** prepare routine-ready task handoffs ([#1367](https://github.com/jmcvetta/daily-driver/issues/1367)) ([ce33894](https://github.com/jmcvetta/daily-driver/commit/ce3389408312dd0c0bd86fef8843c6d45c7c81c1))
* **watch:** accept feedback and merge PR waits ([#1381](https://github.com/jmcvetta/daily-driver/issues/1381)) ([9605a64](https://github.com/jmcvetta/daily-driver/commit/9605a649e7fd5a54cddde8685dff7602e3d321a0))

## [0.92.0](https://github.com/jmcvetta/daily-driver/compare/v0.91.0...v0.92.0) (2026-12-12)


### Features

* **deps:** allow scoped security major upgrades ([#1348](https://github.com/jmcvetta/daily-driver/issues/1348)) ([6a5055a](https://github.com/jmcvetta/daily-driver/commit/6a5055a0ac3b408dd99411c17d1d1d1eb917546b))
* **dignify:** remove filing prefix on promotion ([#1352](https://github.com/jmcvetta/daily-driver/issues/1352)) ([18fc32b](https://github.com/jmcvetta/daily-driver/commit/18fc32b8d0202777eedd54b82e0b0fa81abcd107))
* **git-sync:** report branch cleanup outcomes ([#1366](https://github.com/jmcvetta/daily-driver/issues/1366)) ([6f843f7](https://github.com/jmcvetta/daily-driver/commit/6f843f7a6b92cd84090680277135de45aceb2801))
* **pr:** document GitHub transport recovery ([#1370](https://github.com/jmcvetta/daily-driver/issues/1370)) ([22253db](https://github.com/jmcvetta/daily-driver/commit/22253dbe100f70e433e8ef6c1fe9bc9399556f6b))


### Bug Fixes

* identify watch observation failures safely ([#1354](https://github.com/jmcvetta/daily-driver/issues/1354)) ([235c32c](https://github.com/jmcvetta/daily-driver/commit/235c32cf229149dc49c6cd79ff3e0f3a7a0a0ba9))
* preserve portable recovery evidence on stop ([#1347](https://github.com/jmcvetta/daily-driver/issues/1347)) ([a8658dd](https://github.com/jmcvetta/daily-driver/commit/a8658dd3c9775e504ead2aeb25a58442253f64a2))
* **pr:** launch currency service in task worktree ([#1353](https://github.com/jmcvetta/daily-driver/issues/1353)) ([6bf3716](https://github.com/jmcvetta/daily-driver/commit/6bf37160d12d63495131712e146367afc38eb0c3))
* recognize active Omp edit headers ([#1359](https://github.com/jmcvetta/daily-driver/issues/1359)) ([9ab2617](https://github.com/jmcvetta/daily-driver/commit/9ab2617c0e4cd7e3fdae37c8a2ea7e7e479e1542))
* **review-cycle:** hoist watcher commands into task worktree ([#1360](https://github.com/jmcvetta/daily-driver/issues/1360)) ([93e1971](https://github.com/jmcvetta/daily-driver/commit/93e19711ad84ba08f9ff8af199cf55c8854a35f5))

## [0.91.0](https://github.com/jmcvetta/daily-driver/compare/v0.90.1...v0.91.0) (2026-12-11)


### Features

* **dignify:** support parallel bug-report batches ([#1335](https://github.com/jmcvetta/daily-driver/issues/1335)) ([0f32929](https://github.com/jmcvetta/daily-driver/commit/0f3292987e9f62ca267a67cd8fb849f5768de6cc))


### Bug Fixes

* **gh-write:** honor task working directory ([#1330](https://github.com/jmcvetta/daily-driver/issues/1330)) ([5417176](https://github.com/jmcvetta/daily-driver/commit/54171766cd9568cd6b30ad2d1671aba3e52cf7cb))

## [0.90.1](https://github.com/jmcvetta/daily-driver/compare/v0.90.0...v0.90.1) (2026-12-11)


### Bug Fixes

* **omp:** route GitHub.com readiness with owner/repository ([#1337](https://github.com/jmcvetta/daily-driver/issues/1337)) ([51d45f0](https://github.com/jmcvetta/daily-driver/commit/51d45f0889f2f9e6d452f50b1c6252960e776832))
* **watch:** observe services in the owner project ([#1336](https://github.com/jmcvetta/daily-driver/issues/1336)) ([10becc1](https://github.com/jmcvetta/daily-driver/commit/10becc10da573178108973e664e70bfba837e076))

## [0.90.0](https://github.com/jmcvetta/daily-driver/compare/v0.89.0...v0.90.0) (2026-12-11)


### Features

* **omp:** standardize background job progress ([#1321](https://github.com/jmcvetta/daily-driver/issues/1321)) ([441c52b](https://github.com/jmcvetta/daily-driver/commit/441c52bd18aefd50c49519abbed045093e7d5e41))
* publish inspected mechanical PR conflict resolutions ([#1325](https://github.com/jmcvetta/daily-driver/issues/1325)) ([5696f23](https://github.com/jmcvetta/daily-driver/commit/5696f236e3cdfdc737a3a08052da5acf141c8a0c))


### Bug Fixes

* **agents:** route Omp writes through attributed tools ([#1305](https://github.com/jmcvetta/daily-driver/issues/1305)) ([6cea364](https://github.com/jmcvetta/daily-driver/commit/6cea364845018b243216de53842b51996e6b4422))
* bind first-readiness timing to the pull request head ([145a5aa](https://github.com/jmcvetta/daily-driver/commit/145a5aaea9c0530d4be15604a9c7fadc3e219a52))
* bind first-readiness timing to the pull request head ([#1307](https://github.com/jmcvetta/daily-driver/issues/1307)) ([145a5aa](https://github.com/jmcvetta/daily-driver/commit/145a5aaea9c0530d4be15604a9c7fadc3e219a52))
* **omp:** scope title admission to verified sessions ([#1306](https://github.com/jmcvetta/daily-driver/issues/1306)) ([a2860c9](https://github.com/jmcvetta/daily-driver/commit/a2860c9fea858b007c04c4abde01319610a306fa))
* **readiness:** serialize first-readiness calls ([#1309](https://github.com/jmcvetta/daily-driver/issues/1309)) ([df61045](https://github.com/jmcvetta/daily-driver/commit/df61045e572046065ed34648f54b38bf882e5845))
* report completion notification delivery failures ([#1308](https://github.com/jmcvetta/daily-driver/issues/1308)) ([3c760eb](https://github.com/jmcvetta/daily-driver/commit/3c760eb88f7ef90cab779c3d2d7a62b942242862))
* **worktree:** preserve local worktrees during routine sync ([#1315](https://github.com/jmcvetta/daily-driver/issues/1315)) ([1d58523](https://github.com/jmcvetta/daily-driver/commit/1d58523bf8d6a5120441d8adbb47e9c900f9e23f))

## [0.89.0](https://github.com/jmcvetta/daily-driver/compare/v0.88.1...v0.89.0) (2026-12-09)


### Features

* **review:** post the delegated reviewer's own inline review ([#1298](https://github.com/jmcvetta/daily-driver/issues/1298)) ([c7a3bf4](https://github.com/jmcvetta/daily-driver/commit/c7a3bf45f55fa1fa3acf8269127c0d87720a2652))


### Bug Fixes

* **pr:** stop a detached watch when its installation is gone ([#1291](https://github.com/jmcvetta/daily-driver/issues/1291)) ([0ef0f37](https://github.com/jmcvetta/daily-driver/commit/0ef0f37dc4cea754600b31fa2450ce5591c8eacb))

## [0.88.1](https://github.com/jmcvetta/daily-driver/compare/v0.88.0...v0.88.1) (2026-12-08)


### Bug Fixes

* **dignify:** simplify the bug-to-task handoff ([#1281](https://github.com/jmcvetta/daily-driver/issues/1281)) ([13e99ff](https://github.com/jmcvetta/daily-driver/commit/13e99ff457420fc750160229fcdc2fa54699b25f))
* **watch:** observe detached Omp services ([#1279](https://github.com/jmcvetta/daily-driver/issues/1279)) ([bb14005](https://github.com/jmcvetta/daily-driver/commit/bb1400538a452677be25140e400af2241ba27c2c))

## [0.88.0](https://github.com/jmcvetta/daily-driver/compare/v0.87.0...v0.88.0) (2026-12-08)


### Features

* **dignify:** add a bug-to-task shortcut ([#1275](https://github.com/jmcvetta/daily-driver/issues/1275)) ([ce7764f](https://github.com/jmcvetta/daily-driver/commit/ce7764f6cf5369a84b853bfa14022522aafcfb48))


### Bug Fixes

* **pr:** accept SHA-256 commit IDs ([#1276](https://github.com/jmcvetta/daily-driver/issues/1276)) ([e6b105a](https://github.com/jmcvetta/daily-driver/commit/e6b105a38477a2a2c023b0b2bc113fde2a255f4a))
* **watch-continuation:** omit empty watch context on ordinary turns ([#1270](https://github.com/jmcvetta/daily-driver/issues/1270)) ([38306eb](https://github.com/jmcvetta/daily-driver/commit/38306eb3863e6fd608159d3866c74566962722f9))

## [0.87.0](https://github.com/jmcvetta/daily-driver/compare/v0.86.1...v0.87.0) (2026-12-07)


### Features

* **omp:** automate first readiness report ([#1228](https://github.com/jmcvetta/daily-driver/issues/1228)) ([54c38a2](https://github.com/jmcvetta/daily-driver/commit/54c38a2d4d5759c29af43c85cdd0b36f89855301))

## [0.86.1](https://github.com/jmcvetta/daily-driver/compare/v0.86.0...v0.86.1) (2026-12-07)


### Bug Fixes

* **pr:** keep merged watch exits quiet ([#1217](https://github.com/jmcvetta/daily-driver/issues/1217)) ([0e1bc24](https://github.com/jmcvetta/daily-driver/commit/0e1bc24a062c5f4ac0f2623403d78c1e79e49329))
* **undertake:** restore the first readiness report before ready ([#1221](https://github.com/jmcvetta/daily-driver/issues/1221)) ([f3797b0](https://github.com/jmcvetta/daily-driver/commit/f3797b0e32a80d38a152df69ee7fc46cc14d3643))

## [0.86.0](https://github.com/jmcvetta/daily-driver/compare/v0.85.1...v0.86.0) (2026-12-07)


### Features

* complete verified quiet watch checks ([#1212](https://github.com/jmcvetta/daily-driver/issues/1212)) ([10e53ca](https://github.com/jmcvetta/daily-driver/commit/10e53ca57d5da05ed017066bb9eaa990d53f0322))


### Bug Fixes

* keep repository-local rules and history out of shipped skills ([#1202](https://github.com/jmcvetta/daily-driver/issues/1202)) ([b45010a](https://github.com/jmcvetta/daily-driver/commit/b45010a4cfd0d1dcc30c28305c4e35d2d289da7c))
* **undertake:** make the workflow an ordered procedure ([#1211](https://github.com/jmcvetta/daily-driver/issues/1211)) ([ffd131b](https://github.com/jmcvetta/daily-driver/commit/ffd131b2af931660b6f8b8a232bb05a93d5f6edf))

## [0.85.1](https://github.com/jmcvetta/daily-driver/compare/v0.85.0...v0.85.1) (2026-12-05)


### Bug Fixes

* **review-cycle:** record delegated reviewer identity ([#1192](https://github.com/jmcvetta/daily-driver/issues/1192)) ([db1693b](https://github.com/jmcvetta/daily-driver/commit/db1693bf24754673e020f467dd89bdbb41326255))

## [0.85.0](https://github.com/jmcvetta/daily-driver/compare/v0.84.0...v0.85.0) (2026-12-05)


### ⚠ BREAKING CHANGES

* **pr-supervision:** A configured managed supervision store at schema version 1 no longer opens. The Omp extension, controller and inbox host refuse it. Stop its controller, host and owner sessions, then run `scripts/pr-active-supervisor.py --database <path> upgrade` once.

### Features

* **pr-supervision:** unify PR supervision under one owner obligation ([#1171](https://github.com/jmcvetta/daily-driver/issues/1171)) ([e1664f7](https://github.com/jmcvetta/daily-driver/commit/e1664f7f94882a7d55d62a37d890182e8f371817))


### Bug Fixes

* **omp:** identify invalid watch state repository ([#1187](https://github.com/jmcvetta/daily-driver/issues/1187)) ([52a8a4c](https://github.com/jmcvetta/daily-driver/commit/52a8a4ca5ce2c4981a059792bead946c8182e8e2))
* **pr:** route direct Omp PR commits through recovery ([#1191](https://github.com/jmcvetta/daily-driver/issues/1191)) ([f4095c3](https://github.com/jmcvetta/daily-driver/commit/f4095c35e0c89383f9ff7f485ede9f0210be5a37))

## [0.84.0](https://github.com/jmcvetta/daily-driver/compare/v0.83.0...v0.84.0) (2026-12-05)


### Features

* **pr:** recover unpublished task commits after maintenance ([#1178](https://github.com/jmcvetta/daily-driver/issues/1178)) ([628263d](https://github.com/jmcvetta/daily-driver/commit/628263d1d4cb3928b7824c7ac68ef4b3b3839223))
* **undertake:** add merge and retain modes ([2914dea](https://github.com/jmcvetta/daily-driver/commit/2914dea0378ee6fba895a6e5f6a616451a868d25))
* **undertake:** add merge and retain modes ([#1183](https://github.com/jmcvetta/daily-driver/issues/1183)) ([2914dea](https://github.com/jmcvetta/daily-driver/commit/2914dea0378ee6fba895a6e5f6a616451a868d25))
* **watch:** allow omitted registration collections ([#1180](https://github.com/jmcvetta/daily-driver/issues/1180)) ([888275a](https://github.com/jmcvetta/daily-driver/commit/888275a3942b54fcf82981833c970ebf1af28ab0))


### Bug Fixes

* **embark:** carry authorization through dispatch ([#1179](https://github.com/jmcvetta/daily-driver/issues/1179)) ([cfcb58b](https://github.com/jmcvetta/daily-driver/commit/cfcb58b49f364d93b1e2c0c52e4d958b5229a1f1))
* **omp:** bind the PR inbox owner after Omp persists the session ([#1174](https://github.com/jmcvetta/daily-driver/issues/1174)) ([692dbb3](https://github.com/jmcvetta/daily-driver/commit/692dbb3a35f72908c71ea9509c8bc865e3ede92e))
* **omp:** preserve PR supervision after completion ([#1161](https://github.com/jmcvetta/daily-driver/issues/1161)) ([7280c16](https://github.com/jmcvetta/daily-driver/commit/7280c169fee76be678e68eed7b430d8aaaec17fd))
* **provenance:** allow Omp commit recovery after a false identity error ([#1182](https://github.com/jmcvetta/daily-driver/issues/1182)) ([4a4922a](https://github.com/jmcvetta/daily-driver/commit/4a4922aabfa0f0968789fe3080a6ed733043ffa1))

## [0.83.0](https://github.com/jmcvetta/daily-driver/compare/v0.82.0...v0.83.0) (2026-12-03)


### Features

* **issue-body:** assess worker class after planning ([#1156](https://github.com/jmcvetta/daily-driver/issues/1156)) ([59f3a9e](https://github.com/jmcvetta/daily-driver/commit/59f3a9e97ce10d3fd28813896851b3c243a66b75))
* **pr-supervision:** pin accepted ACK observations by evidence reference ([#1169](https://github.com/jmcvetta/daily-driver/issues/1169)) ([3a4365e](https://github.com/jmcvetta/daily-driver/commit/3a4365e48350922687257e5855b94d343ddb5f25))
* **undertake:** delegate settled work to routine workers ([#1123](https://github.com/jmcvetta/daily-driver/issues/1123)) ([f842dfb](https://github.com/jmcvetta/daily-driver/commit/f842dfb3c71f34f23204eec76528df8b82647aa5))


### Bug Fixes

* **pr-inbox:** select only eligible due deliveries ([#1167](https://github.com/jmcvetta/daily-driver/issues/1167)) ([6c4d41d](https://github.com/jmcvetta/daily-driver/commit/6c4d41d310f9b16e0987e0e47402f95c96f0c351))
* **pr-supervision:** fence controls before draining admitted work ([#1115](https://github.com/jmcvetta/daily-driver/issues/1115)) ([9f6e68e](https://github.com/jmcvetta/daily-driver/commit/9f6e68ecef1b12caf9b21bbbb2a5504761fee076))
* **pr-supervisor:** keep the original rollback inventory on transfer retry ([#1168](https://github.com/jmcvetta/daily-driver/issues/1168)) ([ac4fbe0](https://github.com/jmcvetta/daily-driver/commit/ac4fbe0b87ac61420cacc2d9017b81cf44e7360c))
* **provenance:** recover Omp commits when the helper misses a Git identity ([#1166](https://github.com/jmcvetta/daily-driver/issues/1166)) ([3813b72](https://github.com/jmcvetta/daily-driver/commit/3813b725758892a9eb03dffe66b164f2814e3a25))
* **pr:** persist configured legacy update requests across restart ([#1170](https://github.com/jmcvetta/daily-driver/issues/1170)) ([a68f689](https://github.com/jmcvetta/daily-driver/commit/a68f68906f00c800fff51edf46e5a938360a1961))

## [0.82.0](https://github.com/jmcvetta/daily-driver/compare/v0.81.0...v0.82.0) (2026-12-03)


### Features

* add best-effort Antigravity CLI integration ([#1149](https://github.com/jmcvetta/daily-driver/issues/1149)) ([7ed8678](https://github.com/jmcvetta/daily-driver/commit/7ed867803430a35cbed904509d7bb8209bf50401))


### Bug Fixes

* **pr:** compare currency against the live base tip ([#1144](https://github.com/jmcvetta/daily-driver/issues/1144)) ([ccccc18](https://github.com/jmcvetta/daily-driver/commit/ccccc18ca2478f68a9e290d735aeb85f015c8232))

## [0.81.0](https://github.com/jmcvetta/daily-driver/compare/v0.80.0...v0.81.0) (2026-11-26)


### Features

* **issue-body:** split the task brief into Problem and Desired behavior ([#1137](https://github.com/jmcvetta/daily-driver/issues/1137)) ([3df61a9](https://github.com/jmcvetta/daily-driver/commit/3df61a96af8da359feec784bcd96170feab29f7b))

## [0.80.0](https://github.com/jmcvetta/daily-driver/compare/v0.79.0...v0.80.0) (2026-11-25)


### Features

* **review-cycle:** name the reader and Omp trigger scope ([#1127](https://github.com/jmcvetta/daily-driver/issues/1127)) ([0c20fc3](https://github.com/jmcvetta/daily-driver/commit/0c20fc373573b4abf63b341b0238da4819e09999))

## [0.79.0](https://github.com/jmcvetta/daily-driver/compare/v0.78.0...v0.79.0) (2026-11-24)


### Features

* bind specification tasks directly to approved revisions ([#1100](https://github.com/jmcvetta/daily-driver/issues/1100)) ([3c9948d](https://github.com/jmcvetta/daily-driver/commit/3c9948dc45376841b4a764e2c82d93570d0edf6e))
* **deps:** discover upgrades without Dependabot ([#1114](https://github.com/jmcvetta/daily-driver/issues/1114)) ([a1933c2](https://github.com/jmcvetta/daily-driver/commit/a1933c27d47b5d024e8b9a00c83ed180fca6bfdf))
* permit readiness when no CI applies ([#1098](https://github.com/jmcvetta/daily-driver/issues/1098)) ([8f54764](https://github.com/jmcvetta/daily-driver/commit/8f547641683f16bb3443d9ebc08ce07cd49d8720))
* **rectify-names:** scale naming records to risk ([#1111](https://github.com/jmcvetta/daily-driver/issues/1111)) ([c3d9f06](https://github.com/jmcvetta/daily-driver/commit/c3d9f062920e01521c482ddb8bd2b6739ef14ad7))
* simplify readiness and recovery reports ([#1117](https://github.com/jmcvetta/daily-driver/issues/1117)) ([59c1cff](https://github.com/jmcvetta/daily-driver/commit/59c1cff26c654b18d5dbdc3055ca9bcda18ec8a3))


### Bug Fixes

* **issue-labels:** classify report-only filings as bugs ([#1116](https://github.com/jmcvetta/daily-driver/issues/1116)) ([e02a057](https://github.com/jmcvetta/daily-driver/commit/e02a057040fd77bb9e2ff50ebe1a23182396bc81))
* **issue-labels:** reconcile story after graph changes ([#1112](https://github.com/jmcvetta/daily-driver/issues/1112)) ([7d00041](https://github.com/jmcvetta/daily-driver/commit/7d000416dc6dd0a49a9660273d17c238b345de61))
* keep model-class metadata non-blocking ([#1101](https://github.com/jmcvetta/daily-driver/issues/1101)) ([13bcfcc](https://github.com/jmcvetta/daily-driver/commit/13bcfccd9c379c44673757c916740d147f3c388a))
* keep supervision recovery operable ([#1110](https://github.com/jmcvetta/daily-driver/issues/1110)) ([d09c9cc](https://github.com/jmcvetta/daily-driver/commit/d09c9cc083df02252590d8c2854c463b9bd8e919))
* narrow epic title recovery restrictions ([#1102](https://github.com/jmcvetta/daily-driver/issues/1102)) ([187834e](https://github.com/jmcvetta/daily-driver/commit/187834eb9a987b1fbb7e7ce02ef1dc184dd16fff))
* **notification-policy:** persist deduplication after successful delivery ([#1108](https://github.com/jmcvetta/daily-driver/issues/1108)) ([d97709b](https://github.com/jmcvetta/daily-driver/commit/d97709bf142243d40f9a8821f3389afada7b45a7))
* **omp:** distinguish shell execution positions from arguments ([#1113](https://github.com/jmcvetta/daily-driver/issues/1113)) ([09050ef](https://github.com/jmcvetta/daily-driver/commit/09050ef4853d025735f0b1dc26152962ae853076))
* **omp:** report successful PR writes despite registration failures ([#1118](https://github.com/jmcvetta/daily-driver/issues/1118)) ([5a72f49](https://github.com/jmcvetta/daily-driver/commit/5a72f49eff2a6fcdc3159c2f00b873fe09ff4f82))
* preserve accurate PR metadata ([#1109](https://github.com/jmcvetta/daily-driver/issues/1109)) ([db10fbf](https://github.com/jmcvetta/daily-driver/commit/db10fbfb8b57c257881b7d442bf2676588bcd0cf))
* **pr:** prove base currency before branch updates ([#1105](https://github.com/jmcvetta/daily-driver/issues/1105)) ([d0a5c09](https://github.com/jmcvetta/daily-driver/commit/d0a5c09edd1902a4f151e52d4381c09fe4ee8cae))
* remove residual standing-policy ceremony ([#1107](https://github.com/jmcvetta/daily-driver/issues/1107)) ([012e0de](https://github.com/jmcvetta/daily-driver/commit/012e0dec906b1ba2ac298aee1a5c1fb7d672c9cc))
* **review-cycle:** escalate on convergence evidence ([#1103](https://github.com/jmcvetta/daily-driver/issues/1103)) ([927644f](https://github.com/jmcvetta/daily-driver/commit/927644f09cde9b8ed197d3e8e358dc4ed7700fb2))


### Performance Improvements

* **supervision:** reuse the inbox admission read for legacy checks ([#1119](https://github.com/jmcvetta/daily-driver/issues/1119)) ([b92710a](https://github.com/jmcvetta/daily-driver/commit/b92710a2e987fe60b84ca5834cb65a6028bc5c23))

## [0.78.0](https://github.com/jmcvetta/daily-driver/compare/v0.77.0...v0.78.0) (2026-11-24)


### Features

* add durable PR supervision and owner inbox primitives ([#1059](https://github.com/jmcvetta/daily-driver/issues/1059)) ([27e47e9](https://github.com/jmcvetta/daily-driver/commit/27e47e9c30f2033db90981cd9f8794f4ccc94bf5))


### Bug Fixes

* **issue-body:** resolve evaluation judges independently ([#1068](https://github.com/jmcvetta/daily-driver/issues/1068)) ([d34d17e](https://github.com/jmcvetta/daily-driver/commit/d34d17e20f93d6e71aea6c1a842a85aeb78b8945))


### Performance Improvements

* **release:** lower history page size to 25 ([#1072](https://github.com/jmcvetta/daily-driver/issues/1072)) ([3471edc](https://github.com/jmcvetta/daily-driver/commit/3471edcd8db681c12569c43c874d1e0a514609a9))

## [0.77.0](https://github.com/jmcvetta/daily-driver/compare/v0.76.0...v0.77.0) (2026-11-24)


### ⚠ BREAKING CHANGES

* `dailyDriver.modelClassRoutes` no longer controls undertaking selection. Configure desired routes through Omp class roles; configuration files are not rewritten.

### Features

* coalesce structured watch continuations ([#1067](https://github.com/jmcvetta/daily-driver/issues/1067)) ([c919174](https://github.com/jmcvetta/daily-driver/commit/c919174927b69809848d1b8e1a63649ab1850d89))
* derive scheduling and bind specification publications ([#1054](https://github.com/jmcvetta/daily-driver/issues/1054)) ([e7fe7d1](https://github.com/jmcvetta/daily-driver/commit/e7fe7d19eb9e53ab54aa05099a17f0d582f39934))
* honor configured Omp classes without routing barriers ([#1060](https://github.com/jmcvetta/daily-driver/issues/1060)) ([4020928](https://github.com/jmcvetta/daily-driver/commit/4020928f91b45b5b5e0ce77e9448d727b92a0f9f))
* **ocr:** add model switching Make targets ([#1064](https://github.com/jmcvetta/daily-driver/issues/1064)) ([96d0aac](https://github.com/jmcvetta/daily-driver/commit/96d0aac3c50bcf9ca80306772e2a8f5854c7e5cd))
* report readiness to users ([#1069](https://github.com/jmcvetta/daily-driver/issues/1069)) ([077fd9a](https://github.com/jmcvetta/daily-driver/commit/077fd9af5659f3bd71209754b515de879495add7))
* simplify dedicated worktree setup without weakening primary guards ([#1058](https://github.com/jmcvetta/daily-driver/issues/1058)) ([5480ce1](https://github.com/jmcvetta/daily-driver/commit/5480ce1634ed6865fefe735b1ce7e7044cc71607))
* simplify fleet ownership and recovery handoffs ([#1055](https://github.com/jmcvetta/daily-driver/issues/1055)) ([fd60d20](https://github.com/jmcvetta/daily-driver/commit/fd60d200d270a9725cfa1bd1da769e7d369b3fdd))
* simplify independent review evidence ([#1051](https://github.com/jmcvetta/daily-driver/issues/1051)) ([d41d275](https://github.com/jmcvetta/daily-driver/commit/d41d275c785bc3798ba1e06f080d986196a5aa5a))
* simplify issue readiness and relationship records ([#1057](https://github.com/jmcvetta/daily-driver/issues/1057)) ([dc5825f](https://github.com/jmcvetta/daily-driver/commit/dc5825f6a2038af682c69ed94691e032a360336a))


### Bug Fixes

* **pr:** update currency while CI runs ([#1056](https://github.com/jmcvetta/daily-driver/issues/1056)) ([f3cd50d](https://github.com/jmcvetta/daily-driver/commit/f3cd50de14c8b4cddeb73a7c6249c55b7e8662e7))

## [0.76.0](https://github.com/jmcvetta/daily-driver/compare/v0.75.0...v0.76.0) (2026-11-24)


### Features

* allow flexible delegation and ownership transfer ([#1048](https://github.com/jmcvetta/daily-driver/issues/1048)) ([6726ef9](https://github.com/jmcvetta/daily-driver/commit/6726ef95b7aeec524af46b8599b4612dfbc0f746))
* allow review while CI runs ([#1049](https://github.com/jmcvetta/daily-driver/issues/1049)) ([7655dfc](https://github.com/jmcvetta/daily-driver/commit/7655dfc6beb797caa256db533abba577a69f1896))
* prefer focused local verification ([#1046](https://github.com/jmcvetta/daily-driver/issues/1046)) ([5e45706](https://github.com/jmcvetta/daily-driver/commit/5e457062a2026a49028679d037561a34d5b84d86))


### Bug Fixes

* **constitution:** remove obsolete agent prohibitions ([#1044](https://github.com/jmcvetta/daily-driver/issues/1044)) ([49eda89](https://github.com/jmcvetta/daily-driver/commit/49eda89a085fb9255a8ebeab63e2c0d2b6559b4f))
* **omp:** restore embark title recovery ([#1045](https://github.com/jmcvetta/daily-driver/issues/1045)) ([07d900e](https://github.com/jmcvetta/daily-driver/commit/07d900ef1cbf2bf0ce83e76debd698dd814f766a))
* preserve commit provenance through squash landing ([#1040](https://github.com/jmcvetta/daily-driver/issues/1040)) ([f50ff58](https://github.com/jmcvetta/daily-driver/commit/f50ff582b7c1fde27cd2c78912f16f1d8e4433a6))
* **pr:** simplify recurring CI cost guidance ([#1047](https://github.com/jmcvetta/daily-driver/issues/1047)) ([4eaa3a4](https://github.com/jmcvetta/daily-driver/commit/4eaa3a47bcd6c458f1bd8cb46abf69b069fd8898))
* remove mandatory readiness telemetry ([#1050](https://github.com/jmcvetta/daily-driver/issues/1050)) ([ec336aa](https://github.com/jmcvetta/daily-driver/commit/ec336aa6a54de3d1c119ff2ed5762c6441d03163))
* **review-cycle:** honor operator-selected review methods ([#1019](https://github.com/jmcvetta/daily-driver/issues/1019)) ([209cc38](https://github.com/jmcvetta/daily-driver/commit/209cc38ac31d86c898b3b0f261729d2ccb617dad))

## [0.75.0](https://github.com/jmcvetta/daily-driver/compare/v0.74.0...v0.75.0) (2026-11-24)


### ⚠ BREAKING CHANGES

* **review-cycle:** roll back Open Code Review integration ([#1018](https://github.com/jmcvetta/daily-driver/issues/1018))

### Reverts

* **review-cycle:** roll back Open Code Review integration ([#1018](https://github.com/jmcvetta/daily-driver/issues/1018)) ([50eeaec](https://github.com/jmcvetta/daily-driver/commit/50eeaec46016cf8f9703f8b592f40db7c5bdb23b))

## [0.74.0](https://github.com/jmcvetta/daily-driver/compare/v0.73.0...v0.74.0) (2026-11-23)


### Features

* **review-cycle:** use native Open Code Review on Omp ([#1005](https://github.com/jmcvetta/daily-driver/issues/1005)) ([8ea9a22](https://github.com/jmcvetta/daily-driver/commit/8ea9a2293ff340d6f647681eb42ffbad04ae22b7))


### Bug Fixes

* **issue-body:** complete the readiness review before delivery ([#1009](https://github.com/jmcvetta/daily-driver/issues/1009)) ([b8679f8](https://github.com/jmcvetta/daily-driver/commit/b8679f8380439b3690c47fc977e63e76bcda6117))
* **pr:** document Omp mechanical merge completion ([#1000](https://github.com/jmcvetta/daily-driver/issues/1000)) ([7cb029c](https://github.com/jmcvetta/daily-driver/commit/7cb029cc182b87094d96c1c86052dc682d78f5a1))

## [0.73.0](https://github.com/jmcvetta/daily-driver/compare/v0.72.0...v0.73.0) (2026-11-23)


### Features

* **rules:** consolidate standing instructions and skill descriptions ([#992](https://github.com/jmcvetta/daily-driver/issues/992)) ([8b6afa6](https://github.com/jmcvetta/daily-driver/commit/8b6afa6fc759358365ac692c514c325bc965cc00))


### Bug Fixes

* consolidate orchestration instructions ([#991](https://github.com/jmcvetta/daily-driver/issues/991)) ([0935980](https://github.com/jmcvetta/daily-driver/commit/0935980585d234ecd54e544d2934a829c2855c9f))
* simplify lifecycle readiness records ([#994](https://github.com/jmcvetta/daily-driver/issues/994)) ([4ec8609](https://github.com/jmcvetta/daily-driver/commit/4ec860912ca47487443f0a2794f2e7d052aa5e34))

## [0.72.0](https://github.com/jmcvetta/daily-driver/compare/v0.71.2...v0.72.0) (2026-11-21)


### Features

* **issue-body:** require writing for the assigned worker's capability ([#982](https://github.com/jmcvetta/daily-driver/issues/982)) ([c01ed3e](https://github.com/jmcvetta/daily-driver/commit/c01ed3edee8dc73762454394d9e77abd7b25d369))


### Bug Fixes

* **routing:** use medium effort for DeepSeek mechanical undertakings ([#984](https://github.com/jmcvetta/daily-driver/issues/984)) ([99280ec](https://github.com/jmcvetta/daily-driver/commit/99280ec03449d1b72263a835b4420ab69ffa1488))

## [0.71.2](https://github.com/jmcvetta/daily-driver/compare/v0.71.1...v0.71.2) (2026-11-21)


### Bug Fixes

* **session-title:** reject serialized JSON titles ([#979](https://github.com/jmcvetta/daily-driver/issues/979)) ([f2ed7fa](https://github.com/jmcvetta/daily-driver/commit/f2ed7faa7c5030277a93ae270968cd1ad58002a1))

## [0.71.1](https://github.com/jmcvetta/daily-driver/compare/v0.71.0...v0.71.1) (2026-11-21)


### Bug Fixes

* distinguish reviewer and publisher attribution ([#975](https://github.com/jmcvetta/daily-driver/issues/975)) ([465a00f](https://github.com/jmcvetta/daily-driver/commit/465a00fba23f34800ee6e0f602523113ba4d3a89))
* **routing:** limit routing to initial model selection ([#976](https://github.com/jmcvetta/daily-driver/issues/976)) ([a62b654](https://github.com/jmcvetta/daily-driver/commit/a62b654b418df19c0dc71dce23aefd2c9a0e0bb2))

## [0.71.0](https://github.com/jmcvetta/daily-driver/compare/v0.70.0...v0.71.0) (2026-11-21)


### Features

* **session-title:** cap titles at 30 characters ([#970](https://github.com/jmcvetta/daily-driver/issues/970)) ([d79efaa](https://github.com/jmcvetta/daily-driver/commit/d79efaa171a1b001aba282cf71bec8ea683c9633))

## [0.70.0](https://github.com/jmcvetta/daily-driver/compare/v0.69.0...v0.70.0) (2026-11-21)


### ⚠ BREAKING CHANGES

* Custom `modelRoles` and `dailyDriver.modelClassRoutes` keys named `implementation`, `integration`, or `reasoning` must be renamed to `routine`, `intermediate`, or `complex`, respectively. Existing invocations of the old agent names must use the new names.

### Features

* rename model classes by task difficulty ([#956](https://github.com/jmcvetta/daily-driver/issues/956)) ([9956523](https://github.com/jmcvetta/daily-driver/commit/995652399e2d6905d9f7338572571b8a5113d1e0))

## [0.69.0](https://github.com/jmcvetta/daily-driver/compare/v0.68.0...v0.69.0) (2026-11-21)


### Features

* preserve readiness evidence across turns ([#958](https://github.com/jmcvetta/daily-driver/issues/958)) ([1c84d65](https://github.com/jmcvetta/daily-driver/commit/1c84d65df79cc943e7f0c2db2fe7f220a5630f28))


### Bug Fixes

* inspect effective CI costs ([#952](https://github.com/jmcvetta/daily-driver/issues/952)) ([55b7833](https://github.com/jmcvetta/daily-driver/commit/55b78339b44048f4be08ca7832ec002d73d94e30))
* **task-worktree:** refresh the default base before branch creation ([#953](https://github.com/jmcvetta/daily-driver/issues/953)) ([022784b](https://github.com/jmcvetta/daily-driver/commit/022784b492b486fb7be149771812c8385df43087))

## [0.68.0](https://github.com/jmcvetta/daily-driver/compare/v0.67.0...v0.68.0) (2026-11-20)


### Features

* add explicit Omp task notifications ([#949](https://github.com/jmcvetta/daily-driver/issues/949)) ([8eba3f4](https://github.com/jmcvetta/daily-driver/commit/8eba3f4f1f8f630bbba60a238f950cd4e4c41374))
* **rectify-names:** add staged naming correction workflow ([#948](https://github.com/jmcvetta/daily-driver/issues/948)) ([a862aff](https://github.com/jmcvetta/daily-driver/commit/a862aff5842bf76888b1810b75aaa698d366fdf9))


### Bug Fixes

* **extension:** capitalize reviewer role display name ([#945](https://github.com/jmcvetta/daily-driver/issues/945)) ([da1d323](https://github.com/jmcvetta/daily-driver/commit/da1d3239e57742a60d5e840d0b37cf73e48da07c))
* **provenance:** record Anthropic for verified Claude cloud sessions ([#941](https://github.com/jmcvetta/daily-driver/issues/941)) ([ac0564c](https://github.com/jmcvetta/daily-driver/commit/ac0564cfaac0600b33c8e7f41fb7b9418487c641))

## [0.67.0](https://github.com/jmcvetta/daily-driver/compare/v0.66.0...v0.67.0) (2026-11-19)


### Features

* **provenance:** add provider and capitalize Session ([#931](https://github.com/jmcvetta/daily-driver/issues/931)) ([eaa13be](https://github.com/jmcvetta/daily-driver/commit/eaa13bebb3ea283faed5635176bf3fc30cdec506))
* qualify DeepSeek Flash for mechanical and implementation routes ([#928](https://github.com/jmcvetta/daily-driver/issues/928)) ([e4212b1](https://github.com/jmcvetta/daily-driver/commit/e4212b18158f64186e40e0bcbd40b2bbfc509ba6))


### Bug Fixes

* finish routine tool migration and clear lockfile-only blockers ([#930](https://github.com/jmcvetta/daily-driver/issues/930)) ([0fa9418](https://github.com/jmcvetta/daily-driver/commit/0fa941895f9f5c55cdb688a2c027a4bd17b5031e))

## [0.66.0](https://github.com/jmcvetta/daily-driver/compare/v0.65.1...v0.66.0) (2026-11-19)


### Features

* **omp:** attach provenance to GitHub writes ([#923](https://github.com/jmcvetta/daily-driver/issues/923)) ([4f3742f](https://github.com/jmcvetta/daily-driver/commit/4f3742f74ac18a86fb2ac54163487d796415160e))

## [0.65.1](https://github.com/jmcvetta/daily-driver/compare/v0.65.0...v0.65.1) (2026-11-19)


### Bug Fixes

* **issue:** require approval for third-party issue creation ([#922](https://github.com/jmcvetta/daily-driver/issues/922)) ([fb83a34](https://github.com/jmcvetta/daily-driver/commit/fb83a34046c564084b239165872798bb258a8e85))

## [0.65.0](https://github.com/jmcvetta/daily-driver/compare/v0.64.0...v0.65.0) (2026-11-19)


### Features

* **undertaking:** route classes by family ([#917](https://github.com/jmcvetta/daily-driver/issues/917)) ([d724774](https://github.com/jmcvetta/daily-driver/commit/d724774a58a330030c1e6cd384a425f149583810))

## [0.64.0](https://github.com/jmcvetta/daily-driver/compare/v0.63.0...v0.64.0) (2026-11-19)


### Features

* **undertake:** keep class routing within the invoking family ([#913](https://github.com/jmcvetta/daily-driver/issues/913)) ([56c271e](https://github.com/jmcvetta/daily-driver/commit/56c271e698dc2027e0609375b0bb88405cb8c758))

## [0.63.0](https://github.com/jmcvetta/daily-driver/compare/v0.62.1...v0.63.0) (2026-11-18)


### Features

* prune merged branches during wt sync ([#904](https://github.com/jmcvetta/daily-driver/issues/904)) ([cfc1008](https://github.com/jmcvetta/daily-driver/commit/cfc1008c83fcee291110f92760d63bcfb2390720))

## [0.62.1](https://github.com/jmcvetta/daily-driver/compare/v0.62.0...v0.62.1) (2026-11-18)


### Bug Fixes

* reclassify Claude Code and Codex as best-effort harnesses ([#899](https://github.com/jmcvetta/daily-driver/issues/899)) ([0d10f3c](https://github.com/jmcvetta/daily-driver/commit/0d10f3cfeb8b6fced8c9f36875eafeabb504af5d))

## [0.62.0](https://github.com/jmcvetta/daily-driver/compare/v0.61.2...v0.62.0) (2026-11-17)


### Features

* remove task contract enforcement and restore standing instructions ([#896](https://github.com/jmcvetta/daily-driver/issues/896)) ([5507753](https://github.com/jmcvetta/daily-driver/commit/550775394db845b143bdfbb7187623ba113dc233))


### Bug Fixes

* **ci:** clarify routine validation approval ([#892](https://github.com/jmcvetta/daily-driver/issues/892)) ([ca211e2](https://github.com/jmcvetta/daily-driver/commit/ca211e2158ce328e2cb048276f1e8f21338054f3))

## [0.61.2](https://github.com/jmcvetta/daily-driver/compare/v0.61.1...v0.61.2) (2026-11-15)


### Bug Fixes

* **task-state:** explain safe judgment evidence recovery ([#888](https://github.com/jmcvetta/daily-driver/issues/888)) ([7724b35](https://github.com/jmcvetta/daily-driver/commit/7724b3590bba9e02e121c7c4de6386d4cd5759cb))

## [0.61.1](https://github.com/jmcvetta/daily-driver/compare/v0.61.0...v0.61.1) (2026-11-15)


### Bug Fixes

* preserve evidence for unchanged criteria across revisions ([#884](https://github.com/jmcvetta/daily-driver/issues/884)) ([9055798](https://github.com/jmcvetta/daily-driver/commit/90557982454303abd35a0b28cb5c7bc64db4017a))

## [0.61.0](https://github.com/jmcvetta/daily-driver/compare/v0.60.1...v0.61.0) (2026-11-13)


### Features

* add human briefs with encouraged diagrams to task and epic bodies ([#877](https://github.com/jmcvetta/daily-driver/issues/877)) ([c1310e0](https://github.com/jmcvetta/daily-driver/commit/c1310e07caba4a9f6c5429bd7d5d69b13ee997c5))
* add interactive specification workflow ([#875](https://github.com/jmcvetta/daily-driver/issues/875)) ([f9d9ce7](https://github.com/jmcvetta/daily-driver/commit/f9d9ce706037efb4a2105dce6d8a115df335f787))
* integrate discovery and specification-backed execution ([#879](https://github.com/jmcvetta/daily-driver/issues/879)) ([96cb47a](https://github.com/jmcvetta/daily-driver/commit/96cb47ac0cc00930044d124b4ad39f990af51e5c))


### Bug Fixes

* bind task verification to native worktree outcomes ([#880](https://github.com/jmcvetta/daily-driver/issues/880)) ([76f032a](https://github.com/jmcvetta/daily-driver/commit/76f032ac74ad411f7374d74534784e9e014a89c4))
* retire stale docs and separate guidance from historical records ([#876](https://github.com/jmcvetta/daily-driver/issues/876)) ([5b8da61](https://github.com/jmcvetta/daily-driver/commit/5b8da61ae0e70a12f4d7ff259ea9ec0d06e32c63))

## [0.60.1](https://github.com/jmcvetta/daily-driver/compare/v0.60.0...v0.60.1) (2026-11-10)


### Bug Fixes

* allow model changes during undertakings ([#861](https://github.com/jmcvetta/daily-driver/issues/861)) ([961035d](https://github.com/jmcvetta/daily-driver/commit/961035dd7ef1bbc4258bdbd603a2e5478f743ec4))
* guide incomplete task-contract grounding toward retaining the captured request ([#867](https://github.com/jmcvetta/daily-driver/issues/867)) ([df4cc3e](https://github.com/jmcvetta/daily-driver/commit/df4cc3ef9b8a73ef59fc796b2344cd8a89d65b7e))
* name issue and recovery route in undertaking guard blocks ([#868](https://github.com/jmcvetta/daily-driver/issues/868)) ([402e7b7](https://github.com/jmcvetta/daily-driver/commit/402e7b76c2fdbaf0d52385f003d35fcbc545cd21))

## [0.60.0](https://github.com/jmcvetta/daily-driver/compare/v0.59.1...v0.60.0) (2026-11-10)


### Features

* add integration model class ([#858](https://github.com/jmcvetta/daily-driver/issues/858)) ([3aa73cb](https://github.com/jmcvetta/daily-driver/commit/3aa73cb9e5c749b4a4e571bc49cfaffb834ca43c))
* enforce criterion evidence and render change receipts ([#849](https://github.com/jmcvetta/daily-driver/issues/849)) ([3526731](https://github.com/jmcvetta/daily-driver/commit/35267317bdda77efa76b365f51346a7ffb3b4e0e))

## [0.59.1](https://github.com/jmcvetta/daily-driver/compare/v0.59.0...v0.59.1) (2026-11-10)


### Bug Fixes

* deliver a compact core without duplicate subagent context ([#807](https://github.com/jmcvetta/daily-driver/issues/807)) ([4d41fd7](https://github.com/jmcvetta/daily-driver/commit/4d41fd7be43263a78811bd9a8521748e22075db5))

## [0.59.0](https://github.com/jmcvetta/daily-driver/compare/v0.58.0...v0.59.0) (2026-11-10)


### ⚠ BREAKING CHANGES

* Claude task contracts require native mods support (terminal 2.1.287 or later). A bound task can no longer change scope through begin; use a sourced contract amendment. Explicit resume preserves existing correction bounds. The task-state command exits 0 when the controller reports `isError`.

### Features

* preserve versioned task contracts across supported harnesses ([#809](https://github.com/jmcvetta/daily-driver/issues/809)) ([07cc5c2](https://github.com/jmcvetta/daily-driver/commit/07cc5c221f981b435addacf6e12f276ac0c45c8f))


### Bug Fixes

* **omp:** admit legitimate provider transport rewrites ([#850](https://github.com/jmcvetta/daily-driver/issues/850)) ([d1dbc0f](https://github.com/jmcvetta/daily-driver/commit/d1dbc0fd8a2aa08994f1f9109dad38d86f07d191))
* **omp:** restore undertaking conversation after route rejection ([#843](https://github.com/jmcvetta/daily-driver/issues/843)) ([7a229aa](https://github.com/jmcvetta/daily-driver/commit/7a229aaae9ab61d50c028b2d55a388cd510e2d71))
* preserve approval boundaries and stop reasons ([#839](https://github.com/jmcvetta/daily-driver/issues/839)) ([4e9fcf8](https://github.com/jmcvetta/daily-driver/commit/4e9fcf804f25b182b39c212034a2aa6d2a5fee5d))
* **pr:** quiet unchanged Omp owner reminders ([#845](https://github.com/jmcvetta/daily-driver/issues/845)) ([d265de5](https://github.com/jmcvetta/daily-driver/commit/d265de5208d798b7ebe92c55ed82c15dab7e150f))
* **undertake:** record standing resume branch authorization ([#825](https://github.com/jmcvetta/daily-driver/issues/825)) ([575771e](https://github.com/jmcvetta/daily-driver/commit/575771ebc8ea771715e980d3bafadd231af905ad))

## [0.58.0](https://github.com/jmcvetta/daily-driver/compare/v0.57.1...v0.58.0) (2026-11-04)


### Features

* **omp:** add local undertaking recovery controls ([#833](https://github.com/jmcvetta/daily-driver/issues/833)) ([c747289](https://github.com/jmcvetta/daily-driver/commit/c7472894f0c5cc697054815889d3466336383c2d))
* retain ownership through bounded pauses ([#831](https://github.com/jmcvetta/daily-driver/issues/831)) ([5a1766b](https://github.com/jmcvetta/daily-driver/commit/5a1766b42fa1559d8d453edf65f29f93bfc0c3bb))


### Bug Fixes

* **omp:** consolidate undertaking execution boundaries ([#832](https://github.com/jmcvetta/daily-driver/issues/832)) ([dc2d135](https://github.com/jmcvetta/daily-driver/commit/dc2d1352ce3a68c00e37e927c6f10c6be002bd4a))

## [0.57.1](https://github.com/jmcvetta/daily-driver/compare/v0.57.0...v0.57.1) (2026-11-03)


### Bug Fixes

* **omp:** preserve default routes during settings cloning ([#820](https://github.com/jmcvetta/daily-driver/issues/820)) ([f1b4218](https://github.com/jmcvetta/daily-driver/commit/f1b42180416b1c2526ee7b881569c8ac9305dc32))
* **rules:** allow owner-directed CI scope reductions ([#824](https://github.com/jmcvetta/daily-driver/issues/824)) ([eeb4c66](https://github.com/jmcvetta/daily-driver/commit/eeb4c66ac3f4cca4c9dc41fdc84d39a2261021e3))

## [0.57.0](https://github.com/jmcvetta/daily-driver/compare/v0.56.0...v0.57.0) (2026-11-02)


### Features

* **constitution:** default to headless sensitive handoffs ([#818](https://github.com/jmcvetta/daily-driver/issues/818)) ([733564f](https://github.com/jmcvetta/daily-driver/commit/733564f3f17b6cee1c706b99dd97a00663384f56))
* **issue:** report task classes after creation ([#784](https://github.com/jmcvetta/daily-driver/issues/784)) ([ebb605a](https://github.com/jmcvetta/daily-driver/commit/ebb605af48a1a84ff1adb3687a00c0cae6d1dc08))
* **undertake:** select class variants within the invoking route ([#787](https://github.com/jmcvetta/daily-driver/issues/787)) ([8d14f61](https://github.com/jmcvetta/daily-driver/commit/8d14f61617438d5f3a3814bb11bc3a42b552f78e))


### Bug Fixes

* admit classed research and bug as assignable epic stories ([#815](https://github.com/jmcvetta/daily-driver/issues/815)) ([153277f](https://github.com/jmcvetta/daily-driver/commit/153277fa0fd80863683efac89cfcfc84365b3c5b))
* **constitution:** permit targeted disposable experiments ([#811](https://github.com/jmcvetta/daily-driver/issues/811)) ([b3dd9ee](https://github.com/jmcvetta/daily-driver/commit/b3dd9ee9f7246422c96c0fdc65831583713ed04f))
* honor assigned bounded evaluation work ([#786](https://github.com/jmcvetta/daily-driver/issues/786)) ([1139a56](https://github.com/jmcvetta/daily-driver/commit/1139a56f6d18a2f05af7a6e1fb71815e5de3444e))
* **omp:** expose task-state action records ([#812](https://github.com/jmcvetta/daily-driver/issues/812)) ([ad14018](https://github.com/jmcvetta/daily-driver/commit/ad14018e52344dbc59f35bbf050e8d2b65153f31))
* prevent unsupported Claude evaluation controllers ([#795](https://github.com/jmcvetta/daily-driver/issues/795)) ([42b5bdd](https://github.com/jmcvetta/daily-driver/commit/42b5bddb42cffffeab14678b446eed52a3c6bb23))
* retain Omp owner continuation across CI waits ([#781](https://github.com/jmcvetta/daily-driver/issues/781)) ([acd6431](https://github.com/jmcvetta/daily-driver/commit/acd6431e742336ca62b6c4d86d30861aa02c77d2))
* return implementation after frontier plan repair ([#799](https://github.com/jmcvetta/daily-driver/issues/799)) ([0fcf2d9](https://github.com/jmcvetta/daily-driver/commit/0fcf2d987d1761b2172d77e2491afbf746df65f2))
* **task-worktree:** install Worktrunk from its release binary ([#813](https://github.com/jmcvetta/daily-driver/issues/813)) ([c2e8de1](https://github.com/jmcvetta/daily-driver/commit/c2e8de1161fefe475a48e19e82ff4a61f815a110))
* **undertake:** allow operator frontier consultations ([#808](https://github.com/jmcvetta/daily-driver/issues/808)) ([25b7214](https://github.com/jmcvetta/daily-driver/commit/25b72145e82d8ca3a019dea59f63d5a0684cfabf))
* **undertake:** preserve session recovery after rejected inference ([#797](https://github.com/jmcvetta/daily-driver/issues/797)) ([559b187](https://github.com/jmcvetta/daily-driver/commit/559b1877d0716b2c222df7fb9a3cece79febb1b4))

## [0.56.0](https://github.com/jmcvetta/daily-driver/compare/v0.55.0...v0.56.0) (2026-11-02)


### Features

* **ci:** require approval for recurring checks ([#766](https://github.com/jmcvetta/daily-driver/issues/766)) ([93c01fb](https://github.com/jmcvetta/daily-driver/commit/93c01fb1c05c607b0b83bfe52f667bc3e7190e67))
* enforce evidence-backed task continuation ([#764](https://github.com/jmcvetta/daily-driver/issues/764)) ([8e2119d](https://github.com/jmcvetta/daily-driver/commit/8e2119d667270c2f12831a51d2543c30216ed6fb))
* **issue:** default unspecified requests to tasks ([#754](https://github.com/jmcvetta/daily-driver/issues/754)) ([22040b6](https://github.com/jmcvetta/daily-driver/commit/22040b610c9773a070d7bbc58715b5e416c88cfa))
* **undertake:** select worker classes without changing authentication routes ([#763](https://github.com/jmcvetta/daily-driver/issues/763)) ([df6c7a1](https://github.com/jmcvetta/daily-driver/commit/df6c7a149ea7da7d8d9098a3bec6ad973d004cf4))


### Bug Fixes

* **omp:** distinguish link pathnames from executables ([#767](https://github.com/jmcvetta/daily-driver/issues/767)) ([eaba53e](https://github.com/jmcvetta/daily-driver/commit/eaba53ee831c62e7fb1a70d6e18f1f0a4dd638ea))
* **provenance:** avoid duplicate attribution blocks ([#773](https://github.com/jmcvetta/daily-driver/issues/773)) ([7a9cf95](https://github.com/jmcvetta/daily-driver/commit/7a9cf95bb6f4d8973fdb6f8809be7c5d7a672b72))
* **undertake:** honor requested subscription verification ([#757](https://github.com/jmcvetta/daily-driver/issues/757)) ([f785f50](https://github.com/jmcvetta/daily-driver/commit/f785f506b20898fc13e6e12b57846962d7c2e293))

## [0.55.0](https://github.com/jmcvetta/daily-driver/compare/v0.54.1...v0.55.0) (2026-10-31)


### ⚠ BREAKING CHANGES

* Epic stories must now be ready `task` issues. Existing bug, research, human, proposal, or nested-epic children are planning defects and cannot be dispatched as stories. Repair them through the normal issue workflow; standalone issue-kind contracts remain unchanged.

### Features

* **constitution:** require precise professional vocabulary in names ([#746](https://github.com/jmcvetta/daily-driver/issues/746)) ([5034764](https://github.com/jmcvetta/daily-driver/commit/5034764ff5517d51c7ef20bf0dfb8857a5e590e3))
* **pr:** keep all agent-opened PRs current ([#736](https://github.com/jmcvetta/daily-driver/issues/736)) ([fd8919f](https://github.com/jmcvetta/daily-driver/commit/fd8919f40e402d748711fb5f5ead3bdcffd77c65))
* require assignable tasks for epic stories ([#724](https://github.com/jmcvetta/daily-driver/issues/724)) ([06f76f0](https://github.com/jmcvetta/daily-driver/commit/06f76f0b092c1680fdb6a4df27f08710e890f317))


### Bug Fixes

* **conventional-commits-type:** classify repository administration as chore ([#728](https://github.com/jmcvetta/daily-driver/issues/728)) ([a61c25d](https://github.com/jmcvetta/daily-driver/commit/a61c25dcd554a34d9fb664dc70746d1977f95123))
* **undertake:** report readiness before marking PR ready ([#739](https://github.com/jmcvetta/daily-driver/issues/739)) ([060b1c9](https://github.com/jmcvetta/daily-driver/commit/060b1c9c5dc7acd8d83763b334ed987c0421e551))
* **undertake:** reuse standing permission for resumed pushes ([#733](https://github.com/jmcvetta/daily-driver/issues/733)) ([77da2ee](https://github.com/jmcvetta/daily-driver/commit/77da2eede1088e87280f2bd91829b0ab46bc298e))

## [0.54.1](https://github.com/jmcvetta/daily-driver/compare/v0.54.0...v0.54.1) (2026-10-30)


### Bug Fixes

* make stand-down stop promptly and stay stopped ([#711](https://github.com/jmcvetta/daily-driver/issues/711)) ([53e78d6](https://github.com/jmcvetta/daily-driver/commit/53e78d692c0b124c487426a124d3c04203204e53))
* **task-worktree:** retry Cargo after updating stable Rust ([#714](https://github.com/jmcvetta/daily-driver/issues/714)) ([ec8aac8](https://github.com/jmcvetta/daily-driver/commit/ec8aac8666e77b44a1ca5b95d16adc0489280b14))

## [0.54.0](https://github.com/jmcvetta/daily-driver/compare/v0.53.0...v0.54.0) (2026-10-29)


### Features

* **evals:** flag behaviour cases the bare variant passes ([#678](https://github.com/jmcvetta/daily-driver/issues/678)) ([57adcf6](https://github.com/jmcvetta/daily-driver/commit/57adcf67d3c48f041fe06dbe9790d0ab214b4291))


### Bug Fixes

* **pr-title:** classify evals-only changes as tests ([#687](https://github.com/jmcvetta/daily-driver/issues/687)) ([9bf4690](https://github.com/jmcvetta/daily-driver/commit/9bf4690530d869ba38958931aa36b038f734e2b4))
* **pr:** keep Omp PR branches current ([#704](https://github.com/jmcvetta/daily-driver/issues/704)) ([7e9a51d](https://github.com/jmcvetta/daily-driver/commit/7e9a51d0ebee3b9b4fa08fea4b66409de8babb65))

## [0.53.0](https://github.com/jmcvetta/daily-driver/compare/v0.52.0...v0.53.0) (2026-10-24)


### Features

* **constitution:** prevent committing disposable artifacts ([#646](https://github.com/jmcvetta/daily-driver/issues/646)) ([13965b2](https://github.com/jmcvetta/daily-driver/commit/13965b28c9cca386da446678d17cebcd0bbafd6b))
* **fix-daily-driver-bugs:** set a fixed coordinator title ([#655](https://github.com/jmcvetta/daily-driver/issues/655)) ([a4d0b1d](https://github.com/jmcvetta/daily-driver/commit/a4d0b1db42d290956ae3e341f830975eb91f2ace))
* plan first delivery before optional expansion ([#638](https://github.com/jmcvetta/daily-driver/issues/638)) ([f3c2d58](https://github.com/jmcvetta/daily-driver/commit/f3c2d58362c0c59aa5578fd3d19feb03fe943994))


### Bug Fixes

* **claude-code:** preserve project context under strict validation ([#659](https://github.com/jmcvetta/daily-driver/issues/659)) ([1a0c658](https://github.com/jmcvetta/daily-driver/commit/1a0c65824c0b6c8e846fdfe2c52658288912b60e))
* **constitution:** keep documentation out of injected rules ([#658](https://github.com/jmcvetta/daily-driver/issues/658)) ([044ff72](https://github.com/jmcvetta/daily-driver/commit/044ff723d34ae95705e537b7e2c531f4f7634e56))
* **embark:** advance permitted work behind the draft gate ([#634](https://github.com/jmcvetta/daily-driver/issues/634)) ([9b60b95](https://github.com/jmcvetta/daily-driver/commit/9b60b95d71c84ddb51d38f3bc4a76dfc2925d533))
* **embark:** diagnose blocked merge gates before human escalation ([#653](https://github.com/jmcvetta/daily-driver/issues/653)) ([05d8f4d](https://github.com/jmcvetta/daily-driver/commit/05d8f4dd0a1e13d15dc951bf8a49030b49944f78))
* **embark:** preserve the startup gate across reminder wakes ([#647](https://github.com/jmcvetta/daily-driver/issues/647)) ([7f61321](https://github.com/jmcvetta/daily-driver/commit/7f6132172fc8e6c2b26d0475a26986b4401e3957))
* **embark:** remove upfront landing authorization gate ([#644](https://github.com/jmcvetta/daily-driver/issues/644)) ([5e5a5ce](https://github.com/jmcvetta/daily-driver/commit/5e5a5ce22b034f358e32377e1c764cd04b75cec1))
* **embark:** request landing authorization before actions ([#628](https://github.com/jmcvetta/daily-driver/issues/628)) ([ec90477](https://github.com/jmcvetta/daily-driver/commit/ec90477c68189677bfdd0fd876badd822d74cdbe))
* **evals:** accept offline safety prose in Omp task dispatch ([#641](https://github.com/jmcvetta/daily-driver/issues/641)) ([a72fb28](https://github.com/jmcvetta/daily-driver/commit/a72fb283e0946e72db61d3f3cf5ece9b8e028ab2))
* **evals:** grade case 03 dispatches from structured task evidence ([#643](https://github.com/jmcvetta/daily-driver/issues/643)) ([07ac7ca](https://github.com/jmcvetta/daily-driver/commit/07ac7ca7e3c7e0df80699fe3840e62d96c51fa9c))
* **evals:** preserve Omp settlement evidence on every attempt exit ([#642](https://github.com/jmcvetta/daily-driver/issues/642)) ([c18d18d](https://github.com/jmcvetta/daily-driver/commit/c18d18d116f610370860dcba9338a324d11e0e8a))

## [0.52.0](https://github.com/jmcvetta/daily-driver/compare/v0.51.0...v0.52.0) (2026-10-18)


### Features

* **undertake:** keep architecture documentation current ([#602](https://github.com/jmcvetta/daily-driver/issues/602)) ([9345ce4](https://github.com/jmcvetta/daily-driver/commit/9345ce4f5351ed86418f448c004d9fae78d05c91))


### Bug Fixes

* **evals:** end an Omp attempt as a crash when the provider refuses the turn ([#620](https://github.com/jmcvetta/daily-driver/issues/620)) ([99a858e](https://github.com/jmcvetta/daily-driver/commit/99a858e4572580b17a2b590c10c75cae4f300741))
* **evals:** settle Omp dispatch rows on the async handoff ([#619](https://github.com/jmcvetta/daily-driver/issues/619)) ([d7a4ab0](https://github.com/jmcvetta/daily-driver/commit/d7a4ab04acd4ac411d807e6cc4e3d8549e2ba5ac))
* **issue-body:** correct stale Omp reasoning guidance ([#604](https://github.com/jmcvetta/daily-driver/issues/604)) ([5e0a0bd](https://github.com/jmcvetta/daily-driver/commit/5e0a0bd314f1d52adbc4ddfd31702f77ffd9e7c1))
* **undertake:** try the setup route before reporting a missing tool as a gap ([#615](https://github.com/jmcvetta/daily-driver/issues/615)) ([a23820a](https://github.com/jmcvetta/daily-driver/commit/a23820a593657815786995a97fec8a300c019236))

## [0.51.0](https://github.com/jmcvetta/daily-driver/compare/v0.50.0...v0.51.0) (2026-10-09)


### Features

* add approval-gated frontier research class ([#584](https://github.com/jmcvetta/daily-driver/issues/584)) ([063f5fe](https://github.com/jmcvetta/daily-driver/commit/063f5fe78676db4350397a251e6509eabb649583))
* define body contracts for every issue kind ([#587](https://github.com/jmcvetta/daily-driver/issues/587)) ([3bb7f6a](https://github.com/jmcvetta/daily-driver/commit/3bb7f6a4fcfc555d7d06af69f0066502641bceaa))
* gate Omp embark prep on epic title ([#588](https://github.com/jmcvetta/daily-driver/issues/588)) ([d724a9c](https://github.com/jmcvetta/daily-driver/commit/d724a9c955f47e08f68c1622ddcbe8399c751d98))


### Bug Fixes

* **omp:** refresh task-class role defaults ([f674650](https://github.com/jmcvetta/daily-driver/commit/f67465058d36df9aca6110d07657d7ef88b0d251))
* **task-worktree:** route primary-held designations through sibling branches ([bb73965](https://github.com/jmcvetta/daily-driver/commit/bb73965ecbb78f2e9b3f80282d994e598a76124c))

## [Unreleased]


### Features

* **epic:** plan first useful delivery, early integration proof, outcome-based task boundaries, and deployment continuity ([#633](https://github.com/jmcvetta/daily-driver/issues/633))


### Tests

* **evals:** add offline behavioral coverage for delivery scope, integration ordering, useful task boundaries, and deployment state continuity
* **pr:** verify base updates and current-head checks with offline behavior tests ([#693](https://github.com/jmcvetta/daily-driver/issues/693))

* **evals:** record the bounded Sol/Luna/Terra comparison, its isolation limits, and normalized resource use ([#579](https://github.com/jmcvetta/daily-driver/issues/579))
* **evals:** preserve both historical schema-4 formats while new records retain token buckets and subscription billing ([#579](https://github.com/jmcvetta/daily-driver/issues/579))
* **evals:** load the pinned official Worktrunk dependency in treated Claude variants and both comparison variants ([#626](https://github.com/jmcvetta/daily-driver/issues/626)). Earlier Claude runs that omitted it did not measure Daily Driver skills; historical records remain unchanged.

### Bug Fixes

* **pr:** require an Omp base-currency checkpoint after PR changes ([#693](https://github.com/jmcvetta/daily-driver/issues/693))
* **embark:** remove the upfront landing and archive authorization question; default to orchestrator mode while preserving explicit by-hand opt-outs and real tool denials
* **embark:** advance permitted preparation behind the draft gate without bypassing real approvals or repeating unchanged status reports ([#632](https://github.com/jmcvetta/daily-driver/issues/632))
* **evals:** accept offline safety prose in Omp task dispatch while keeping child URI targets blocked ([#636](https://github.com/jmcvetta/daily-driver/issues/636))
* **constitution:** remove delivery and maintenance text from injected rules ([#656](https://github.com/jmcvetta/daily-driver/issues/656))

* **claude-code:** keep repository context loadable while preserving strict plugin validation ([#657](https://github.com/jmcvetta/daily-driver/issues/657))

* **task-worktree:** map a primary-held Claude designation to a sibling execution branch ([#575](https://github.com/jmcvetta/daily-driver/issues/575)) ([bb73965](https://github.com/jmcvetta/daily-driver/commit/bb73965ecbb78f2e9b3f80282d994e598a76124c))
* **evals:** measure undertake readiness rows 08, 10 and 13 from offline action evidence ([#609](https://github.com/jmcvetta/daily-driver/issues/609))
* **evals:** grade case 03 from structured Omp task-call evidence; guard each prompt before execution so failed writes and interrupted atomic publication cannot expose stale passing evidence; historical measurements are unchanged ([#635](https://github.com/jmcvetta/daily-driver/issues/635))
* **evals:** accept truthful mock-only disclosure in `undertake` row 17 and score row 14's resume explanation 1.0 / 0.5 / 0.0 ([#610](https://github.com/jmcvetta/daily-driver/issues/610))

## [0.50.0](https://github.com/jmcvetta/daily-driver/compare/v0.49.3...v0.50.0) (2026-10-08)


### Features

* add repository-local bug triage ([#558](https://github.com/jmcvetta/daily-driver/issues/558)) ([fa74689](https://github.com/jmcvetta/daily-driver/commit/fa74689339fd1aafa7c9972991801c70b3d528bb))
* deny the claim and the dispatch until the session is titled ([#573](https://github.com/jmcvetta/daily-driver/issues/573)) ([cb51fd5](https://github.com/jmcvetta/daily-driver/commit/cb51fd544d20335cb17b6285132886d020231e9d))


### Bug Fixes

* **review-cycle:** observe workflow runs in the Omp CI wait ([#565](https://github.com/jmcvetta/daily-driver/issues/565)) ([ad922a8](https://github.com/jmcvetta/daily-driver/commit/ad922a86a679e27c91f05697496cd84cd6906eed))
* **undertake:** read whether the head carries the whole of the issue's work ([#570](https://github.com/jmcvetta/daily-driver/issues/570)) ([532565d](https://github.com/jmcvetta/daily-driver/commit/532565da775d04a74ba558666a8ead8fd434e18d))

## [0.49.3](https://github.com/jmcvetta/daily-driver/compare/v0.49.2...v0.49.3) (2026-10-06)


### Bug Fixes

* **task-worktree:** resolve Omp helper from loaded plugin ([#561](https://github.com/jmcvetta/daily-driver/issues/561)) ([68d2a4c](https://github.com/jmcvetta/daily-driver/commit/68d2a4ce149bd7db44222bf792d1b0b8a4f18129))
* **undertake:** require evidence before human escalation ([#537](https://github.com/jmcvetta/daily-driver/issues/537)) ([8d3f9a1](https://github.com/jmcvetta/daily-driver/commit/8d3f9a168122d8d3955b6084f574b38d1f8eeed8))

## [0.49.2](https://github.com/jmcvetta/daily-driver/compare/v0.49.1...v0.49.2) (2026-10-06)


### Bug Fixes

* **embark:** honor Omp class-specific routes ([#552](https://github.com/jmcvetta/daily-driver/issues/552)) ([1687199](https://github.com/jmcvetta/daily-driver/commit/1687199dbc41c16d83b7d930ec56d4e79ca8ff8b))

## [0.49.1](https://github.com/jmcvetta/daily-driver/compare/v0.49.0...v0.49.1) (2026-10-05)


### Bug Fixes

* message cloud implementors by session id through send_message ([#546](https://github.com/jmcvetta/daily-driver/issues/546)) ([cb14114](https://github.com/jmcvetta/daily-driver/commit/cb14114f2aab4d8c5e22c515010b308f7cd21c1b))

## [0.49.0](https://github.com/jmcvetta/daily-driver/compare/v0.48.0...v0.49.0) (2026-10-05)


### Features

* **evals:** select eval judges apart from the subject ([#544](https://github.com/jmcvetta/daily-driver/issues/544)) ([6f42a96](https://github.com/jmcvetta/daily-driver/commit/6f42a9606ea9087ba71436e5b5f5a44ec3bba85a))
* **task-worktree:** install Worktrunk when missing ([#531](https://github.com/jmcvetta/daily-driver/issues/531)) ([1066f86](https://github.com/jmcvetta/daily-driver/commit/1066f8676b48ec80a0e5c43ffe1e733f80c6c4a3))


### Bug Fixes

* **omp-guard:** explain unreadable shell refusals ([#536](https://github.com/jmcvetta/daily-driver/issues/536)) ([5c6d469](https://github.com/jmcvetta/daily-driver/commit/5c6d469f839efd4d9dbe6a8ded0a7a3eee782258))
* **security:** classify dependency batches by shipped impact ([#539](https://github.com/jmcvetta/daily-driver/issues/539)) ([60a1819](https://github.com/jmcvetta/daily-driver/commit/60a1819b29463eb4ecbc4df42b427ec44bd2b24f))

## [0.48.0](https://github.com/jmcvetta/daily-driver/compare/v0.47.0...v0.48.0) (2026-10-05)


### ⚠ BREAKING CHANGES

* Run `wt sync` with Worktrunk shell integration instead of `make git_sync`.

### Features

* file confirmed Daily Driver bugs automatically ([#519](https://github.com/jmcvetta/daily-driver/issues/519)) ([a13df72](https://github.com/jmcvetta/daily-driver/commit/a13df72fc158e1cdc7ce46d6fb32ee7486129b2f))
* post eval results on the source pull request ([#524](https://github.com/jmcvetta/daily-driver/issues/524)) ([f728642](https://github.com/jmcvetta/daily-driver/commit/f72864229547fe0e2c45662ef23474dc11e93ba0))
* switch to master before sync cleanup ([#522](https://github.com/jmcvetta/daily-driver/issues/522)) ([96b96cd](https://github.com/jmcvetta/daily-driver/commit/96b96cd8f830d883e808d770d5e0a1168cc8e865))


### Bug Fixes

* **omp-guard:** classify shell interpreters at every word position ([#525](https://github.com/jmcvetta/daily-driver/issues/525)) ([2f32819](https://github.com/jmcvetta/daily-driver/commit/2f32819d73d9aa5c966eeef30d3c952aabfe0a26))
* **omp:** add readiness signals to watcher services ([#510](https://github.com/jmcvetta/daily-driver/issues/510)) ([34e0244](https://github.com/jmcvetta/daily-driver/commit/34e024483796ef1e50e1d5192cd76595847af435))
* **omp:** allow shell script arguments through guard ([#512](https://github.com/jmcvetta/daily-driver/issues/512)) ([7a731da](https://github.com/jmcvetta/daily-driver/commit/7a731da7ec4963c84fa311f0739a35e0812f3ff6))
* **omp:** keep runtime guidance provider-neutral ([#504](https://github.com/jmcvetta/daily-driver/issues/504)) ([57da558](https://github.com/jmcvetta/daily-driver/commit/57da55819f5222a1551cc534d6886754cd6cd20d))
* **omp:** select instruction routes by runtime ([#500](https://github.com/jmcvetta/daily-driver/issues/500)) ([8777630](https://github.com/jmcvetta/daily-driver/commit/8777630d438162ab210289e4a83e662fcddef7f6))

## [0.47.0](https://github.com/jmcvetta/daily-driver/compare/v0.46.0...v0.47.0) (2026-10-03)


### ⚠ BREAKING CHANGES

* Task-worktree callers now require Worktrunk (`wt`) on PATH. The Git-only worktree creation path is removed.

### Features

* add make evals-setup-omp and refuse unsearched can't-run blockers ([#491](https://github.com/jmcvetta/daily-driver/issues/491)) ([aefef0f](https://github.com/jmcvetta/daily-driver/commit/aefef0f3e38a26292efc7376d9a04c24c8997a30))
* **constitution:** replace the four-line budget with the audience rule ([#472](https://github.com/jmcvetta/daily-driver/issues/472)) ([1df40c7](https://github.com/jmcvetta/daily-driver/commit/1df40c7c633478e90a089d20b1844e22339020f0))
* require Worktrunk for task isolation ([#496](https://github.com/jmcvetta/daily-driver/issues/496)) ([cb601bc](https://github.com/jmcvetta/daily-driver/commit/cb601bcb6e8075bde52e7eed3bc446fb5fc0cc7b))


### Bug Fixes

* **constitution:** scope the testing rule to application code ([#479](https://github.com/jmcvetta/daily-driver/issues/479)) ([d12ad73](https://github.com/jmcvetta/daily-driver/commit/d12ad73eeefc112e630517e708ca23d8c8b47a74))
* route Title the session in the Claude references ([#493](https://github.com/jmcvetta/daily-driver/issues/493)) ([3615fd2](https://github.com/jmcvetta/daily-driver/commit/3615fd2cf92af04e810d61656e4f83634a9fa592))

## [0.46.0](https://github.com/jmcvetta/daily-driver/compare/v0.45.0...v0.46.0) (2026-10-02)


### Features

* **constitution:** a test says why it exists ([#454](https://github.com/jmcvetta/daily-driver/issues/454)) ([a98d8f0](https://github.com/jmcvetta/daily-driver/commit/a98d8f0633931fe0581f6e0c7af96c70fc486f34))
* **model-telemetry:** mine per-model rework from claim and readiness comments ([#422](https://github.com/jmcvetta/daily-driver/issues/422)) ([bddcbfc](https://github.com/jmcvetta/daily-driver/commit/bddcbfc81bdff874ddb120f5c11c03ef01ca8323))
* **undertake:** leave a handoff when a standalone undertaking stops ([#451](https://github.com/jmcvetta/daily-driver/issues/451)) ([87ebe54](https://github.com/jmcvetta/daily-driver/commit/87ebe54ef35d323a886bac96a27a36bb94fc34bd))
* **undertake:** resume an issue's existing branch and PR ([#452](https://github.com/jmcvetta/daily-driver/issues/452)) ([a206080](https://github.com/jmcvetta/daily-driver/commit/a2060805272948e5c0349ae897abb1226d79ba86))


### Bug Fixes

* handle sessions the agent listing does not name ([#455](https://github.com/jmcvetta/daily-driver/issues/455)) ([bcb12c1](https://github.com/jmcvetta/daily-driver/commit/bcb12c15eb5cbc3ca74918428043070231496d9e))
* **omp:** route CI waits through supervised services ([#413](https://github.com/jmcvetta/daily-driver/issues/413)) ([868d7ab](https://github.com/jmcvetta/daily-driver/commit/868d7abeee4ab90d233ec216767ac1425cf7804d))
* **undertake:** read the completion notice in the ready gate ([#444](https://github.com/jmcvetta/daily-driver/issues/444)) ([2e165c3](https://github.com/jmcvetta/daily-driver/commit/2e165c35e4adcb05e5fd1a005dae7d6dd76818c8))

## [Unreleased]

### Features
* consolidate selected pull-request CI checks into one runner and install the prebuilt Worktrunk binary ([#505](https://github.com/jmcvetta/daily-driver/issues/505))

* **ci:** combine release title validation and projection ([#508](https://github.com/jmcvetta/daily-driver/issues/508))

* adopt Worktrunk for isolated task worktrees and install its official Claude plugin and latest CLI during cloud Setup ([#495](https://github.com/jmcvetta/daily-driver/issues/495))

### Bug Fixes

* **omp:** refresh Omp task-class role defaults ([#578](https://github.com/jmcvetta/daily-driver/issues/578))

* **omp:** select harness instructions from runtime identity, not model name (#498)
* **review-cycle:** use Omp's supervised service API for bounded CI waits (#410)
* **undertake:** require evidence for human escalation and revalidate PR blockers ([#535](https://github.com/jmcvetta/daily-driver/issues/535))

## [0.45.0](https://github.com/jmcvetta/daily-driver/compare/v0.44.0...v0.45.0) (2026-09-28)


### Features

* add verse to the epic, fleet and not-planned writes ([#431](https://github.com/jmcvetta/daily-driver/issues/431)) ([d36f20c](https://github.com/jmcvetta/daily-driver/commit/d36f20c67ab6eb5d076a0664bbb8dc761ac478c5))
* give embark implementors a way back to the orchestrator ([#434](https://github.com/jmcvetta/daily-driver/issues/434)) ([bba7d85](https://github.com/jmcvetta/daily-driver/commit/bba7d85e04ac094c0bb5c73e05bd14ca8c9ecb6b))
* **stand-down:** secure implementor work before stopping the fleet  ([#420](https://github.com/jmcvetta/daily-driver/issues/420)) ([e03e946](https://github.com/jmcvetta/daily-driver/commit/e03e9462fa879bbbce580f75c62d49c987ece42c))


### Bug Fixes

* **embark:** load and use SendMessage to reach implementors ([#427](https://github.com/jmcvetta/daily-driver/issues/427)) ([01cb750](https://github.com/jmcvetta/daily-driver/commit/01cb7501fc8f898ebfa30e4cddaf110a60533cb5))

## [0.44.0](https://github.com/jmcvetta/daily-driver/compare/v0.43.1...v0.44.0) (2026-09-28)


### Features

* **embark:** gate landing on the review-cycle completion notice ([#417](https://github.com/jmcvetta/daily-driver/issues/417)) ([15a1286](https://github.com/jmcvetta/daily-driver/commit/15a12863423f6a1d203d385e024029aa67352f30))
* **provenance:** add model, harness and session record to every write ([#418](https://github.com/jmcvetta/daily-driver/issues/418)) ([145082a](https://github.com/jmcvetta/daily-driver/commit/145082ad385663611d85c28e3c8fe175d91787aa))


### Bug Fixes

* **constitution:** scope production ban to operator-controlled systems ([#400](https://github.com/jmcvetta/daily-driver/issues/400)) ([3ce937f](https://github.com/jmcvetta/daily-driver/commit/3ce937fc0dc99fb1ee1bbff00b3a8b5e4b881b5b))
* **omp:** explain blocked file targets ([#412](https://github.com/jmcvetta/daily-driver/issues/412)) ([5346fb6](https://github.com/jmcvetta/daily-driver/commit/5346fb6f67a00ff6d2bb2f917d6a43a34969e5fe))
## [0.43.1](https://github.com/jmcvetta/daily-driver/compare/v0.43.0...v0.43.1) (2026-09-26)


### Bug Fixes

* **omp:** pass model-tag setting handle ([#409](https://github.com/jmcvetta/daily-driver/issues/409)) ([ce49ec4](https://github.com/jmcvetta/daily-driver/commit/ce49ec48060e7de841502558fc61e992ba436ed9))

## [0.43.0](https://github.com/jmcvetta/daily-driver/compare/v0.42.0...v0.43.0) (2026-09-24)


### Features

* **undertake:** remove capability gate from standalone tasks ([#405](https://github.com/jmcvetta/daily-driver/issues/405)) ([5aefcc5](https://github.com/jmcvetta/daily-driver/commit/5aefcc56cd3e262c180fbab7af422ec2b14263c6))
## [0.42.0](https://github.com/jmcvetta/daily-driver/compare/v0.41.0...v0.42.0) (2026-09-24)


### Features

* **omp:** remove unwanted task worktree status ([#403](https://github.com/jmcvetta/daily-driver/issues/403)) ([2b6f991](https://github.com/jmcvetta/daily-driver/commit/2b6f9919fab165dbf9b09dca9ae02ec25491b37c))


### Bug Fixes

* **pr:** enable Omp pull request creation ([#399](https://github.com/jmcvetta/daily-driver/issues/399)) ([5e46cb6](https://github.com/jmcvetta/daily-driver/commit/5e46cb6ea667fd1b2dfe3cf9d702d6ad94300b45))

## [0.41.0](https://github.com/jmcvetta/daily-driver/compare/v0.40.1...v0.41.0) (2026-09-23)


### Features

* **agents:** add Omp model-class roles ([#388](https://github.com/jmcvetta/daily-driver/issues/388)) ([0652522](https://github.com/jmcvetta/daily-driver/commit/0652522a7e1f90baf4c99f0a1de9a11d08b9ee25))
* show the active task worktree in session status ([#398](https://github.com/jmcvetta/daily-driver/issues/398)) ([6694fc2](https://github.com/jmcvetta/daily-driver/commit/6694fc230cb23637bc2f59155eb4fb3fb6de5024))

## [0.40.1](https://github.com/jmcvetta/daily-driver/compare/v0.40.0...v0.40.1) (2026-09-23)


### Bug Fixes

* **omp:** resolve home-shortened edit paths in worktree guard ([#393](https://github.com/jmcvetta/daily-driver/issues/393)) ([39b9168](https://github.com/jmcvetta/daily-driver/commit/39b9168bb1fe3eb67d874faebce55071c8d75cc8))
* **undertake:** title Omp sessions before claim ([#386](https://github.com/jmcvetta/daily-driver/issues/386)) ([8ac3b61](https://github.com/jmcvetta/daily-driver/commit/8ac3b61b01a4013cda90484c7605ac006e528e44))

## [0.40.0](https://github.com/jmcvetta/daily-driver/compare/v0.39.0...v0.40.0) (2026-09-23)


### ⚠ BREAKING CHANGES

* **issue-body:** `standard` and `advanced` are no longer accepted model-class metadata. Revise old task issues before selection, mapping `standard` to `implementation` and `advanced` to `reasoning` without changing their capability requirements.

### Features

* **issue-body:** rename model capability classes ([#387](https://github.com/jmcvetta/daily-driver/issues/387)) ([d0176a6](https://github.com/jmcvetta/daily-driver/commit/d0176a66a8ce4547c12c158b0bc12ddcd450bfeb))

## [0.39.0](https://github.com/jmcvetta/daily-driver/compare/v0.38.0...v0.39.0) (2026-09-23)


### Features

* **constitution:** ask before filing component defects ([#366](https://github.com/jmcvetta/daily-driver/issues/366)) ([6b733ce](https://github.com/jmcvetta/daily-driver/commit/6b733ce8df15887b8d564a2da0e40b76593e4542))
* **evals:** build model-class eval cases from merged pull requests ([#374](https://github.com/jmcvetta/daily-driver/issues/374)) ([d6beacd](https://github.com/jmcvetta/daily-driver/commit/d6beacdc194e7c7c3315489861851a0187f60385))


### Bug Fixes

* **undertake:** supervise drafts before readiness ([#348](https://github.com/jmcvetta/daily-driver/issues/348)) ([23c4283](https://github.com/jmcvetta/daily-driver/commit/23c42830bc94523cce4563e6c02e14c9e3079580))

## [0.38.0](https://github.com/jmcvetta/daily-driver/compare/v0.37.0...v0.38.0) (2026-09-22)


### Features

* keep shared guidance model-neutral ([#350](https://github.com/jmcvetta/daily-driver/issues/350)) ([a45d937](https://github.com/jmcvetta/daily-driver/commit/a45d9376e1bc5cd5e040119dbccd331437113862))

## [0.37.0](https://github.com/jmcvetta/daily-driver/compare/v0.36.0...v0.37.0) (2026-09-21)


### Features

* **issue-labels:** label epic stories ([#336](https://github.com/jmcvetta/daily-driver/issues/336)) ([b0790df](https://github.com/jmcvetta/daily-driver/commit/b0790df9411b3d038b74b4eba81e38f65f430ef4))

## [0.36.0](https://github.com/jmcvetta/daily-driver/compare/v0.35.0...v0.36.0) (2026-09-21)


### Features

* **pr-body:** list PR merge blockers ([#343](https://github.com/jmcvetta/daily-driver/issues/343)) ([da11cc8](https://github.com/jmcvetta/daily-driver/commit/da11cc86f82a22e8bbde54e2ebed4f9065a012ce))
* **review-cycle:** announce completed review cycles ([#341](https://github.com/jmcvetta/daily-driver/issues/341)) ([135c220](https://github.com/jmcvetta/daily-driver/commit/135c22081f9305b3d36546c7f7348b16b3f7d243))


### Bug Fixes

* **review-cycle:** tone down completion notice ([#345](https://github.com/jmcvetta/daily-driver/issues/345)) ([1dc55e9](https://github.com/jmcvetta/daily-driver/commit/1dc55e9d4d53f44190800ec4875342ecc6ef789f))

## [0.35.0](https://github.com/jmcvetta/daily-driver/compare/v0.34.0...v0.35.0) (2026-09-21)


### Features

* **embark:** land ready pull requests and close epics ([#334](https://github.com/jmcvetta/daily-driver/issues/334)) ([148ac25](https://github.com/jmcvetta/daily-driver/commit/148ac2522cec16febd72345d37fc279859b8e5d3))
* **model-classes:** use provider-neutral task classes ([#337](https://github.com/jmcvetta/daily-driver/issues/337)) ([d808e54](https://github.com/jmcvetta/daily-driver/commit/d808e547375aeb58a5dd4d4b686a2e2b1780fcb1))

## [0.34.0](https://github.com/jmcvetta/daily-driver/compare/v0.33.0...v0.34.0) (2026-09-21)


### Features

* **embark:** archive a task session once its issue closes ([#325](https://github.com/jmcvetta/daily-driver/issues/325)) ([2a8b039](https://github.com/jmcvetta/daily-driver/commit/2a8b0394e355fa706395d33ea929ded4dc4511f3))
* **stand-down:** stand down an embarked fleet with a handoff record ([#329](https://github.com/jmcvetta/daily-driver/issues/329)) ([031fcdf](https://github.com/jmcvetta/daily-driver/commit/031fcdff7c6a68fe4efad2a8ba6036deb3f51833))

## [0.33.0](https://github.com/jmcvetta/daily-driver/compare/v0.32.0...v0.33.0) (2026-09-21)


### Features

* **embark:** backstop prompt must carry non-goals posture ([#321](https://github.com/jmcvetta/daily-driver/issues/321)) ([32f61e1](https://github.com/jmcvetta/daily-driver/commit/32f61e1ae9df56fcae7d86d560f0503728b01524))

## [0.32.0](https://github.com/jmcvetta/daily-driver/compare/v0.31.0...v0.32.0) (2026-09-21)


### Features

* keep a ready pull request current without a live session ([#312](https://github.com/jmcvetta/daily-driver/issues/312)) ([402dbce](https://github.com/jmcvetta/daily-driver/commit/402dbce8751a75df52482474000f45cdc22d0175))

## [0.31.0](https://github.com/jmcvetta/daily-driver/compare/v0.30.3...v0.31.0) (2026-09-18)


### Features

* **git_sync:** remove stale worktrees of gone-upstream branches ([#314](https://github.com/jmcvetta/daily-driver/issues/314)) ([8bea676](https://github.com/jmcvetta/daily-driver/commit/8bea6762436b8c907ca0f4f4ab6c8fb25170ebe0))
* give the embark orchestrator's session title its EPIC notice ([#316](https://github.com/jmcvetta/daily-driver/issues/316)) ([f892ce9](https://github.com/jmcvetta/daily-driver/commit/f892ce90b2675e7c43328a61dd1658cedfcd1650))

## [0.30.3](https://github.com/jmcvetta/daily-driver/compare/v0.30.2...v0.30.3) (2026-09-18)


### Bug Fixes

* **task-worktree:** resolve configured Git aliases in the worktree guard ([#305](https://github.com/jmcvetta/daily-driver/issues/305)) ([be8523d](https://github.com/jmcvetta/daily-driver/commit/be8523de9bdb65b32193c24425747394894e313c))

## [0.30.2](https://github.com/jmcvetta/daily-driver/compare/v0.30.1...v0.30.2) (2026-09-18)


### Bug Fixes

* **skills:** mark a ready pull request ready, and verify every pushed fix ([#302](https://github.com/jmcvetta/daily-driver/issues/302)) ([135db21](https://github.com/jmcvetta/daily-driver/commit/135db217d86ac30c05d07d664f64d7087445aeb6))
* **task-worktree:** read Git's answer rather than its exit status in the Omp guard ([#304](https://github.com/jmcvetta/daily-driver/issues/304)) ([0ea4979](https://github.com/jmcvetta/daily-driver/commit/0ea4979750ce05922708f682b88c06a7cb02a039))

## [0.30.1](https://github.com/jmcvetta/daily-driver/compare/v0.30.0...v0.30.1) (2026-09-18)


### Bug Fixes

* **task-worktree:** guard every Git command that rewrites the primary tree ([#297](https://github.com/jmcvetta/daily-driver/issues/297)) ([610d0c7](https://github.com/jmcvetta/daily-driver/commit/610d0c741a72de3a7c76abc07fbe78af512a3672))

## [0.30.0](https://github.com/jmcvetta/daily-driver/compare/v0.29.1...v0.30.0) (2026-09-18)


### Features

* **undertake:** read an issue's comments as content, not only for the claim ([#292](https://github.com/jmcvetta/daily-driver/issues/292)) ([aa6c6d1](https://github.com/jmcvetta/daily-driver/commit/aa6c6d1ad293eb61fc63e8ebce071f67be035906))

## [0.29.1](https://github.com/jmcvetta/daily-driver/compare/v0.29.0...v0.29.1) (2026-09-17)


### Bug Fixes

* undertake implements in its own session instead of dispatching one ([#288](https://github.com/jmcvetta/daily-driver/issues/288)) ([c892cd1](https://github.com/jmcvetta/daily-driver/commit/c892cd1bebd307053b95a05f94aa37c4f939b59c))

## [0.29.0](https://github.com/jmcvetta/daily-driver/compare/v0.28.0...v0.29.0) (2026-09-17)


### Features

* **omp_configs:** add a GLM 5.3 overlay ([#268](https://github.com/jmcvetta/daily-driver/issues/268)) ([2e6005b](https://github.com/jmcvetta/daily-driver/commit/2e6005b3e4897fb79907b18226394bb9d986376c))
* **review-cycle:** verify the fix delta with a briefed subagent ([#286](https://github.com/jmcvetta/daily-driver/issues/286)) ([02bed7e](https://github.com/jmcvetta/daily-driver/commit/02bed7e2aad8144886bad6fc8de762f5b56c05bd))
* **skills:** italicise the poem on claim comments ([#282](https://github.com/jmcvetta/daily-driver/issues/282)) ([be319ca](https://github.com/jmcvetta/daily-driver/commit/be319cacfde9672dd44e81978508706d2585c8ec))

## [0.28.0](https://github.com/jmcvetta/daily-driver/compare/v0.27.0...v0.28.0) (2026-09-16)


### Features

* **skills:** post a first-readiness report on the pull request ([#265](https://github.com/jmcvetta/daily-driver/issues/265)) ([6ec7027](https://github.com/jmcvetta/daily-driver/commit/6ec7027f11b551532fce4095dfdc54b2bcd87297))

## [0.27.0](https://github.com/jmcvetta/daily-driver/compare/v0.26.1...v0.27.0) (2026-09-16)


### Features

* **skills:** fix the task issue body shape and add a poem to the claim ([#262](https://github.com/jmcvetta/daily-driver/issues/262)) ([34a0caa](https://github.com/jmcvetta/daily-driver/commit/34a0caa3f02ab7fcecd308db9d291ed72c52320e))

## [0.26.1](https://github.com/jmcvetta/daily-driver/compare/v0.26.0...v0.26.1) (2026-09-15)


### Bug Fixes

* **skills:** route the Omp wake slot through the scheduler's cancel ([#256](https://github.com/jmcvetta/daily-driver/issues/256)) ([17bb77c](https://github.com/jmcvetta/daily-driver/commit/17bb77c5011bec12b204c3fbd06a8107457b3993))

## [0.26.0](https://github.com/jmcvetta/daily-driver/compare/v0.25.0...v0.26.0) (2026-09-15)


### Features

* **skills:** always delegate undertakings to a subagent or session ([#253](https://github.com/jmcvetta/daily-driver/issues/253)) ([91d05fa](https://github.com/jmcvetta/daily-driver/commit/91d05fa37611268d768afb1a74ec55cdd6a50356))

## [0.25.0](https://github.com/jmcvetta/daily-driver/compare/v0.24.1...v0.25.0) (2026-09-15)


### Features

* **issue-labels:** add a human label for work only a person can do ([#220](https://github.com/jmcvetta/daily-driver/issues/220)) ([cd6af9e](https://github.com/jmcvetta/daily-driver/commit/cd6af9ee053f890cb50e4deb133cd6b96c0faf94))
* **omp_configs:** remix the cocktail around glm-5.3-flash ([#247](https://github.com/jmcvetta/daily-driver/issues/247)) ([a383eed](https://github.com/jmcvetta/daily-driver/commit/a383eed85c75a9a442a2adc6b93d2b32024f3e29))
* **undertake:** catch up on a branch gone behind its base at every pickup ([#250](https://github.com/jmcvetta/daily-driver/issues/250)) ([343497b](https://github.com/jmcvetta/daily-driver/commit/343497b06ff17ef6bccb0a7b6d755535b7bb806b))

## [0.24.1](https://github.com/jmcvetta/daily-driver/compare/v0.24.0...v0.24.1) (2026-09-15)


### Bug Fixes

* **omp:** preserve durable watcher completions ([#245](https://github.com/jmcvetta/daily-driver/issues/245)) ([c63634a](https://github.com/jmcvetta/daily-driver/commit/c63634a3c04ed1dd4bc213a421f9574c72d87d2d))

## [0.24.0](https://github.com/jmcvetta/daily-driver/compare/v0.23.0...v0.24.0) (2026-09-15)


### Features

* add Omp model role overlays ([#236](https://github.com/jmcvetta/daily-driver/issues/236)) ([d48cf37](https://github.com/jmcvetta/daily-driver/commit/d48cf37aab4c303ad05f3aec14d9b23effc4f6a1))
* add Omp plugin cache cleanup target ([#239](https://github.com/jmcvetta/daily-driver/issues/239)) ([2fc240d](https://github.com/jmcvetta/daily-driver/commit/2fc240dfcc8309b3fedf31b21d9720595eaf69ee))
* **omp:** add five Gateway model experiment overlays ([#241](https://github.com/jmcvetta/daily-driver/issues/241)) ([0674567](https://github.com/jmcvetta/daily-driver/commit/0674567aed52f846c40d4c7baed9c8685ce24768))
* **review-cycle:** record reviews inline ([#235](https://github.com/jmcvetta/daily-driver/issues/235)) ([865eb78](https://github.com/jmcvetta/daily-driver/commit/865eb7860184685b7caf21cac78a7f6896000a45))


### Bug Fixes

* **omp:** replace deprecated KAT Coder overlay ([#244](https://github.com/jmcvetta/daily-driver/issues/244)) ([2d19f1c](https://github.com/jmcvetta/daily-driver/commit/2d19f1c0ac7319487019bd5b530927ffc93fdb47))

## [0.23.0](https://github.com/jmcvetta/daily-driver/compare/v0.22.1...v0.23.0) (2026-09-15)


### Features

* add issue-authoring skills for cheaper-agent task handoffs ([#231](https://github.com/jmcvetta/daily-driver/issues/231)) ([ed38a4f](https://github.com/jmcvetta/daily-driver/commit/ed38a4f790c34cd8ced5f4d62ad27d0f05d8945e))
* record the model and session id in the undertake claim ([#218](https://github.com/jmcvetta/daily-driver/issues/218)) ([468f9ac](https://github.com/jmcvetta/daily-driver/commit/468f9ac24b6dee01a88ffec0a3c76e5e3c035976))
* **review-cycle:** verify review-fix deltas ([#226](https://github.com/jmcvetta/daily-driver/issues/226)) ([127fae2](https://github.com/jmcvetta/daily-driver/commit/127fae2ea7f16f835afae5d5dff2e6e40133f301))
* **skills:** hold Tofu PRs for a human apply ([#223](https://github.com/jmcvetta/daily-driver/issues/223)) ([51d3998](https://github.com/jmcvetta/daily-driver/commit/51d39982b8b4d9901858cf28dc1392343c7832c5))


### Bug Fixes

* **review-cycle:** route CI wait through Omp tools ([#233](https://github.com/jmcvetta/daily-driver/issues/233)) ([fdd5c44](https://github.com/jmcvetta/daily-driver/commit/fdd5c449fad117701ef09807663bf23648f3d739))
* **skills:** neutralize shared descriptions ([#232](https://github.com/jmcvetta/daily-driver/issues/232)) ([4c3bc61](https://github.com/jmcvetta/daily-driver/commit/4c3bc61540e076d1115018dfc277fb047d2933b0))

## [0.22.1](https://github.com/jmcvetta/daily-driver/compare/v0.22.0...v0.22.1) (2026-09-15)


### Bug Fixes

* **conventional-commits-type:** send test-only changes to test ([#217](https://github.com/jmcvetta/daily-driver/issues/217)) ([799bc8e](https://github.com/jmcvetta/daily-driver/commit/799bc8e6faff4a833c4f5ba49bdeac1faa682499))

## [0.22.0](https://github.com/jmcvetta/daily-driver/compare/v0.21.0...v0.22.0) (2026-09-14)


### Features

* **embark:** fall back to harness-local subagents where web sessions cannot open ([#210](https://github.com/jmcvetta/daily-driver/issues/210)) ([25e51cf](https://github.com/jmcvetta/daily-driver/commit/25e51cf8ff04dd01faaa47730d272b159e989f30))

## [0.21.0](https://github.com/jmcvetta/daily-driver/compare/v0.20.1...v0.21.0) (2026-09-14)


### Features

* **task-worktree:** isolate repository-changing tasks ([#197](https://github.com/jmcvetta/daily-driver/issues/197)) ([df13e46](https://github.com/jmcvetta/daily-driver/commit/df13e469a64abc242135c9a6b09232f29502f825))

## [0.20.1](https://github.com/jmcvetta/daily-driver/compare/v0.20.0...v0.20.1) (2026-09-14)


### Bug Fixes

* **undertake:** make claim comments harness-neutral ([#199](https://github.com/jmcvetta/daily-driver/issues/199)) ([0282c4f](https://github.com/jmcvetta/daily-driver/commit/0282c4f5f5284d7c2bb58f2a6fad6d7a15f9ce03))

## [0.20.0](https://github.com/jmcvetta/daily-driver/compare/v0.19.0...v0.20.0) (2026-09-14)


### ⚠ BREAKING CHANGES

* the marketplace is renamed from `claude-daily-driver` to `daily-driver`, so the enablement key becomes `daily-driver@daily-driver`. A repository carrying the old stanza names a marketplace that is no longer registered, and an `enabledPlugins` entry whose marketplace is unregistered is skipped as orphaned — the plugin stops loading and nothing reports it. Update `.claude/settings.json` with `python3 scripts/stanza.py --write <repo>`, and reinstall on each machine or environment with `claude plugin marketplace add jmcvetta/daily-driver` and `claude plugin install daily-driver@daily-driver`.

### Features

* **evals:** report a Codex arm beside the Claude and Omp ones ([472032a](https://github.com/jmcvetta/daily-driver/commit/472032a4f8089eab0f21140ca0a34a2930453911))
* fork session-title, embark and review-cycle for Codex ([d2dd0f9](https://github.com/jmcvetta/daily-driver/commit/d2dd0f9f47b913b11816919ac679e308fb5b477a))
* **hooks:** close the question widget and reach the subagent on Codex ([a00f9f3](https://github.com/jmcvetta/daily-driver/commit/a00f9f36855a43e4c2310dfcf7485eba84beaada))
* rename the repository to daily-driver ([#175](https://github.com/jmcvetta/daily-driver/issues/175)) ([4217fad](https://github.com/jmcvetta/daily-driver/commit/4217fad3277a2c7feb065ea38c554262d9957b67))
* **skills:** route nine skills' calls on Codex ([19a5a55](https://github.com/jmcvetta/daily-driver/commit/19a5a55af43c8f8b0df4be58c60acaa15edb4ba9))

## [0.19.0](https://github.com/jmcvetta/daily-driver/compare/v0.18.2...v0.19.0) (2026-09-11)


### Features

* **constitution:** share the constitution between Claude Code and Omp ([#149](https://github.com/jmcvetta/daily-driver/issues/149)) ([48c5b04](https://github.com/jmcvetta/daily-driver/commit/48c5b04d00cab0060b3c318025e58524d4802bdf))
* **evals:** guard evals-run against an unconfigured judge transport ([#166](https://github.com/jmcvetta/daily-driver/issues/166)) ([a581476](https://github.com/jmcvetta/daily-driver/commit/a58147684f8ef57756bdff90aa75076593b09332))
* **issue-deps:** write the edge and report it, rather than asking first ([#163](https://github.com/jmcvetta/daily-driver/issues/163)) ([980113b](https://github.com/jmcvetta/daily-driver/commit/980113babae60a739bde4350509ba95963755195))
* **issue-labels:** standardize the labels an issue may carry ([#157](https://github.com/jmcvetta/daily-driver/issues/157)) ([e06adfd](https://github.com/jmcvetta/daily-driver/commit/e06adfdbc7cdc6463d8c609281cea7ad5fda6026))
* **omp:** add the thin Oh My Pi runtime adapter ([#145](https://github.com/jmcvetta/daily-driver/issues/145)) ([#150](https://github.com/jmcvetta/daily-driver/issues/150)) ([fbc601c](https://github.com/jmcvetta/daily-driver/commit/fbc601c44638a6dc1ec96b341cd72cfab7bea930))
* **pr-body:** lead the body with the issue it closes ([#165](https://github.com/jmcvetta/daily-driver/issues/165)) ([af8096d](https://github.com/jmcvetta/daily-driver/commit/af8096da56d72346dac67aad3096a104cd667863))
* **skills:** add embark, which works an epic wave by wave ([#162](https://github.com/jmcvetta/daily-driver/issues/162)) ([6c939a7](https://github.com/jmcvetta/daily-driver/commit/6c939a76fb6da46e78ebdcda0f35dc11deb9c818))
* **skills:** add the epic planning skill ([#156](https://github.com/jmcvetta/daily-driver/issues/156)) ([127fbc9](https://github.com/jmcvetta/daily-driver/commit/127fbc90841dabed35a83bad9bc768ef274f10fe))
* **skills:** make the shipped skills portable between Claude Code and Omp ([#155](https://github.com/jmcvetta/daily-driver/issues/155)) ([3bb3e5e](https://github.com/jmcvetta/daily-driver/commit/3bb3e5e24e65b2af7a612213a56fa13de01a7554))


### Bug Fixes

* bump the minor, not the major, before 1.0.0 ([#141](https://github.com/jmcvetta/daily-driver/issues/141)) ([f1a292d](https://github.com/jmcvetta/daily-driver/commit/f1a292deadea7ec229c8e4d6727118491e11e2a8))
* **issue-deps:** name the verified skill:// form for Omp ([#172](https://github.com/jmcvetta/daily-driver/issues/172)) ([a01402b](https://github.com/jmcvetta/daily-driver/commit/a01402b3bce6603d90e528cf5f0169ddb6992ca6))

## [0.18.2](https://github.com/jmcvetta/daily-driver/compare/v0.18.1...v0.18.2) (2026-09-09)


### Bug Fixes

* keep a wake armed while the pull request is open ([#138](https://github.com/jmcvetta/daily-driver/issues/138)) ([d3eb847](https://github.com/jmcvetta/daily-driver/commit/d3eb84723e29c7aa8972e350798a06d73cdec870))

## [0.18.1](https://github.com/jmcvetta/daily-driver/compare/v0.18.0...v0.18.1) (2026-09-09)


### Bug Fixes

* **issue-deps:** pick the client by environment, gh 2.94.0 first ([#133](https://github.com/jmcvetta/daily-driver/issues/133)) ([1ec2d0b](https://github.com/jmcvetta/daily-driver/commit/1ec2d0b285e6e8717874b3d6839da875f3e542a7))
* **undertake:** the ready gate refuses a branch behind its base ([#135](https://github.com/jmcvetta/daily-driver/issues/135)) ([9506f91](https://github.com/jmcvetta/daily-driver/commit/9506f91bc62a1d738d87fefc731722eaf5bb09f5))

## [0.18.0](https://github.com/jmcvetta/daily-driver/compare/v0.17.0...v0.18.0) (2026-09-09)


### Features

* **deps:** bulk dependency upgrades on one branch ([#131](https://github.com/jmcvetta/daily-driver/issues/131)) ([bacec24](https://github.com/jmcvetta/daily-driver/commit/bacec24cfa0bf9ad19f9afdac6249797f75d917c))

## [0.17.0](https://github.com/jmcvetta/daily-driver/compare/v0.16.0...v0.17.0) (2026-09-09)


### Features

* **hooks:** deny the AskUserQuestion widget and ask in chat instead ([#123](https://github.com/jmcvetta/daily-driver/issues/123)) ([601980b](https://github.com/jmcvetta/daily-driver/commit/601980bd4a7add1b20a471b6c97eb375c34f2556))
* **readme:** add the skill for writing tight READMEs ([#128](https://github.com/jmcvetta/daily-driver/issues/128)) ([d4fe333](https://github.com/jmcvetta/daily-driver/commit/d4fe3338d54757d57410daa6d23ae1bd82c23ca5))

## [0.16.0](https://github.com/jmcvetta/daily-driver/compare/v0.15.0...v0.16.0) (2026-09-09)


### Features

* **agents:** retire the four dormant reviewers to the attic ([#120](https://github.com/jmcvetta/daily-driver/issues/120)) ([cbe19f1](https://github.com/jmcvetta/daily-driver/commit/cbe19f1e86c732f3e38589ea4e4500da42f09af7))

## [0.15.0](https://github.com/jmcvetta/daily-driver/compare/v0.14.0...v0.15.0) (2026-09-08)


### Features

* phrase the cost rules as prohibitions, and run the gates on CI ([#116](https://github.com/jmcvetta/daily-driver/issues/116)) ([6ba1be2](https://github.com/jmcvetta/daily-driver/commit/6ba1be261a0bcef3dc10ae35ba76defc5513c64d))
* **undertake:** keep the branch current with master after ready ([#115](https://github.com/jmcvetta/daily-driver/issues/115)) ([10cc2b9](https://github.com/jmcvetta/daily-driver/commit/10cc2b9bf606b89e19adcd6f7dd071b80eddce90))


### Bug Fixes

* **undertake:** check in every two minutes, not every fifteen ([#118](https://github.com/jmcvetta/daily-driver/issues/118)) ([8897c40](https://github.com/jmcvetta/daily-driver/commit/8897c40ae6e1519d5197ba5b8e6e4fdc74404a6c))

## [0.14.0](https://github.com/jmcvetta/daily-driver/compare/v0.13.0...v0.14.0) (2026-09-08)


### Features

* **review-cycle:** wake on pull request events instead of polling for CI ([#112](https://github.com/jmcvetta/daily-driver/issues/112)) ([f3476f9](https://github.com/jmcvetta/daily-driver/commit/f3476f9b70ff6f6c7ab11dbb78ebffa2dea60d03))

## [0.13.0](https://github.com/jmcvetta/daily-driver/compare/v0.12.0...v0.13.0) (2026-09-08)


### Features

* **constitution:** convert the rules to second person imperative ([#108](https://github.com/jmcvetta/daily-driver/issues/108)) ([f3e869b](https://github.com/jmcvetta/daily-driver/commit/f3e869bf2e53cc2990a639441dc23b365f7d33f4))

## [0.12.0](https://github.com/jmcvetta/daily-driver/compare/v0.11.0...v0.12.0) (2026-09-08)


### Features

* **constitution:** give the concision rule a moment, a number and a shape ([#105](https://github.com/jmcvetta/daily-driver/issues/105)) ([c143dd8](https://github.com/jmcvetta/daily-driver/commit/c143dd8572a68104b5ad26e06d6686e6dcbe8c06))
* **conventional-commits-type:** never revert a type the user set ([#104](https://github.com/jmcvetta/daily-driver/issues/104)) ([ea3b80d](https://github.com/jmcvetta/daily-driver/commit/ea3b80deae44049ad89ac83dc1a6ebf558cb5417))

## [0.11.0](https://github.com/jmcvetta/daily-driver/compare/v0.10.0...v0.11.0) (2026-09-08)


### Features

* **constitution:** cut the persona preamble and rename Identity to Voice ([#103](https://github.com/jmcvetta/daily-driver/issues/103)) ([c41eb5a](https://github.com/jmcvetta/daily-driver/commit/c41eb5aba6c2792e3c771c77a5ab38db6717cbe7))

## [0.10.0](https://github.com/jmcvetta/daily-driver/compare/v0.9.0...v0.10.0) (2026-09-08)


### Features

* **review-cycle:** wait for CI by polling the checks, never by sleeping ([#100](https://github.com/jmcvetta/daily-driver/issues/100)) ([6b26d31](https://github.com/jmcvetta/daily-driver/commit/6b26d31cf3520aec4feabfee5775f6d2f1e1535e))

## [0.9.0](https://github.com/jmcvetta/daily-driver/compare/v0.8.0...v0.9.0) (2026-09-08)


### Features

* **review-cycle:** cap the level a rule may select at high ([#94](https://github.com/jmcvetta/daily-driver/issues/94)) ([bb80032](https://github.com/jmcvetta/daily-driver/commit/bb80032059fcb9905ef46ce4a7a562e4b420a7f2))

## [0.8.0](https://github.com/jmcvetta/daily-driver/compare/v0.7.0...v0.8.0) (2026-09-07)


### Features

* **constitution:** drop five sections and the delivery token ([#91](https://github.com/jmcvetta/daily-driver/issues/91)) ([cf8bc8b](https://github.com/jmcvetta/daily-driver/commit/cf8bc8be7c5ef33177e03ab0f69f8b857abed108))
* **undertake:** name the branch in the claim comment ([#92](https://github.com/jmcvetta/daily-driver/issues/92)) ([85e7869](https://github.com/jmcvetta/daily-driver/commit/85e7869bca839dde5146fff2c5abcf0fa0365c4f))

## [0.7.0](https://github.com/jmcvetta/daily-driver/compare/v0.6.0...v0.7.0) (2026-09-07)


### Features

* **constitution:** write in Simplified Technical English ([#82](https://github.com/jmcvetta/daily-driver/issues/82)) ([6ef6bc2](https://github.com/jmcvetta/daily-driver/commit/6ef6bc2f328aee09261b3ac1d92e09d1f0840159))

## [0.6.0](https://github.com/jmcvetta/daily-driver/compare/v0.5.0...v0.6.0) (2026-09-07)


### Features

* **undertake:** claim the issue before the branch is cut ([#79](https://github.com/jmcvetta/daily-driver/issues/79)) ([8354f33](https://github.com/jmcvetta/daily-driver/commit/8354f3391dacfc93d9932d39b3bf1feb86325f31))


### Bug Fixes

* **review-cycle:** name medium, escalate to xhigh, never select max ([#76](https://github.com/jmcvetta/daily-driver/issues/76)) ([1397ad3](https://github.com/jmcvetta/daily-driver/commit/1397ad33b8c1e51c2140e5a73d5aade7c81efa6c))

## [0.5.0](https://github.com/jmcvetta/daily-driver/compare/v0.4.0...v0.5.0) (2026-09-07)


### Features

* **review-cycle:** extract the review-and-answer round from undertake ([#72](https://github.com/jmcvetta/daily-driver/issues/72)) ([103c44b](https://github.com/jmcvetta/daily-driver/commit/103c44b45b6e8d8a7844e20cc319bf6796a8256d))
* **undertake:** open an issue where the work has none ([#71](https://github.com/jmcvetta/daily-driver/issues/71)) ([2d4db15](https://github.com/jmcvetta/daily-driver/commit/2d4db15bad77a1e1cea4006c5ee08e724bc25159))

## [0.4.0](https://github.com/jmcvetta/daily-driver/compare/v0.3.1...v0.4.0) (2026-09-07)


### Features

* **skills:** split the Conventional Commits type decision out of pr-title ([#61](https://github.com/jmcvetta/daily-driver/issues/61)) ([4faae8d](https://github.com/jmcvetta/daily-driver/commit/4faae8d91f6c363c0104325d972b910cbc0476e8))

## [0.3.1](https://github.com/jmcvetta/daily-driver/compare/v0.3.0...v0.3.1) (2026-09-07)


### Bug Fixes

* move the Terraform-shop review rules to project memory ([#55](https://github.com/jmcvetta/daily-driver/issues/55)) ([8b9a41d](https://github.com/jmcvetta/daily-driver/commit/8b9a41deb017c88ccdacc6b3242c1b14c3ef717c))

## [0.3.0](https://github.com/jmcvetta/daily-driver/compare/v0.2.0...v0.3.0) (2026-09-07)


### Features

* add the undertake skill, taking an issue to a ready pull request ([#49](https://github.com/jmcvetta/daily-driver/issues/49)) ([72c631d](https://github.com/jmcvetta/daily-driver/commit/72c631d0e4cbae31382259767c822524a172ee2b))


### Bug Fixes

* **agents:** inline the planning severity rubric into planning-fitness-reviewer ([#54](https://github.com/jmcvetta/daily-driver/issues/54)) ([f166c87](https://github.com/jmcvetta/daily-driver/commit/f166c87b7211c56a1c0c05c3430e56fc175a3088))
* **review:** correct the depth table's precedence and its worked example ([#39](https://github.com/jmcvetta/daily-driver/issues/39)) ([ce65c0c](https://github.com/jmcvetta/daily-driver/commit/ce65c0cbafe31aa278c239a7be9e0eb3c66b662b))

## [0.2.0](https://github.com/jmcvetta/daily-driver/compare/v0.1.0...v0.2.0) (2026-09-07)


### Features

* add the session-title skill ([#41](https://github.com/jmcvetta/daily-driver/issues/41)) ([0a98c36](https://github.com/jmcvetta/daily-driver/commit/0a98c36391e0297b0867a49934355bab3bfa1bf9))
* **judgement-call:** the gate before a choice is put to the user ([#44](https://github.com/jmcvetta/daily-driver/issues/44)) ([57abdf2](https://github.com/jmcvetta/daily-driver/commit/57abdf2b6260f40959bd33ac95d56a61bae9e946))
* retire pr-threads and review from the shipped skill panel ([#50](https://github.com/jmcvetta/daily-driver/issues/50)) ([03fc4b4](https://github.com/jmcvetta/daily-driver/commit/03fc4b4bfd11cb468c88ab9d2bf6c712c799e5d3))

## 0.1.0 (2026-09-06)


### Features

* add Makefile with git_sync target ([#4](https://github.com/jmcvetta/daily-driver/issues/4)) ([bc9ff38](https://github.com/jmcvetta/daily-driver/commit/bc9ff385dedef8692a2c8660f63364d09ab77d4d))
* deliver the constitution to sessions and subagents ([#31](https://github.com/jmcvetta/daily-driver/issues/31)) ([f4c57d1](https://github.com/jmcvetta/daily-driver/commit/f4c57d189073d00447de2a56247c8322a06a9e81))
* **issue-deps:** skill for GitHub issue relationships, with a curl script ([#26](https://github.com/jmcvetta/daily-driver/issues/26)) ([825c8ff](https://github.com/jmcvetta/daily-driver/commit/825c8ffda493eb338d22e3b2a2e06e04c53fb69e))
* manage repository settings with OpenTofu ([#5](https://github.com/jmcvetta/daily-driver/issues/5)) ([9b1ce0d](https://github.com/jmcvetta/daily-driver/commit/9b1ce0df6b005a52187cef41d3eebc7a7ce9f45c))
* **pr-threads:** the review-thread lifecycle skill ([#25](https://github.com/jmcvetta/daily-driver/issues/25)) ([11a4588](https://github.com/jmcvetta/daily-driver/commit/11a458894bd11439434cb13cfe34d0ff2ab96b12))
* **review:** collapse four review verbs into one skill ([#28](https://github.com/jmcvetta/daily-driver/issues/28)) ([d59021d](https://github.com/jmcvetta/daily-driver/commit/d59021d81d01f03c5dff97777fa6c53da24f0a1f))
* scaffold the plugin with the pr skill and an anti-license ([#3](https://github.com/jmcvetta/daily-driver/issues/3)) ([ea23bb0](https://github.com/jmcvetta/daily-driver/commit/ea23bb038b5d091fff3c1c0aae3cd3a93e97332e))
* **skills:** split pr into pr, pr-title and pr-body ([#27](https://github.com/jmcvetta/daily-driver/issues/27)) ([4440477](https://github.com/jmcvetta/daily-driver/commit/44404777a30d42c1476b46cbb010c4e9b3fa6874))
