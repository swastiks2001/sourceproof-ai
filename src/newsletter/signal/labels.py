"""Signal label rules derived strictly from objective evidence."""

from __future__ import annotations


def assign_signal_label(
    *,
    has_primary_source: bool,
    has_verified_artifact: bool,
    artifact_kinds: set[str],
    available_now: bool,
    distinct_sources: int,
    labels_cfg: dict[str, str] | None = None,
) -> str:
    """Assign one of the four canonical Signal labels from objective evidence."""
    labels = labels_cfg or {}
    shipped = labels.get("shipped_verifiable", "Shipped & verifiable")
    announced = labels.get("announced_unavailable", "Announced, not available")
    research = labels.get("research_result", "Research result")
    rumor = labels.get("single_source_rumor", "Single-source / rumor")

    if has_verified_artifact and available_now and artifact_kinds.intersection({"repo", "model", "dataset", "demo", "pricing", "docs"}):
        return shipped
    if "paper" in artifact_kinds and (has_primary_source or has_verified_artifact):
        return research
    if distinct_sources <= 1 and not has_primary_source:
        return rumor
    if has_primary_source or distinct_sources >= 2:
        return announced
    return rumor
