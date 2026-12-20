# Production provenance

One JSON record per merged pull request under `<owner>/<repo>/<pr>.json`,
mined by `scripts/model-telemetry.py` from `undertake` claims, first readiness
reports where available, and `review-cycle`'s `Review verification` comments.

Refresh a repository with `make model-telemetry REPO=owner/repo`, or
`python3 scripts/model-telemetry.py owner/repo --refresh` to re-fetch records
already on disk.
