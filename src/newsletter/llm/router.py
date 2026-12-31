"""Role-based model router loaded from `config/models.yaml`."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from newsletter.config import load_models_config


@dataclass(frozen=True)
class RoleConfig:
    """Model and execution settings for a logical LLM role."""

    role: str
    provider: str
    model: str | None
    temperature: float
    thinking_budget: int | None
    max_output_tokens: int
    fallback_role: str | None
    enabled: bool = True
    optional: bool = False
    max_calls_per_run: int | None = None
    min_interval_seconds: float = 0.0
    description: str = ""


class ModelRouter:
    """Resolves logical roles (e.g. `writer`, `judge`) to configured models."""

    def __init__(self, raw_config: dict[str, Any]) -> None:
        self.defaults: dict[str, Any] = raw_config.get("defaults", {})
        roles_raw: dict[str, Any] = raw_config.get("roles", {})
        self._roles: dict[str, RoleConfig] = {}
        for role_name, cfg in roles_raw.items():
            if not isinstance(cfg, dict):
                continue
            self._roles[role_name] = RoleConfig(
                role=role_name,
                provider=str(cfg.get("provider", "google")),
                model=str(cfg["model"]) if cfg.get("model") else None,
                temperature=float(cfg.get("temperature", 0.0)),
                thinking_budget=(
                    int(cfg["thinking_budget"]) if cfg.get("thinking_budget") is not None else None
                ),
                max_output_tokens=int(cfg.get("max_output_tokens", 4096)),
                fallback_role=str(cfg["fallback_role"]) if cfg.get("fallback_role") else None,
                enabled=bool(cfg.get("enabled", True)),
                optional=bool(cfg.get("optional", False)),
                max_calls_per_run=(
                    int(cfg["max_calls_per_run"]) if cfg.get("max_calls_per_run") is not None else None
                ),
                min_interval_seconds=float(cfg.get("min_interval_seconds", 0.0)),
                description=str(cfg.get("description", "")),
            )

    @classmethod
    def from_yaml(cls, config_dir: Path | None = None) -> ModelRouter:
        """Instantiate router from `config/models.yaml`."""
        return cls(load_models_config(config_dir))

    @property
    def roles(self) -> dict[str, RoleConfig]:
        """All configured roles."""
        return dict(self._roles)

    def get(self, role: str) -> RoleConfig:
        """Return configuration for a role, raising KeyError if unknown."""
        if role not in self._roles:
            raise KeyError(f"Unknown LLM role: '{role}'. Known roles: {sorted(self._roles)}")
        return self._roles[role]

    def get_fallback(self, role: str) -> RoleConfig | None:
        """Return the configured fallback RoleConfig, if any."""
        cfg = self.get(role)
        if not cfg.fallback_role:
            return None
        fallback = self._roles.get(cfg.fallback_role)
        if fallback and fallback.enabled and fallback.model:
            return fallback
        return None

    def active_model_map(self) -> dict[str, str]:
        """Return role -> model string mapping for audit records."""
        return {
            name: cfg.model
            for name, cfg in self._roles.items()
            if cfg.enabled and cfg.model
        }
