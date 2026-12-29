# Omp routes — stand-down

`SKILL.md` names each operation in words. This file names the call, for a
session running in Oh My Pi. Claude Code's routes are in
[`claude.md`](claude.md), Codex's in [`codex.md`](codex.md).

Omp uses harness-local subagents. Cancellation by dispatch handle is
unconfirmed; the shared `Secure the work` rule governs concurrent-write risk.


The fleet
=========

| Step | Operation | Call |
| ---- | --------- | ---- |
| `Read the fleet` | Read epic muster rolls | `gh issue view <epic> --json comments` |
| `Read the fleet` | Read task claim and handoff | `issue://<number>`, comments included |
| `Read the fleet` | Read background job | `read proc://<job-id>` using the ID returned by `task` |
| `Cancel the watches` | Stop Remembrancer epic coverage | `daily_driver_watch({action:"rmb",key,request:JSON.stringify({responsibility:"epic",command:{op:"stop",revision}})})` |
| `Secure the work` | Inspect changes | `git -C <worktree> status --short` |
| `Secure the work` | Cancel a subagent | `write proc://<job-id>/kill`, using that same job ID |
| `Secure the work` | Commit named files when needed | Prepare with `daily_driver_commit_message({body})`, then commit with Omp native selective commit under the [`provenance` Omp route](../../provenance/references/omp.md#commits) |
| `Secure the work` | Push the branch | `bash`, `git -C <worktree> push` |
| `Write the handoff` | Read task PR state | `pr://<number>` |
| `Write the handoff` | Comment on task issue or epic | `daily_driver_gh_write({args:["issue","comment",<number>,"--body-file",<path>]})` |

The wrapper appends provenance to the supplied comment body; do not format or
include a block in the body file.

For each member, inspect status, request cancellation, commit named files when
needed through the provenance Omp commit route, and push even when there is no
new commit. Do not poll for cancellation. A job no longer listed by `proc://`
is retired, not cancelled. Record failed cancellation, staging, commit, or push
as residuals; the handoff names the worktree and branch.

That route keeps its guarded plain-Git recoveries for a missing native commit
API or helper identity failure; no other direct `git add` or `git commit -m` is
a stand-down route. Read the local tip with `git -C <worktree> rev-parse HEAD`
and the remote tip with `git ls-remote origin <branch>`. Include local-only
commits and their worktree paths when they affect recovery. Report a failed
remote read when it affects safe recovery; never infer the remote tip locally.
A failed or unconfirmed cancellation remains a residual.


The watches
===========

Explicit stand-down input immediately stops the active Remembrancer epic run.
Use the exact epic run key and its inspected `record.revision` in the `stop`
request. Stop does not wait for observation or approval. It fences the epic and
child coverage; it does not clear holds, restart work, or authorize a fresh
registration. A later new run requires explicit authorization and a new UUID.

When this session does not hold the run key (for example a replacement session
standing down an epic whose orchestrator exited), discover it with
`daily_driver_watch({action:"rmb",key:"embark:<host>/<owner>/<repo>#<number>",request:JSON.stringify({responsibility:"epic",command:{op:"find"}})})`.
Then `inspect` each returned exact `key` and `stop` it with its
`record.revision`. `inspect` and `stop` reach the owning store, so a stopped run
stays stopped even if the prior session resumes. If more than one lineage
contains the same exact key, stop each copy from its own lineage rather than
guessing which one to control. Do not search transcripts or the filesystem
for run keys.

After requesting the Remembrancer stop, whether or not it succeeds, inspect
the existing handoff and recorded service state for any exact known legacy
`embark:` trigger or persistent CI service left from before the cutover.
Cancel only that owned trigger with `daily_driver_cancel_schedule` and stop
only that named service with `write proc://<name>/kill`; read its process state
once to confirm termination. Confirm trigger cancellation from its result; do
not poll. Unknown IDs and unconfirmed effects remain residuals and must be
reported before securing work or pushing. Leave unrelated reminders alone.
This retires known legacy work; it does not permit a replacement scheduler.

If Remembrancer or its store is unavailable, report the precise stop-coverage
gap. Do not substitute a `daily_driver_watch` legacy backstop, service,
recurring reminder, supervisor, or another scheduler. Stop before securing
work or making a stop-time push. Reconcile any pending effects under the same
run and confirm that the effect is settled; unknown or pending effects do not
permit a push. Record failed stops or unsettled effects as residuals in the
epic handoff.

Native Omp timers end at session shutdown. There is no surviving `rmb`
daemon, detached PR service, CI watch, or headless owner. A later resume does
not restart a stopped epic; only an explicitly authorized new run may register.
