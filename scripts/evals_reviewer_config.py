"""Read the configuration that binds a reviewer-quality record to an arm."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ReviewerConfig:
    """The reviewer selector and the exact configuration files that set it."""

    selector: str
    experiment: dict[str, Any]
    experiment_sha256: str
    overlay: dict[str, Any]
    overlay_path: Path
    overlay_sha256: str

    @property
    def requires_usd(self) -> bool:
        """Require numeric prices for a Vercel AI Gateway reviewer."""
        return self.selector.startswith("vercel-ai-gateway/")


def load_reviewer_config(path: Path) -> ReviewerConfig:
    """Resolve the route overlay and fingerprint the same bytes used for selection."""
    try:
        import yaml
    except ImportError as exc:
        raise ValueError("PyYAML is required to read reviewer configuration; use uv run --frozen") from exc

    try:
        experiment_bytes = path.read_bytes()
        experiment = yaml.safe_load(experiment_bytes)
        route_args = experiment["defaults"]["agent"]["extra_args"]
        route = route_args[route_args.index("--config") + 1]
        overlay_path = path.resolve().parent.parent / "fixtures" / "reviewer-quality" / "shared" / route
        overlay_bytes = overlay_path.read_bytes()
        overlay = yaml.safe_load(overlay_bytes)
        selector = overlay["modelRoles"]["review"]
        if not isinstance(selector, str) or not selector:
            raise ValueError("modelRoles.review must name a reviewer selector")
    except (AttributeError, IndexError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"invalid reviewer configuration {path}: {exc}") from exc
    return ReviewerConfig(
        selector, experiment, sha256(experiment_bytes).hexdigest(),
        overlay, overlay_path, sha256(overlay_bytes).hexdigest(),
    )
