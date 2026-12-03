# Antigravity CLI routes — issue-deps

Use authenticated `gh` 2.94.0 or later for relationship reads and writes: `gh issue view <number> --json blockedBy,blocking,subIssues,parent,closedByPullRequestsReferences`, `gh issue edit <number> --add-blocked-by <issue>`, and `gh issue edit <number> --parent <issue>`. Verify writes from the opposite end and apply the membership and label rules in the shared workflow. If unavailable, use the installed skill's absolute `scripts/issue-deps.sh` path with a GitHub token; verify the file before executing it, never use a project-relative path. The script only handles blocked-by and blocking. Report unavailable operations rather than inventing results.

For every direct body-bearing GitHub write, apply the observed Antigravity provenance in [`provenance`](../../provenance/references/antigravity.md).
