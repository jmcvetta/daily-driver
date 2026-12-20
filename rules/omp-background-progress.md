---
alwaysApply: true
---

# Omp background job progress

For finite work that may run in the background, make its native job view useful
and report its observed outcome.

- Give shell calls a specific intent, eval cells a short descriptive title, and
  delegated subagents a meaningful name and brief. This applies when a subagent
  starts its own background work.
- Prefer progress the producer already emits. For work you author, emit real
  phase changes or completed/total counts as they become available: shell output
  or eval `phase()` / `log()`. Use native subagent activity, not an invented
  completion fraction. Do not wrap opaque commands just to manufacture progress
  or change their output or exit semantics.
- When there is no reliable total or output, native running or waiting status is
  enough. Do not invent a percentage or ETA.
- Continue independent work and accept automatic result delivery. Use native
  `wait` only when blocked on an owned job; do not poll or start sleep loops to
  keep checking. An elapsed wait or launch acknowledgement means the job may
  still be running. Report success, failure or cancellation only from its
  terminal native result or status.
- Keep progress in the native job view, not repeated chat or desktop
  notifications. Preserve job ownership, deadlines, cancellation and
  workflow-specific watch routes.
