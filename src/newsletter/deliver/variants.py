"""Build per-role newsletter variants (max 5 roles, never per subscriber)."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from newsletter.config import load_personas_config
from newsletter.rag.embeddings import cosine_similarity


def boost_order_by_stack_tags(
    items: list[dict[str, Any]],
    stack_embedding: list[float] | None,
) -> list[dict[str, Any]]:
    """Reorder items by cosine similarity to a subscriber's stack tags without extra LLM calls."""
    if not stack_embedding:
        return list(items)
    return sorted(
        items,
        key=lambda it: (
            cosine_similarity(it.get("embedding", []), stack_embedding)
            if it.get("embedding")
            else 0.0,
            float(it.get("signal_score", 0)),
        ),
        reverse=True,
    )


def build_persona_variant(
    issue: dict[str, Any],
    persona: str,
    *,
    persona_label: str | None = None,
) -> dict[str, Any]:
    """Return a copy of `issue` customized with the given role's lens line per item."""
    variant = deepcopy(issue)
    variant["persona"] = persona
    variant["persona_label"] = persona_label or persona.replace("_", " ").title()
    for item in variant.get("items", []):
        lenses = item.get("lenses") or {}
        if persona in lenses:
            item["lens_line"] = lenses[persona]
        elif lenses:
            item["lens_line"] = next(iter(lenses.values()))
        else:
            item["lens_line"] = item.get("lens_line", "")
    return variant


def build_all_persona_variants(issue: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Build one issue variant for every role in `config/personas.yaml` plus `default`."""
    personas_cfg = load_personas_config()
    personas: dict[str, Any] = personas_cfg.get("personas", {})
    default_key = str(personas_cfg.get("default_persona", "engineer"))

    variants: dict[str, dict[str, Any]] = {}
    for key, meta in personas.items():
        label = str(meta.get("label", key))
        variants[key] = build_persona_variant(issue, key, persona_label=label)

    if default_key in variants:
        default_variant = deepcopy(variants[default_key])
        default_variant["persona"] = "default"
        variants["default"] = default_variant
    else:
        variants["default"] = build_persona_variant(issue, "default", persona_label="All Readers")

    return variants
