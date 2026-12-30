"""Proposal schema and safety guardrails for the weekly self-improvement agent."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ImprovementProposal:
    """At most ONE focused candidate change per weekly improver run."""

    title: str
    change_kind: str  # prompt | threshold | signal_weight | source
    target_metric: str
    files_changed: list[str] = field(default_factory=list)
    diagnosis: str = ""
    lowers_faithfulness_threshold: bool = False
    lowers_signal_honesty_threshold: bool = False
    weakens_gate1: bool = False


def validate_proposal_guardrails(proposal: ImprovementProposal) -> tuple[bool, list[str]]:
    """Enforce hard safety rules so the improver cannot game the judge or weaken checks."""
    violations: list[str] = []
    if proposal.weakens_gate1:
        violations.append("Cannot weaken Gate 1 deterministic checks.")
    if proposal.lowers_faithfulness_threshold:
        violations.append("Cannot lower faithfulness threshold.")
    if proposal.lowers_signal_honesty_threshold:
        violations.append("Cannot lower signal_honesty threshold.")

    touches_judge = any("judge" in f.lower() for f in proposal.files_changed)
    touches_writer = any("write" in f.lower() for f in proposal.files_changed)
    if touches_judge and touches_writer:
        violations.append("Cannot modify judge and writer prompts in the same PR.")

    return (len(violations) == 0), violations
