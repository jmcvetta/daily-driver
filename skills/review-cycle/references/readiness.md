# Ready-for-review gate — shared pull-request rules

This is the shared PR-level gate for `review-cycle` and `undertake`. `undertake`
adds its whole-head, issue-acceptance and first-readiness-report requirements.
No caller or reviewer may skip a condition that applies to its route.

Before a ready write, re-read the PR state and head and verify all of these
conditions for that exact head:

1. The PR is open and still a draft. An already-ready PR needs no write. A
   closed or merged PR is not eligible.
2. The head is current against its actual base. Use the repository's currency
   evidence; a draft or blocked merge-state label does not prove staleness.
3. CI is green on the current head, or complete current configuration and
   workflow evidence establishes that no applicable CI exists. Pending,
   failed, unknown, incomplete or stale evidence is not a pass.
4. Durable independent review evidence covers the relevant current content.
   A head move retains it only when content comparison establishes that the
   reviewed content is unchanged; behavioral changes need the applicable new
   full review or fix-delta pass.
5. Every review finding has a durable disposition, and every review thread is
   answered and resolved. A rejected finding needs its reason; a deferral needs
   the user's request.
6. No human-action blocker remains in the PR body or its corresponding label.
7. No explicit user instruction holds the draft state or readiness transition.

Read dynamic evidence again when the head or relevant base, CI, review, thread,
label or blocker state changes. If the head moves during the final reads,
revalidate affected evidence before writing. If any condition is false or
unknown, leave the PR draft, preserve the existing continuation, and name the
unmet condition. When an explicit review-only request or an explicit user hold
on draft state or readiness applies, do not repair findings, resolve threads,
or perform the ready write. Otherwise, a direct or undertaking cycle satisfies
these finding and thread conditions in its fix, answer, resolve, and
verification steps before this gate; leaving the PR draft for an unmet
condition does not itself prohibit those steps.

`undertake` additionally checks its whole-head cleanliness, issue acceptance,
and no-further-change conditions in `undertake/references/readiness-gate.md`.
When undertaking context applies, its existing first-readiness report must
succeed or already exist before the ready write. A direct `review-cycle` run
has no issue claim or report requirement.
