"""Application settings and YAML configuration loaders."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def find_project_root() -> Path:
    """Resolve the repository root containing `config/` and `prompts/`."""
    here = Path(__file__).resolve()
    for parent in [here.parent, *here.parents]:
        if (parent / "config").is_dir() and (parent / "prompts").is_dir():
            return parent
    return Path.cwd()


class Settings(BaseSettings):
    """Runtime settings sourced from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Branding (zero hardcoded product names)
    product_name: str = "SourceProof AI"
    product_tagline: str = "AI news, with receipts"
    product_slug: str = "sourceproof-ai"
    bot_user_agent: str = "SourceProofAIBot/1.0"
    site_base_url: str = "https://example.github.io/sourceproof-ai"

    # Paths
    config_dir: Path = Field(default_factory=lambda: find_project_root() / "config")
    prompts_dir: Path = Field(default_factory=lambda: find_project_root() / "prompts")
    site_dir: Path = Field(default_factory=lambda: find_project_root() / "site")
    out_dir: Path = Field(default_factory=lambda: find_project_root() / "out")

    # Core LLM & Embeddings
    google_api_key: str = ""
    embedding_model: str = "gemini-embedding-001"
    embedding_dimensions: int = Field(default=768, ge=128, le=2000)
    max_llm_calls_per_run: int = Field(default=100, ge=1)

    # Optional cross-family judge
    groq_api_key: str = ""

    # Optional observability
    langsmith_api_key: str = ""
    langsmith_project: str = "sourceproof-ai"

    # Database (Supabase Session Pooler for IPv4 GitHub runners)
    database_url: str = ""

    # Optional enrichment auth
    github_token: str = ""

    # Feature flags
    enable_search_grounding: bool = False
    enable_url_context: bool = False
    enable_illustrator: bool = False
    enable_ask_archive: bool = False
    auto_merge_low_risk: bool = False

    # Pipeline controls
    lookback_hours: int = 36
    max_items: int = 7
    min_items: int = 5
    thread_threshold: float = 0.85
    heal_max_iterations: int = 2
    eval_regression_tolerance: float = 0.1

    # Email delivery & signed subscriber tokens (never hardcoded)
    send_enabled: bool = False
    daily_send_limit: int = 100
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    from_email: str = ""
    owner_email: str = ""
    manage_token_secret: str = ""
    edge_unsubscribe_base_url: str = ""
    unsubscribe_mailto: str = ""


def load_yaml(path: Path) -> dict[str, Any]:
    """Load a YAML mapping from disk safely."""
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data if isinstance(data, dict) else {}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached runtime settings."""
    return Settings()


def load_models_config(config_dir: Path | None = None) -> dict[str, Any]:
    """Load `config/models.yaml`."""
    base = config_dir or get_settings().config_dir
    return load_yaml(base / "models.yaml")


def load_thresholds_config(config_dir: Path | None = None) -> dict[str, Any]:
    """Load `config/thresholds.yaml`."""
    base = config_dir or get_settings().config_dir
    return load_yaml(base / "thresholds.yaml")


def load_sources_config(config_dir: Path | None = None) -> dict[str, Any]:
    """Load `config/sources.yaml`."""
    base = config_dir or get_settings().config_dir
    return load_yaml(base / "sources.yaml")


def load_signal_config(config_dir: Path | None = None) -> dict[str, Any]:
    """Load `config/signal.yaml`."""
    base = config_dir or get_settings().config_dir
    return load_yaml(base / "signal.yaml")


def load_personas_config(config_dir: Path | None = None) -> dict[str, Any]:
    """Load `config/personas.yaml`."""
    base = config_dir or get_settings().config_dir
    return load_yaml(base / "personas.yaml")
