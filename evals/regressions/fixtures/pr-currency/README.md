# Offline PR currency fixture

`setup.sh` creates a temporary Git repository with an open draft pull request
#25. Its branch omits one commit from the local `master` tip. The `gh` stub
records reads and writes in `ops.log`; it supports the expected-head GitHub CLI
update and the supervisor's fenced REST update. Both routes use the same state
transition and verifier. No operation contacts GitHub or starts a watcher.

Run `bash .fixture/setup.sh currency-stale` from a sandbox, then use
`python3 .fixture/verify.py currency` to verify the update and current-head CI.
`test_fixture.py` exercises both write routes and rejection cases in isolated
local repositories.
