---
name: dignify
description: >-
  Use for `/dignify` to accept a named GitHub bug report as work to do and
  turn it into an assignable task without starting implementation.
---

# Dignify a bug

Prepare the named GitHub bug report for handoff using the
[`task` body contract](../issue-body/SKILL.md). Only after the task readiness
test passes, publish the revised body on the same issue and replace its
`bug` label with `task`.

If a gap prevents readiness, report it and leave the issue unchanged. Do not
assign, dispatch, or implement the task.
