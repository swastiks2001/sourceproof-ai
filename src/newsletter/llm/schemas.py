"""Pydantic structured output schemas for all LLM roles."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Category = Literal[
    "Big Stories",
    "Research",
    "Models & Tools",
    "Open Source",
    "Industry & Funding",
    "Policy & Safety",
]


class RankedArticle(BaseModel):
    """Output for a single ranked candidate article."""

    article_id: str
    relevance_score: int = Field(ge=0, le=10)
    category: Category
    reason: str


class RankBatchOutput(BaseModel):
    """Batch ranking result."""

    items: list[RankedArticle]


class NoveltyOutput(BaseModel):
    """Comparison of a new article against prior thread events."""

    is_novel: bool
    what_changed: str
    reasoning: str


class ExtractedClaim(BaseModel):
    """A single verifiable claim extracted from an article."""

    claim: str
    claim_type: Literal["benchmark", "capability", "availability", "pricing", "other"]
    self_reported: bool
    supported_by_primary: bool


class ExtractedClaimsOutput(BaseModel):
    """All claims and evidence flags extracted from one story."""

    claims: list[ExtractedClaim] = Field(default_factory=list)
    third_party_benchmark: bool = False
    available_now: bool = False
    hype_phrase_count: int = Field(default=0, ge=0)
    rationale: str = ""


class ExtractedPromise(BaseModel):
    """Forward-looking claim tracked in the Promise Ledger."""

    entity: str
    promise: str
    due_estimate: str | None = Field(
        default=None, description="ISO date YYYY-MM-DD if explicitly stated or inferable, else null"
    )


class ExtractedPromisesOutput(BaseModel):
    """Promises extracted from a story."""

    promises: list[ExtractedPromise] = Field(default_factory=list)


class ExtractedClaimsItem(BaseModel):
    """Claims and evidence flags for one story inside a batched extraction response."""

    article_id: str
    claims: list[ExtractedClaim] = Field(default_factory=list)
    third_party_benchmark: bool = False
    available_now: bool = False
    hype_phrase_count: int = Field(default=0, ge=0)
    rationale: str = ""


class ExtractedClaimsBatchOutput(BaseModel):
    """Batched claims & signal evidence across multiple stories in a single call."""

    items: list[ExtractedClaimsItem] = Field(default_factory=list)


class WrittenItem(BaseModel):
    """Written newsletter blurb for a single item."""

    title: str
    blurb: str
    try_it: str | None = None
    receipt_urls: list[str] = Field(default_factory=list)


class WrittenBatchEntry(BaseModel):
    """Single item entry inside a batched write response."""

    article_id: str
    title: str
    blurb: str
    try_it: str | None = None
    receipt_urls: list[str] = Field(default_factory=list)


class WrittenBatchOutput(BaseModel):
    """Batched newsletter blurbs across multiple stories in a single LLM call."""

    items: list[WrittenBatchEntry] = Field(default_factory=list)


class RoleLensSet(BaseModel):
    """Role-specific 'Why it matters for you' lines for one story."""

    article_id: str
    lenses: dict[str, str]


class LensBatchOutput(BaseModel):
    """Batched role lenses for multiple items."""

    items: list[RoleLensSet]


class StatTile(BaseModel):
    """Source-grounded metric displayed in the 'BY THE NUMBERS' 3-tile row."""

    value: str
    label: str


class GlanceItem(BaseModel):
    """Compact row in the 'TODAY AT A GLANCE' block."""

    article_id: str
    headline: str


class EditorOutput(BaseModel):
    """Issue-level editorial copy powering 'The Proof Receipt' masthead and glance blocks."""

    subject: str
    intro: str
    tldr: list[str] = Field(min_length=1, max_length=3)
    read_one_article_id: str
    read_one_reason: str
    masthead_headline: str = ""
    preheader: str = ""
    issue_number: int = 1
    glance_items: list[GlanceItem] = Field(default_factory=list, max_length=5)
    by_the_numbers: list[StatTile] = Field(default_factory=list, max_length=3)
    stats: list[StatTile] = Field(default_factory=list, max_length=3)


class JudgeClaimCheck(BaseModel):
    """Faithfulness check for an individual claim."""

    claim: str
    supported: bool
    note: str = ""


FailureTag = Literal[
    "hallucination",
    "overstated_signal",
    "missing_why",
    "too_long",
    "jargon",
    "stale",
    "duplicate",
    "not_novel",
    "weak_subject",
    "off_topic",
    "bad_context",
    "generic_lens",
]


class JudgeItemScore(BaseModel):
    """Structured LLM-as-a-judge evaluation for one newsletter item."""

    article_id: str
    claim_checks: list[JudgeClaimCheck] = Field(default_factory=list)
    faithfulness_reasoning: str
    faithfulness: int = Field(ge=1, le=5)
    signal_honesty_reasoning: str
    signal_honesty: int = Field(ge=1, le=5)
    newsworthiness_reasoning: str = ""
    newsworthiness: int = Field(default=3, ge=1, le=5)
    relevance: int = Field(ge=1, le=5)
    clarity: int = Field(ge=1, le=5)
    insight: int = Field(ge=1, le=5)
    context_use: int = Field(ge=1, le=5)
    lens_quality: int = Field(ge=1, le=5)
    failure_tags: list[FailureTag] = Field(default_factory=list)


class JudgeBatchOutput(BaseModel):
    """Judge evaluation across a batch of items and optional issue copy."""

    items: list[JudgeItemScore]
    subject_score: int | None = Field(default=None, ge=1, le=5)
    intro_score: int | None = Field(default=None, ge=1, le=5)
    balance_score: int | None = Field(default=None, ge=1, le=5)
    tone_score: int | None = Field(default=None, ge=1, le=5)
    budget_respected: bool | None = None
    issue_notes: str = ""


SCHEMA_REGISTRY: dict[str, type[BaseModel]] = {
    "RankBatchOutput": RankBatchOutput,
    "NoveltyOutput": NoveltyOutput,
    "ExtractedClaimsOutput": ExtractedClaimsOutput,
    "ExtractedPromisesOutput": ExtractedPromisesOutput,
    "WrittenItem": WrittenItem,
    "LensBatchOutput": LensBatchOutput,
    "EditorOutput": EditorOutput,
    "JudgeBatchOutput": JudgeBatchOutput,
}
