# Codex routes — pr

`SKILL.md` names each operation in words. This file names the call, for a
session running in Codex. Claude Code's routes are in
[`claude.md`](claude.md), Oh My Pi's in [`omp.md`](omp.md).

**Codex has no GitHub tool of its own** — no `mcp__github__*` server and no
built-in `github` tool. Every call below is `gh` in the shell, which is the
half of the Omp routes that carries over unchanged.

- **Checking whether a pull request already exists for the branch.**
  `gh pr view` (or `gh pr list --head <branch>`) finds it.
- **Opening a new pull request.** `gh pr create --draft`, for the initial
  state this skill requires.
- **Updating an existing pull request.** Inspect title and body first, then
  run `gh pr edit` with only stale or incorrect fields (`--title` and/or
  `--body`). Make no update when both are accurate.

Keep it current
===============

Start this route immediately after creating or editing a PR and on every
owner turn that returns to it. Codex has no durable wake, process, or
subscription; do not claim autonomous maintenance.

Read the PR's state, actual base ref, head SHA, repository and conflict state.
The PR's `base.sha` is pinned; it does not identify the live base branch tip.
In the base repository, read `branches/<URL-encoded base ref>` before and
after the compare request. Matching branch-tip SHAs bracket a stable
comparison; compare the head with that live tip. A valid compare proves
currency or staleness. An unavailable, changed or inconsistent comparison is
unknown and permits no write. Stop on terminal state, user stop or conflict.
Immediately before updating, revalidate authority, state, head, base ref and
live tip, then repeat the bracketed comparison. Only unchanged head/ref and
matching live-tip reads around a still-stale comparison permit an
expected-head update-branch request, regardless of CI. Current-head CI remains
independent and must be assessed after an update. Treat 202 as pending and
observe without replay until settled; compare again after any later base
advance.

After an update that can move the head, read `gh pr view <number> --json
headRefOid,statusCheckRollup` and both check and status endpoints again.
Pending checks use `review-cycle`'s bounded wait. There is no timer or
subscription to cancel when the watch stops.
