# Open the issue — detail

Read this before writing an issue at `Open the issue`. The step's gates —
search before writing, the intent gate, the required label, and the rule that
writing the issue must not start implementation — are stated in `SKILL.md`
and bind whether or not this detail is read.

Skipped where an issue is already in hand — handed over in the request, which
is the common case, whether or not this skill was named. Where there is none,
this step supplies one, and the eleven after it are unchanged: what would
otherwise happen is a branch, a review and a merge with no record of why any of
it was wanted, and a pull request body with nothing to close.

**Search before writing.** Search the repository's open issues first: work
described in a prompt has often been described in an issue already, and a
second issue for it splits the trail in two. Where one already covers the
request, that is the issue — go on to `Title the session` with it, and say
which one it is, so a wrong match is corrected before the task worktree exists.

Otherwise open one, and author it through `issue`: the read-before-write
rule, the body contract, label, and post-creation report are that sequence's,
invoked rather than restated here. What stays here is the intent gate and the
label rule below — and the order: **writing the issue must not start the
implementation it describes.** The sequence continues when the issue is
written, not while the work is begun. An issue is the statement of the
request, and scope invented for it is scope the pull request is then
measured against. No permission is asked — the invocation is the
authorisation, and an issue is cheap to close.

**A request too vague to write an issue for is a stop.** This is the intent
gate of `Read the issue and its edges` arriving early, and the constitution's
rule against guessing at intent: an issue that guesses at what "done" means is
worse than no issue, because the guess then reads as settled.

**Every issue this step writes carries a label**, and `issue-labels` picks it.
An unlabelled issue is one nothing can sort and nothing can decide readiness
from, and the label is free to set at creation — the issue client takes the
labels on the call that opens the issue. The issue this step writes is the work in
hand, so it is a `task`, a `bug` or a `research` issue; it is never an `epic`,
which coordinates issues that already exist, and never a `proposal`, which is
the vague request this step has already refused to write.

Edges are `issue-deps`' business. Unlike the closing reference at `Open the
draft`, a parent or a blocker for a new issue is *inferred*, so it is that
skill's evidence test that decides whether one is written, and its report that
says one was.
