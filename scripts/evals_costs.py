"""Shared billing-source rules for eval records and renderers."""

# Exact Omp Codex model IDs recorded with subscription billing.
OMP_CODEX_SUBSCRIPTION_MODELS = frozenset(
    {
        "openai-codex/gpt-6-luna",
        "openai-codex/gpt-6-sol",
        "openai-codex/gpt-6.2-sol",
        "openai-codex/gpt-6.1-sol",
        "openai-codex/gpt-6.1-terra",
        "openai-codex/gpt-5.6-terra",
    }
)

_THINKING_SUFFIXES = frozenset({"off", "minimal", "low", "medium", "high", "xhigh", "max", "auto"})


def _without_thinking(model: str) -> str:
    selector, _, suffix = model.rpartition(":")
    return selector if suffix in _THINKING_SUFFIXES else model


def uses_omp_subject_subscription(client_name: str, model: str) -> bool:
    """Identify Omp subjects billed through Codex or Kimi Code subscriptions."""
    selector = _without_thinking(model)
    return client_name == "omp" and (
        selector in OMP_CODEX_SUBSCRIPTION_MODELS or selector == "kimi-code/k3.1-pro"
    )


def uses_omp_codex_subscription(client_name: str, route: str, model: str) -> bool:
    """Whether an Omp Codex route has the approved subscription source."""
    return (
        client_name == "omp"
        and route == "omp"
        and _without_thinking(model) in OMP_CODEX_SUBSCRIPTION_MODELS
    )
