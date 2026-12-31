"""Unit tests for MIME headers, idempotent send_log logic, and Astro JSON issue writer."""

import json
from pathlib import Path

from newsletter.deliver.base import EmailPayload
from newsletter.deliver.smtp_sender import build_mime_message, send_to_subscribers
from newsletter.render.site import write_issue_json


class _FakeSender:
    def __init__(self) -> None:
        self.sent: list[EmailPayload] = []

    def send(self, payload: EmailPayload) -> None:
        self.sent.append(payload)


def test_build_mime_message_has_list_unsubscribe() -> None:
    msg = build_mime_message(
        EmailPayload(
            to_email="reader@example.com",
            subject="Daily AI Brief",
            html_body="<p>Hello</p>",
            text_body="Hello",
            from_email="news@example.com",
            unsubscribe_url="https://example.com/unsubscribe.html?token=abc",
        )
    )
    assert msg["List-Unsubscribe"] == "<https://example.com/unsubscribe.html?token=abc>"
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"


def test_send_to_subscribers_is_idempotent_and_respects_limit() -> None:
    fake = _FakeSender()
    subs = [
        {"id": "1", "email": "a@example.com", "persona": "engineer", "token": "t1"},
        {"id": "2", "email": "b@example.com", "persona": "researcher", "token": "t2"},
        {"id": "3", "email": "c@example.com", "persona": "default", "token": "t3"},
    ]
    variants = {
        "engineer": ("Subj", "<p>Eng</p>", "Eng"),
        "researcher": ("Subj", "<p>Res</p>", "Res"),
        "default": ("Subj", "<p>Def</p>", "Def"),
    }
    records = send_to_subscribers(
        sender=fake,
        subscribers=subs,
        render_for_persona=variants,
        from_email="news@example.com",
        already_sent_ids={"1"},
        daily_limit=1,
        send_enabled=True,
        site_base_url="https://example.github.io/sourceproof-ai",
    )
    by_id = {r["subscriber_id"]: r["status"] for r in records}
    assert by_id == {"1": "skipped", "2": "sent", "3": "skipped"}
    assert len(fake.sent) == 1
    assert fake.sent[0].html_body == "<p>Res</p>"


def test_write_issue_json_outputs_real_content_collection(tmp_path: Path) -> None:
    dest = write_issue_json(
        tmp_path,
        issue_date="2026-12-31",
        issue_number=1,
        headline="Real Issue Test",
        read_minutes=4,
        verified_count=3,
        self_reported_count=1,
        rumor_count=0,
        dropped_count=2,
        stories=[{"id": "s1", "title": "Story 1", "category": "Open Source", "signalScore": 84, "signalLabel": "Shipped & verifiable", "blurb": "Test.", "receipts": []}],
    )
    assert dest.exists()
    data = json.loads(dest.read_text(encoding="utf-8"))
    assert data["number"] == "001"
    assert data["headline"] == "Real Issue Test"
    assert data["droppedCount"] == 2
