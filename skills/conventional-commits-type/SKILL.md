---
name: conventional-commits-type
description: >-
  Use when the Conventional Commits type of a change is chosen or checked,
  when a projected release disagrees with what the author meant, or when
  `pr-title` needs the type. Supplies the gates that pick the type from the
  change's effect and the release boundary that types test-only changes
  `test`. Not for writing the title (`pr-title`) or for commit messages,
  which are not Conventional Commits in this toolkit.
---

# Conventional Commits Type

The type is a claim about what merging does to the people who use the thing.
It is read by a machine that reads nothing else: release-please turns `feat`
into a minor version, a breaking change into a major version, and everything
else into a patch or nothing. So the type is decided from the change's
effect, never from what the diff looks like or how the work felt.

Misreading the effect goes both ways. An over-typed change cuts a version one
size too large or files a bug fix nobody's bug belongs under; an under-typed
one hides from the changelog section and the version where the people it
matters to would look for it.


The question
============

> What does the thing do after the merge that it did not do before, or stop
> doing that it did?

"The thing" is whatever the repository ships, seen by whoever consumes it: a
caller of a library, a user of a CLI, CI running a workflow the repository
publishes, a session loading a plugin. **In a plugin whose product is prose,
prose is code.** What an agent reads and acts on — skills, agents, rules and
hooks — goes to the tests below exactly as code would, and a change that
changes agent behavior is never `docs` however much it reads as writing. A
typo or a rewording there that changes nothing still is. Elsewhere — a README,
a `docs/` tree and their kind — prose is documentation.
The consumer list has a boundary: **ships versus verifies**. What the
repository uses to verify itself — tests, checks, fixtures, eval tooling, and
the dev dependencies of any of them — is seen by the people working on the
repository, not by a consumer of its shipped product. A change whose whole
effect is there changes nothing anyone observes, and the shipped-consumer
boundary below types it `test` (or `build`/`ci`) before the consumer question
is asked. Repository-local contributor tools the repository uses but does not
ship sit on the same internal side.

Consumers also include people who use infrastructure the repository ships.
An infrastructure change is not repository administration merely because it
uses GitHub or OpenTofu; decide from who consumes its effects.

Answer the question first, from the diff, before naming a type. The answer
decides the type; the diff's shape does not. Repository settings administer
the project, not its shipped product. A change whose only effect is such
administration is `chore`, even when it changes a live setting. When a change
also affects the shipped product, type it from that shipped effect.


The tests
=========

One case skips them. A **wholesale undo** of a change already merged is a
`revert`, whatever the undone change was typed — patch, with its own changelog
section. Where the undone change had already been released, gate 1 below
applies on top of it: `revert!:`, with the footer, because taking back what a
consumer may already be using breaks them. A *partial* undo is not a revert;
it is an ordinary change, and the gates type it.


The shipped-consumer boundary
=============================

Otherwise establish the **shipped-consumer boundary** first. Decide from
actual artifact and consumer evidence, not a path or tool-name allowlist, what
the repository ships and who consumes the change. The boundary turns on the
change's *whole effect*: a `fix` to shipped code with its tests alongside
changes what the thing does, and the gates below classify it, tests and all.

Where nothing the repository ships changes, the type is settled before the
breaking and `fix`/`feat` gates:

- Where the whole effect is on the repository's own verification — the tests,
  check scripts, fixtures, eval cases and their tooling (judges, runners,
  model routes, result reporting), or the dev dependencies of any of them —
  no consumer observes anything, and the type is `test`: `build` where the
  change is to the packaging or build tooling itself, `ci` where it is a
  workflow's definition. A new capability in verification tooling is not a
  new capability in the shipped product, and a broken check is not a defect in
  it. Titling either `feat` or `fix` cuts a release for a change nobody
  consuming the repository can observe.
- Where the change's only effect is administering the repository itself, such
  as changing an existing GitHub repository setting and refreshing its state
  snapshot, it is `chore`, not `feat` or `fix`. Use a meaningful scope such as
  `chore(infra): …`.
- A behavior change confined to an internal contributor tool such as
  repo-local `wt sync`, including its tests, config and operator
  documentation, is `chore` when no more specific `test`, `build` or `ci` rule
  applies. Its behavior change or breakage alone never earns `fix`, `feat` or
  a `!`/`BREAKING CHANGE`, because no consumer of the shipped product
  observes it.

When a shipped consumer effect remains — including when the repository ships
that tool itself or the same PR changes a shipped artifact — the gates below
classify that shipped effect. Internal tooling changes alongside it do not
lower or replace the shipped type.

The gates run in order: where one fires it settles the type, and nothing below
it runs.

1. **Does the shipped behavior break anyone?** A caller, a configuration, or
   a workflow that worked before the merge and does not after it. Then the
   type it would otherwise have carries `!` — `feat!:`, `fix!:` — and the body
   carries a `BREAKING CHANGE:` footer saying what broke. Major bump — or a
   minor one below `1.0.0` where the repository sets `bump-minor-pre-major`;
   see *What the type releases*.

2. **Does the shipped behaviour change — what the thing returns, what it
   decides, what it does as a side effect?** If none of those move, the change
   is one of the silent types: `refactor` for code restructured to do the same
   thing, `perf` for the same thing done faster, `chore` for housekeeping,
   `style` for formatting, and `docs`, `test`, `build`, `ci`. A routine
   dependency batch uses the repository's convention, commonly
   `build(deps): …`; an update that patches a qualifying vulnerability in the
   shipped product is the `fix` exception described in *Dependency security
   fixes*. Speed, formatting and internal shape are not behaviour here — that
   is what lets `perf` and `refactor` be silent at all — but an output, a
   decision or a side effect is, and a `refactor` that moves one is not a
   refactor. Silent is about behaviour, not about the changelog: `perf` is
   silent here and still gets a section there, as the table below shows.

Past these gates, the shipped product's behaviour changes, and the only
question left is `fix` or `feat`. One test settles it:


3. **Could the thing already do this, and merely do it wrong?**

   - **Yes — `fix`.** The behaviour was promised and delivered incorrectly.
     The test is against the intent, not the code: a rule shipping to
     repositories it does not describe is a defect, and removing it is a fix
     however much the diff reads as a move.
   - **No — `feat`.** The thing can now do something it could not do before.
     The issue's label, the branch name and the story of how the work started
     do not change that: a bug report that ends in a capability ends in a
     `feat`.

The trap sits between the two: **a capability that was specified but never
once worked has not regressed.** A document that names a behavior no run ever
performed reads like a promise broken, but nothing is restored when it starts
working; something arrives for the first time. Ask what a consumer observed,
never what a document promised. Where even that cannot settle it, prefer
`feat`.

A check on the answer: write the changelog line. *"Bug Fixes: reviewers no
longer apply one repository's rules in every repository"* reads true;
*"Features: …"* for the same change reads absurd. Whichever heading the line
belongs under is the type.


What does not decide it
=======================

- **The size of the diff.** One line can be a `feat`; five hundred can be a
  `fix`.
- **The proportion of it that is tests, docs or generated files.** The
  behaviour change is the type; the files carrying it are not. Where the
  change's whole effect is on the verification itself, that is not a
  proportion question — the shipped-consumer boundary above decides.
- **What the author called it** in the issue, the branch name, the commit
  messages or the conversation. Commit messages are prose by rule and carry
  no type at all.
- **How the work felt.** A move, a cleanup, a tidy-up — all descriptions of
  the doing, none of them of the effect.


What ends the question
======================

An explicitly user-set type decides the title: it is not changed back. Establish
that the user set it from evidence such as the user's statement, a title-change
event attributed to the user, or a discussion or handoff that records the
user's decision. An inherited title, unknown author, or session boundary alone
does not establish user intent.

Where evidence shows an agent wrote the type and the tests select another,
correct the agent-authored title through the normal `pr-title` path. Where no
user-set decision is known, classify the title from the tests; do not treat an
inherited type as protected by default. If available attribution and handoff
evidence still leave genuine human intent unclear, ask before changing it.
When a known user-set type disagrees with the tests, report the mismatch and
ask; do not edit that type while waiting.

This protects known user decisions without turning every title that survives
a session boundary into one. The title this session wrote itself may be
corrected if the tests show it was wrong; a title known to be user-set may not.


One type for the whole pull request
===================================

A squash merge makes the title the one commit the base branch receives, so
the type describes everything merged. Where a pull request carries more than
one kind of change, the highest-impact one decides: breaking over `feat`,
`feat` over `fix`, `fix` over the silent types. A `feat` that includes a
refactor is a `feat`.

`revert` takes no part in that ranking, because it describes a whole pull
request or none of it. An undo carrying unrelated work alongside it — like
any two changes of consequence in one pull request — wants splitting, which
is `pr`'s business.

Dependency security fixes
-------------------------

A dependency update that actually patches a serious vulnerability affecting
the shipped product is a `fix`, even when no first-party application code
changes. Use the advisory evidence: record its identifier and link, severity,
affected dependency and versions, patched version in the proposed update, and
evidence that the vulnerable dependency affects the shipped product. A high-
or critical-rated advisory affecting a shipped dependency is a positive case
when those facts support applicability and impact. Do not infer applicability
from a package name or severity alone; where evidence is missing, state the
uncertainty and do not claim a verified security fix.

A routine batch remains `build(deps): …`; preserve `test`, `build` and `ci`
for changes confined to verification or tooling. A mixed routine batch with a
qualifying security fix uses `fix(security): …`. An advisory limited to
development or CI tooling does not automatically change the product: judge
whether the tooling affects the safety of the shipped artifact, not only the
manifest's dependency category.

`fix` is the release-relevant type. `security` is descriptive scope, not a
release instruction. A qualifying security fix does not override the existing
higher-impact rules for breaking changes and features. The merge commit
subject, repository path exclusions and other pending commits still affect
the actual release; read *Projected Releases* when available and do not
promise a patch release from the title alone.

When a patched version lies outside the existing major-version constraint,
report whether the delivered diff includes that patched version and the
compatibility changes it requires. The vulnerability remains unresolved
unless the dependency graph in the diff resolves the patched version and the
required production audit and CI pass. A planned, proposed, or unverified
major upgrade is not a fix. Do not claim a vulnerability is resolved from the
constraint change, advisory link, or intended upgrade alone.


What the type releases
======================

| Type | Release-please | In the changelog |
| ---- | -------------- | ---------------- |
| any type with `!` | major | yes, under *Breaking Changes* |
| `feat` | minor | yes, under *Features* |
| `fix` | patch | yes, under *Bug Fixes* |
| `perf` | patch | yes, under *Performance Improvements* |
| `revert` | patch | yes, under *Reverts* |
| `docs` `style` `chore` `refactor` `test` `build` `ci` | patch | hidden |

Below `1.0.0` a repository can set `bump-minor-pre-major`, under which a
breaking change bumps the minor and only an explicit `Release-As` reaches
`1.0.0`. Whether a given repository sets it is in `release-please-config.json`,
and for the pull request at hand the *Projected Releases* comment is the
answer. The rest of the table is unaffected.

The list is release-please's. A title check, where the repository runs one,
rejects a type outside it (`wip`, `hotfix`); a miscased one (`Feat:`) is worse
— it passes the changelog and bumps a patch. `feature` is accepted as a synonym
for `feat`; write `feat`.

What a given title will actually cut is not worth reasoning out. Where a
*Projected Releases* check comments on the pull request, that is the test:
read it against what the change warrants, and treat a bug fix that projects a
minor version, or a new capability that projects a patch, as a title to
correct — unless the type is the user's, where *What ends the question*
applies instead. Where the check does not run, the table above is the best
available answer.
