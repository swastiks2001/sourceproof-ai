"""In-memory and DB-backed source health state helper."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class SourceHealthState:
    """Tracks consecutive failures and degrades/disables unhealthy feeds."""

    source_name: str
    consecutive_failures: int = 0
    status: str = "healthy"
    last_error: str | None = None

    def record_success(self) -> str:
        self.consecutive_failures = 0
        self.status = "healthy"
        self.last_error = None
        return self.status

    def record_failure(
        self,
        error: str,
        *,
        degraded_after: int = 3,
        disabled_after: int = 7,
    ) -> str:
        self.consecutive_failures += 1
        self.last_error = error
        if self.consecutive_failures >= disabled_after:
            self.status = "disabled"
        elif self.consecutive_failures >= degraded_after:
            self.status = "degraded"
        else:
            self.status = "healthy"
        return self.status
