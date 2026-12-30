"""Unit tests for SMTP payload formatting, idempotent send_log logic, and static site builder."""

from pathlib import Path

from newsletter.deliver.base import EmailPayload
from newsletter.deliver.smtp_sender import build_mime_message, send_to_subscribers
from newsletter.render.site import write_issue_site_pages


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


def test_write_issue_site_pages(tmp_path: Path) -> None:
    paths = write_issue_site_pages(
        tmp_path,
        product_name="SourceProof AI",
        product_tagline="AI news, with receipts",
        issue_date="2026-12-30",
        issue_html="<html><body>Issue</body></html>",
        scorecard_html="<html><body>Scorecard</body></html>",
        threads=[{"id": "t1", "title": "Model X", "signal_score": 88, "signal_label": "Shipped & verifiable", "events": [{"event_date": "2026-12-30", "what_changed": "Weights released."}]}],
        promises=[{"entity": "Lab A", "status": "open", "promise": "Open-source weights next month."}],
    )
    assert paths["index"].exists()
    assert paths["archive"].exists()
    assert paths["scorecard"].exists()
    assert paths["promises"].exists()
    assert (tmp_path / "threads" / "t1.html").exists()
    assert "Model X" in (tmp_path / "threads" / "t1.html").read_text(encoding="utf-8")
