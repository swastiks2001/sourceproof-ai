"""Tests for Round 2 Section B: HMAC stateless tokens, placeholder substitution, suppression & migration 008."""

from pathlib import Path

import pytest

from newsletter.deliver.base import EmailPayload, EmailSender
from newsletter.deliver.smtp_sender import send_to_subscribers
from newsletter.deliver.tokens import sign_manage_token, verify_manage_token


class _RecordingSender(EmailSender):
    def __init__(self, fail_all: bool = False) -> None:
        self.sent: list[EmailPayload] = []
        self.fail_all = fail_all

    def send(self, payload: EmailPayload) -> None:
        if self.fail_all:
            raise RuntimeError("SMTP refused")
        self.sent.append(payload)


def test_hmac_token_round_trip_and_tamper_rejection() -> None:
    secret = "a-very-strong-test-secret-32-chars!!"
    tok = sign_manage_token("11111111-1111-1111-1111-111111111111", "manage", 2, secret)
    assert verify_manage_token(tok, secret, expected_purpose="manage") == (
        "11111111-1111-1111-1111-111111111111",
        "manage",
        2,
    )
    assert verify_manage_token(tok, secret, expected_purpose="unsub") is None
    assert verify_manage_token(tok[:-1] + ("0" if tok[-1] != "0" else "1"), secret) is None
    assert verify_manage_token(tok, "different-secret-0000000000000000") is None
    with pytest.raises(ValueError):
        sign_manage_token("11111111-1111-1111-1111-111111111111", "manage", 1, "")


def test_send_to_subscribers_signs_urls_and_skips_suppressed() -> None:
    sender = _RecordingSender()
    secret = "test-manage-token-secret-32-bytes!"
    subs = [
        {"id": "sub-1", "email": "ok@example.com", "persona": "engineer", "token_version": 3},
        {"id": "sub-2", "email": "bounced@example.com", "persona": "engineer", "token_version": 1},
    ]
    rendered = {
        "default": (
            "Subject",
            '<a href="{{MANAGE_URL}}">Prefs</a> <a href="{{UNSUB_URL}}">Unsub</a> <a href="{{FEEDBACK_URL}}">Rate</a>',
            "Prefs: {{MANAGE_URL}}\nUnsub: {{UNSUB_URL}}\nRate: {{FEEDBACK_URL}}",
        )
    }
    res = send_to_subscribers(
        sender=sender,
        subscribers=subs,
        render_for_persona=rendered,
        from_email="SourceProof AI <hi@example.com>",
        suppressed_emails={"bounced@example.com"},
        send_enabled=True,
        site_base_url="https://swastiks2001.github.io/sourceproof-ai",
        edge_unsubscribe_base_url="https://proj.supabase.co/functions/v1/one-click-unsubscribe",
        unsubscribe_mailto="unsub@example.com",
        manage_token_secret=secret,
        issue_date="2026-12-31",
    )
    statuses = {r["subscriber_id"]: r["status"] for r in res}
    assert statuses["sub-1"] == "sent"
    assert statuses["sub-2"] == "skipped"
    assert len(sender.sent) == 1
    msg = sender.sent[0]
    assert "{{MANAGE_URL}}" not in msg.html_body
    assert "{{UNSUB_URL}}" not in msg.html_body
    assert "{{FEEDBACK_URL}}" not in msg.html_body
    assert "/preferences/?t=sub-1.manage.3." in msg.html_body
    assert "/unsubscribe/?t=sub-1.unsub.3." in msg.html_body
    assert "/feedback/?issue=2026-12-31&t=sub-1.feedback.3." in msg.html_body
    assert msg.unsubscribe_url is not None
    assert "one-click-unsubscribe?t=sub-1.unsub.3." in msg.unsubscribe_url
    assert msg.unsubscribe_mailto == "unsub@example.com"


def test_migration_008_drops_legacy_token_and_adds_signed_rpc() -> None:
    sql = Path("src/newsletter/store/migrations/008_hmac_tokens_drop_legacy_and_feedback.sql").read_text(
        encoding="utf-8"
    )
    assert "DROP COLUMN IF EXISTS token" in sql
    assert "token_version" in sql
    assert "private_config" in sql
    assert "_verify_signed_token" in sql
    assert "submit_feedback_by_token" in sql
