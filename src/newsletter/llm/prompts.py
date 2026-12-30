"""Versioned YAML prompt loader backed by `prompts/registry.yaml`."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from newsletter.config import get_settings, load_yaml


@dataclass(frozen=True)
class PromptSpec:
    """Loaded versioned prompt specification."""

    id: str
    version: str
    description: str
    system: str
    user: str
    output_schema: str | None
    changelog: str
    source_file: str


def load_registry(prompts_dir: Path | None = None) -> dict[str, str]:
    """Return mapping of prompt id -> active YAML filename."""
    base = prompts_dir or get_settings().prompts_dir
    data = load_yaml(base / "registry.yaml")
    active = data.get("active", {})
    if not isinstance(active, dict):
        raise ValueError("prompts/registry.yaml must define an 'active' mapping.")
    return {str(k): str(v) for k, v in active.items()}


def load_prompt_file(path: Path) -> PromptSpec:
    """Load a single prompt YAML file into a PromptSpec."""
    data: dict[str, Any] = load_yaml(path)
    required = ("id", "version", "system", "user")
    missing = [key for key in required if not data.get(key)]
    if missing:
        raise ValueError(f"Prompt file {path} missing required keys: {', '.join(missing)}")
    return PromptSpec(
        id=str(data["id"]),
        version=str(data["version"]),
        description=str(data.get("description", "")),
        system=str(data["system"]),
        user=str(data["user"]),
        output_schema=str(data["output_schema"]) if data.get("output_schema") else None,
        changelog=str(data.get("changelog", "")),
        source_file=path.name,
    )


def get_active_prompt(
    prompt_id: str,
    prompts_dir: Path | None = None,
    overrides: dict[str, str] | None = None,
) -> PromptSpec:
    """Load the active version of a prompt id (with optional filename override)."""
    base = prompts_dir or get_settings().prompts_dir
    registry = load_registry(base)
    filename = (overrides or {}).get(prompt_id) or registry.get(prompt_id)
    if not filename:
        raise KeyError(f"Prompt id '{prompt_id}' not found in prompts/registry.yaml")
    return load_prompt_file(base / filename)


def get_active_versions(prompts_dir: Path | None = None) -> dict[str, str]:
    """Return mapping of prompt id -> active version string for audit logging."""
    base = prompts_dir or get_settings().prompts_dir
    registry = load_registry(base)
    versions: dict[str, str] = {}
    for prompt_id, filename in registry.items():
        path = base / filename
        if path.exists():
            versions[prompt_id] = load_prompt_file(path).version
    return versions
