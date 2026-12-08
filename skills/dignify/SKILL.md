---
name: dignify
description: >-
  Use for `/dignify` to accept a named GitHub bug report as work to do and
  turn it into an assignable task without starting implementation.
---

# Dignify a bug

For `/dignify 1273`: Make bug 1273 an assignable task. Ensure it is ready for
handoff to a cheaper worker.

Use [`issue`](../issue/SKILL.md) to rewrite the report in place and replace
`bug` with `task`. The request accepts the bug as work to do; publish the
conversion only if the handoff passes the task readiness test. If a gap
prevents readiness, report it and leave the issue unchanged. Do not assign,
dispatch, or implement the task.
