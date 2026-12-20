# The milestone — the first readiness report

The first readiness report records the first time an undertaking passes the
ready-for-review gate. Publish it as one comment on the pull request after
every condition in [`readiness-gate.md`](readiness-gate.md) holds on the current head,
while the pull request is still a draft, and before `Ready for review` marks it
ready. The active harness reference names the calls that read the claim's
timestamp, find an existing report and post it.

The report records readiness for review, not merge readiness. It does not mark
the pull request ready by itself, stop the watch at `Keep it current`, stop a
process or cancel a scheduled wake, close the issue, or merge anything. A
base-branch advance after it runs the same update, CI wait and return through
the gate as any other.

## What the report carries

- **The head it binds to.** The pull request's head SHA and the report
  timestamp, captured immediately before posting. The comment is a statement
  about that head: a later head — after a base merge, conflict resolution or
  any push — is not what it described, and nothing in the comment claims
  otherwise.
- **The timing, labelled as what it is** — wall-clock time from the earliest
  qualifying claim for the pull request's head branch to the first successful
  ready-for-review gate. A claim for another branch does not start this clock.
  The timestamp comes from the matching claim comment on the issue and remains
  available through resumes and later draft states.
  Preserve the telemetry-readable line shape:
  `Elapsed: <duration>, from claim (<UTC timestamp>) to first ready-for-review gate (<UTC timestamp>).`
  The interval covers implementation, review, fixes and waits; it excludes
  maintenance after the first report and is never called compute time or total
  undertaking duration. If the claim start is unrecoverable, report the timing
  as unavailable rather than guessing at one.
- **`provenance`'s block.** The active route supplies attribution. Each claim
  or report is its own comment, so attribution on an earlier claim remains
  there rather than being copied into this report.

## Once per undertaking

The report posts once for an undertaking and its pull request. Before posting,
read the pull request's existing comments and look for the comment that opens
with the fixed line `# First-readiness report 🎉`; the historical unheaded
`First-readiness report` line is the same marker. A resumed sequence, a failed
ready transition, or a later return through draft finds the original report
and neither duplicates nor overwrites it. An existing report does not replace
current-head gate evidence: re-read every condition before attempting to mark
the pull request ready.

If the report write fails, leave the pull request in draft and stop before the
ready write; revalidate the gate and capture a new time before retrying. If the
report posts but marking ready fails, preserve that report and revalidate the
current gate before retrying readiness. Do not rewrite the report's original
timestamp or head on a later pass.

A gate read that comes back blocked, unknown or otherwise short of the
conditions leaves the report unpublished, and the standing continuation
carries the evaluation. An explicit user hold on the readiness transition
forbids both the report and the ready write until the user releases it.
