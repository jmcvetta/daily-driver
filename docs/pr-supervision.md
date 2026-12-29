# PR supervision and conflict publication

Omp pull-request currency, CI, review and landing obligations run through
Remembrancer. The standalone watcher, supervisor and inbox services are
retired. Remembrancer reads and migrates their stored records directly; do not
start retired programs to recover old data.

The optional conflict publisher below remains separate from currency updates.

## Opt-in mechanical conflict publication

Clean currency updates still use Remembrancer's expected-head request. Conflict
resolution remains a separate `daily_driver_pr_conflict` operation. It does not
install a watch, move the task checkout, or replace selective commit.

Default off. An operator who administers the machine can create
`/etc/daily-driver/pr-conflicts.json` as root. The policy file, Git configuration
and their ancestor directories must not be writable by workers or symlinks.
Keys are lowercase base repository identities; values name the allowed GitHub
logins, allowed head repositories, and a separate trusted Git config file:

```json
{
  "github.com/example/project": {
    "owners": ["operator-login"],
    "heads": ["github.com/example/project"],
    "gitConfig": "/etc/daily-driver/project-merge.gitconfig"
  }
}
```

The Git configuration supplies the committer name and email and any required
signing, hooks and noninteractive, absolute credential helper. Do not copy
credentials into it or configure hooks that execute code from their checkout.
The publisher ignores task checkout Git configuration. Use a trusted executable
for each configured hook, signer and credential helper; hooks that need the
worker's checkout are not eligible. The tool uses the existing Omp execution
approval; a repository grant neither bypasses Omp approval nor overrules an
instruction that forbids this operation. Do not request it while such a
restriction is in effect. Remove the repository entry to revoke the grant.
Do not expect revocation to cancel an already admitted external request.

Only the exact recorded owner and task push destination can proceed. Absence of
a provable binding is a refusal.
An owner can first inspect Git-derived stages, then supply every resolution
and inspect the exact patch, tree and ordered parents. Only safely reproducible
text resolutions are eligible. Overlapping edits, ambiguous resolutions and
unsupported conflict types need the existing owner decision route. The preview
is not permission to change the PR, and a stale preview is never republished.

If completion reports an unresolved push, retry completion for the same ID
only to reconcile the recorded commit. Its continued presence in the exact
head branch history also proves delivery. An unchanged tip by itself does not
prove refusal. Do not start a second publication. A
confirmed push returns the merge SHA; resume the current authority and review
and check CI on that head. A later base advance is new currency work. Do not
land or mark ready based on this result.

## Verification

`make check-pr-conflict` exercises the conflict publisher against disposable
Git repositories. `scripts/test-rmb-conflict.mjs` retains coverage for
Remembrancer's runtime admission fence. Both checks are offline and do not use
a live PR or install a service.
