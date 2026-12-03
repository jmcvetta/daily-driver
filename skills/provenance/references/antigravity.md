# Antigravity CLI routes — provenance

Use the values injected by the SessionStart hook, not guesses. Append this block to each direct body-bearing GitHub write:

```text
---
Model: <modelName>
Provider: n/a
Harness: Antigravity CLI <output of agy --version>
Session: <conversationId>
```

Use `n/a` for an absent hook field or unavailable version. Never infer a provider from the model name. Preserve existing attribution and follow the shared commit-attribution policy; do not invent an identity or trailer.
