# Production provenance

Per-model rework mined from `undertake` claims, historical readiness reports where available, and `review-cycle`'s `Review verification` comments, by `scripts/model-telemetry.py`. Each pull request under a repository directory here is one JSON record; this table is `render_table` over every record present.

Refresh a repository with `make model-telemetry REPO=owner/repo`, or `python3 scripts/model-telemetry.py owner/repo --refresh` to re-fetch records already on disk.

Median review passes and Findings/PR cover only pull requests with a `Review verification` comment; `n/a` means none had one.

Sources: jmcvetta/daily-driver.

| Model | PRs | Median elapsed | Median review passes | Findings/PR | Rerun rate |
| --- | --- | --- | --- | --- | --- |
| claude-opus-5-5 | 1 | n/a | 1 | 1.0 | 100% |
| claude-sonnet-5 | 3 | 22 min | 1 | 1.0 | 100% |
| gpt-5.6-luna | 1 | n/a | n/a | n/a | 100% |
| gpt-6-luna | 3 | n/a | 1 | 1.0 | 100% |
| unreported | 70 | n/a | 1 | 1.3 | 93% |
