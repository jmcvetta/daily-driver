# Omp routes — provenance

`SKILL.md` names each operation in words. This file names the call, for a
session running in Oh My Pi. Claude Code's routes are in
[`claude.md`](claude.md), Codex's in [`codex.md`](codex.md).


The block
=========

Every body-bearing Omp GitHub write uses `daily_driver_gh_write` with `args`
as an array of `gh` arguments, excluding the executable. The tool runs `gh`
directly without shell interpolation and adds the provenance block immediately
before the write. It reads the live model, provider and session id from the
execution context on each call; it reads and caches the installed Omp version
once per extension instance, using `n/a` when unavailable.

The serving provider is the harness-reported one,
`ctx.models.current()?.provider ?? ctx.model.provider`, the same selection
`extensions/undertaking-routing.mjs` uses. Never derive it from the model id.
Where neither surface reports a provider, the block carries `Provider: n/a`.

For `--body` and `--body-file`, the wrapper appends the block while retaining
one complete block per distinct `(Model, Provider, Harness, Session)` tuple in
original order. It removes exact duplicate blocks, preserves incomplete
historical records and all other body content, and does not modify the
caller's body file. A historical block with no `Provider:` line compares as
provider `n/a`, and the two session-field capitalizations are the same field.
For supported `gh api --input` review and reply routes, it updates the JSON
`body` fields, including each inline review comment, in a private temporary
copy and removes that copy after success or failure.

For delegated review artifacts, callers may pass observed reviewer identity
as `reviewerModel`, `reviewerProvider`, and `reviewerSession`. The wrapper
labels that reviewer record separately from publisher provenance; unknown
reviewer fields are `unreported`. Ordinary writes without `reviewerModel`
keep their existing behavior. Do not infer reviewer identity from the publisher.

Direct body-bearing `gh` calls from Bash are denied with a recovery instruction
that names `daily_driver_gh_write`. Read-only calls and non-body operations,
including labels and state changes, keep their existing `gh` routes. Callers do
not read session identity or `omp --version` and do not format provenance for
these writes.


Commits
=======

Omp does not append commit trailers itself. Prepare each agent-authored commit
with `daily_driver_commit_message` before using Omp's native selective commit:

```js
const result = await tool.daily_driver_commit_message({ body: substantiveBody });
const preparedBody = result.details.body;
const draft = await commit.draft({ repo: taskWorktree });
await draft.commit(subject, { body: preparedBody });
```

The tool prepares text only; it does not stage, commit, push, merge, or change
configuration. Its structured `details` contains `body` and `trailers` (an
array of `{ key, value }` records). It reads the live session on every call and
adds `Omp-Session: <id>` or `Omp-Session: n/a` when unavailable. It preserves
unrelated trailers and deduplicates attribution records by case-insensitive
key and exact value. Only actual trailing Git trailers count, not quoted
examples or Markdown provenance blocks.

**No fixed address is documented.** Pass `coAuthor` only when an Omp
configured commit identity is positively verified from a documented readable
harness surface; pass its value verbatim. The installed harness may expose no
such surface. In that case omit `coAuthor`, report the limitation, and retain
the session trailer alone. Never infer an address from Git author settings,
model or provider names, or historical commits, and never change configuration
to obtain one. Invalid or multiline values fail preparation.

**Native selective commit is a preference, not a prohibition.** This route
prefers Omp's native selective commit and takes it whenever the surface is
available. A generic preference for selective commits does not forbid the
guarded plain-Git recoveries below when no higher-priority instruction
expressly forbids a plain Git commit.

**Missing native API and helper identity failure each have a guarded recovery.**
Both apply only to an ordinary new task commit, never to an amendment
(`amend: true`). Before invoking the native helper, check whether the native
commit surface is available without calling it or any of its methods. A
confirmed missing entry point — including a `ReferenceError` for the
referenced `commit` lookup — is not a helper failure and permits the guarded
plain-Git procedure directly without requesting an Omp fix or an operator
override. Never infer absence from a failed helper call.
An available helper's failure uses only the identity recovery: it applies when
a native `draft.commit` call without `amend: true` fails because the helper
reports the committer or author identity as not configured. An amendment that
meets either condition stops and is reported. Other helper failures, refusals,
availability-check failures, and uncertain outcomes do not use either
recovery.

**Reconcile the worktree around the availability check or native attempt.**
Before checking availability or invoking the helper, record the target
worktree's `HEAD` with `git rev-parse HEAD`, its complete staged tree with
`git write-tree`, and its staged paths with `git diff --cached --name-only`.
After a confirmed missing API or an identity error, repeat all three reads.
Use the recovery only when every read matches. If `HEAD` moved, the index
changed — including staged content at the same path — or the outcome is
uncertain, do not run the recovery and do not retry as a second commit:
inspect and report the actual state, and preserve any commit the helper did
create.

1. In the task worktree, run `git config --get user.name >/dev/null` and
   `git config --get user.email >/dev/null`. Use only their exit status; do
   not show or record the identity. These reads include conditional and
   system configuration. If either fails, stop the commit and report that the
   repository has no configured Git identity.
2. Before staging, read `git diff HEAD -- <path>` for each intended path; it
   shows staged and unstaged changes. If a path also holds changes that are
   not this task's, stop and coordinate: staging the path would commit them.
   Then stage each intended path with `git add -- <path>`, never `git add .`,
   `git add -A` or `git commit -a`, and confirm with
   `git diff --cached --name-only` that the index contains only those paths.
   If it does not, stop and coordinate. Preserve unrelated staged or unstaged
   work; do not commit or reset it.
3. Create a private message file outside the worktree with `mktemp`. Write the
   subject, a blank line and the same prepared body to it. Run this one
   command, so the commit takes the configured identity and not an inherited
   environment value:

   ```sh
   env -u GIT_AUTHOR_NAME -u GIT_AUTHOR_EMAIL -u GIT_COMMITTER_NAME -u GIT_COMMITTER_EMAIL -u EMAIL git commit --file <message-file>
   ```

   Remove the file after the commit succeeds or the route is abandoned.

The single commit command makes one attempt. A failed hook is reported, keeps
the message file for a retry after the fix, and does not authorize another
commit through the other route.

**A higher-priority prohibition wins.** Where an applicable instruction
expressly forbids a plain Git commit, create no fallback commit and preserve
the worktree. Name the commit and the operations that depend on it as
unfinished, and continue independent permitted work.

Do not pass `--no-verify`, `--no-gpg-sign`, `--author` or other identity
options. Apart from the `env -u` removal in the commit command above, never
set, change or export Git configuration, identity environment variables or
credentials to make either route succeed. The
[`pr` Omp unpublished-task recovery route](../../pr/references/omp.md#recovering-an-unpublished-task-commit)
is the precedent for this plain-Git exception.

For an amendment, prepare the existing commit body again, preserving its
substantive content and trailers; the tool does not accumulate duplicate
attribution. Use native `draft.commit` with `amend: true` only when its
documented amendment conditions hold; the missing-API and identity recoveries
above never apply to amendments. For an in-progress mechanical
conflict-resolution merge, native selective commits refuse the operation. The
opted-in conflict publisher prepares attribution from the calling owner with
the same message preparer. When that publisher does not apply, use only the
independently permitted plain-Git completion route in
[`pr`'s Omp unpublished-task recovery route](../../pr/references/omp.md#recovering-an-unpublished-task-commit),
passing the prepared message and retaining hooks and signing.

For a squash, pass source commit messages in `sourceMessages`; distinct
`Co-Authored-By`, `Omp-Session`, `Claude-Session`, and `Codex-Session` trailers
are retained in source order alongside the landing session. Missing attribution
is not fabricated. [`embark`'s Omp reference](../../embark/references/omp.md#the-watch)
defines the gated, paginated landing route. GitHub's server-authored
update-branch commits do not accept a custom message; this route cannot add
trailers to them. Claude Code and Codex retain their own best-effort contracts
and must not duplicate trailers their harness supplies.
