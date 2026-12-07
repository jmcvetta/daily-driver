#!/usr/bin/env python3
"""Check mixed Codex-parent and restricted Gateway reviewer routes."""

from __future__ import annotations

import sys
from pathlib import Path

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "evals" / "coder-eval-omp" / "src"))

from coder_eval_omp.agent import OmpAgentConfig  # noqa: E402

REVIEW_ROUTE = "vercel-ai-gateway/thinkingmachines/inkling-2-small:high"
REVIEW_RESTRICTION = {REVIEW_ROUTE: ["fireworks"]}


def validate(model: str, routes: dict[str, list[str]]) -> OmpAgentConfig:
    """Validate one Omp agent route configuration."""
    return OmpAgentConfig.model_validate(
        {"type": "omp", "model": model, "vercel_gateway_only": routes}
    )


def main() -> int:
    """Check mixed-route acceptance and Gateway-parent enforcement."""
    codex_parent = "openai-codex/gpt-6.2-sol:low"
    validate(codex_parent, REVIEW_RESTRICTION)

    gateway_parent = "vercel-ai-gateway/openai/gpt-6.1-sol:low"
    complete_routes = {
        gateway_parent: ["openai"],
        **REVIEW_RESTRICTION,
    }
    validate(gateway_parent, complete_routes)

    try:
        validate(gateway_parent, REVIEW_RESTRICTION)
    except ValidationError:
        pass
    else:
        raise AssertionError("a Gateway parent without its own restriction was accepted")

    print("mixed Omp Gateway route checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
