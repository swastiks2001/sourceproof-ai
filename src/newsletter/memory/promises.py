"""Promise Ledger: track forward-looking AI claims and kept/overdue/broken transitions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any


@dataclass
class PromiseRecord:
    """In-memory representation of a Promise Ledger entry."""

    id: str
    entity: str
    promise: str
    made_at: date
    due_estimate: date | None = None
    status: str = "open"  # open | kept | overdue | broken | unclear
    evidence_article_id: str | None = None
    resolved_at: datetime | None = None


def refresh_promise_statuses(
    promises: list[PromiseRecord],
    *,
    today: date | None = None,
) -> list[PromiseRecord]:
    """Mark open promises whose `due_estimate` has passed as `overdue`."""
    ref = today or datetime.now(UTC).date()
    for p in promises:
        if p.status == "open" and p.due_estimate is not None and p.due_estimate < ref:
            p.status = "overdue"
    return promises


def mark_promise_kept(
    promise: PromiseRecord,
    evidence_article_id: str,
    *,
    resolved_at: datetime | None = None,
) -> PromiseRecord:
    """Transition a promise to `kept` with a verified evidence article link."""
    promise.status = "kept"
    promise.evidence_article_id = evidence_article_id
    promise.resolved_at = resolved_at or datetime.now(UTC)
    return promise


def summarize_promise_ledger(promises: list[PromiseRecord]) -> dict[str, list[dict[str, Any]]]:
    """Group promises for the weekly edition and public ledger page."""
    grouped: dict[str, list[dict[str, Any]]] = {"kept": [], "overdue": [], "open": [], "broken": []}
    for p in promises:
        bucket = grouped.setdefault(p.status, [])
        bucket.append(
            {
                "id": p.id,
                "entity": p.entity,
                "promise": p.promise,
                "made_at": str(p.made_at),
                "due_estimate": str(p.due_estimate) if p.due_estimate else None,
                "status": p.status,
                "evidence_article_id": p.evidence_article_id,
            }
        )
    return grouped
