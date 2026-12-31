"""SMTP EmailSender implementation (supports Gmail App Password and Brevo/SES/Resend SMTP)."""

from __future__ import annotations

import contextlib
import smtplib
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from types import TracebackType

from newsletter.config import Settings, get_settings
from newsletter.deliver.base import EmailPayload, EmailSender
from newsletter.deliver.tokens import sign_manage_token


def build_mime_message(payload: EmailPayload) -> EmailMessage:
    """Construct a multipart/alternative email with Message-ID, Date, and RFC 8058 headers."""
    msg = EmailMessage()
    msg["Subject"] = payload.subject
    msg["From"] = payload.from_email
    msg["To"] = payload.to_email
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain="sourceproof-ai.local")
    unsub_parts: list[str] = []
    if payload.unsubscribe_url:
        unsub_parts.append(f"<{payload.unsubscribe_url}>")
    if payload.unsubscribe_mailto:
        unsub_parts.append(f"<mailto:{payload.unsubscribe_mailto}?subject=Unsubscribe>")
    if unsub_parts:
        msg["List-Unsubscribe"] = ", ".join(unsub_parts)
    if payload.unsubscribe_url:
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content(payload.text_body)
    msg.add_alternative(payload.html_body, subtype="html")
    return msg


class SMTPSender(EmailSender):
    """Sends emails over STARTTLS SMTP, reusing one connection when used as a context manager."""

    def __init__(self, settings: Settings | None = None, *, throttle_seconds: float = 0.5) -> None:
        self.settings = settings or get_settings()
        self.throttle_seconds = throttle_seconds
        self._conn: smtplib.SMTP | None = None

    def _open(self) -> smtplib.SMTP:
        if not self.settings.smtp_user or not self.settings.smtp_password:
            raise RuntimeError("SMTP_USER and SMTP_PASSWORD must be configured to send email.")
        server = smtplib.SMTP(self.settings.smtp_host, self.settings.smtp_port, timeout=20)
        server.ehlo()
        server.starttls()
        server.login(self.settings.smtp_user, self.settings.smtp_password)
        return server

    def __enter__(self) -> SMTPSender:
        self._conn = self._open()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._conn is not None:
            with contextlib.suppress(Exception):
                self._conn.quit()
            self._conn = None

    def send(self, payload: EmailPayload) -> None:
        msg = build_mime_message(payload)
        if self._conn is not None:
            self._conn.send_message(msg)
        else:
            with self._open() as server:
                server.send_message(msg)
        if self.throttle_seconds > 0:
            time.sleep(self.throttle_seconds)


def send_to_subscribers(
    *,
    sender: EmailSender,
    subscribers: list[dict[str, str]],
    render_for_persona: dict[str, tuple[str, str, str]],
    from_email: str,
    already_sent_ids: set[str] | None = None,
    suppressed_emails: set[str] | None = None,
    daily_limit: int = 100,
    send_enabled: bool = False,
    site_base_url: str = "",
    edge_unsubscribe_base_url: str = "",
    unsubscribe_mailto: str = "",
    manage_token_secret: str = "",
    issue_date: str = "",
) -> list[dict[str, str]]:
    """Send persona-matched variants idempotently with per-subscriber signed HMAC tokens."""
    sent_set = already_sent_ids or set()
    suppressed = {e.strip().lower() for e in (suppressed_emails or set())}
    records: list[dict[str, str]] = []
    sent_count = 0
    base = site_base_url.rstrip("/")

    for sub in subscribers:
        sub_id = str(sub["id"])
        email = str(sub["email"]).strip().lower()
        if email in suppressed:
            records.append({"subscriber_id": sub_id, "status": "skipped", "error": "suppressed"})
            continue
        if sub_id in sent_set:
            records.append({"subscriber_id": sub_id, "status": "skipped", "error": "already_sent"})
            continue
        if sent_count >= daily_limit:
            records.append({"subscriber_id": sub_id, "status": "skipped", "error": "daily_limit"})
            continue

        persona = str(sub.get("persona") or "default")
        subject, html_tmpl, text_tmpl = render_for_persona.get(persona) or render_for_persona["default"]

        ver = int(sub.get("token_version", 1))
        if manage_token_secret:
            manage_tok = sign_manage_token(sub_id, "manage", ver, manage_token_secret)
            unsub_tok = sign_manage_token(sub_id, "unsub", ver, manage_token_secret)
            feedback_tok = sign_manage_token(sub_id, "feedback", ver, manage_token_secret)
        else:
            manage_tok = str(sub.get("manage_token") or "")
            unsub_tok = manage_tok
            feedback_tok = manage_tok

        manage_url = f"{base}/preferences/?t={manage_tok}" if (base and manage_tok) else (f"{base}/preferences/" if base else "#")
        unsub_page_url = f"{base}/unsubscribe/?t={unsub_tok}" if (base and unsub_tok) else (f"{base}/unsubscribe/" if base else "#")
        feedback_url = (
            f"{base}/feedback/?issue={issue_date}&t={feedback_tok}"
            if (base and feedback_tok)
            else (f"{base}/feedback/?issue={issue_date}" if base else "#")
        )

        html_body = (
            html_tmpl.replace("{{MANAGE_URL}}", manage_url)
            .replace("{{UNSUB_URL}}", unsub_page_url)
            .replace("{{FEEDBACK_URL}}", feedback_url)
        )
        text_body = (
            text_tmpl.replace("{{MANAGE_URL}}", manage_url)
            .replace("{{UNSUB_URL}}", unsub_page_url)
            .replace("{{FEEDBACK_URL}}", feedback_url)
        )

        if edge_unsubscribe_base_url and unsub_tok:
            header_unsub_url: str | None = f"{edge_unsubscribe_base_url.rstrip('/')}?t={unsub_tok}"
        elif base and unsub_tok:
            header_unsub_url = unsub_page_url
        else:
            header_unsub_url = None

        if not send_enabled:
            records.append({"subscriber_id": sub_id, "status": "skipped", "error": "send_disabled"})
            continue

        try:
            sender.send(
                EmailPayload(
                    to_email=email,
                    subject=subject,
                    html_body=html_body,
                    text_body=text_body,
                    from_email=from_email,
                    unsubscribe_url=header_unsub_url,
                    unsubscribe_mailto=unsubscribe_mailto or None,
                )
            )
            records.append({"subscriber_id": sub_id, "status": "sent", "error": ""})
            sent_count += 1
        except Exception as exc:
            records.append({"subscriber_id": sub_id, "status": "failed", "error": str(exc)[:300]})

    return records
