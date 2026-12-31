"""Abstract EmailSender interface for swappable delivery providers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class EmailPayload:
    """Single transactional email payload with HTML, plain-text, and RFC 8058 unsubscribe headers."""

    to_email: str
    subject: str
    html_body: str
    text_body: str
    from_email: str
    unsubscribe_url: str | None = None
    unsubscribe_mailto: str | None = None


class EmailSender(ABC):
    """Interface implemented by SMTP (Gmail/Brevo) or test fakes."""

    @abstractmethod
    def send(self, payload: EmailPayload) -> None:
        """Deliver a single email payload, raising on failure."""
