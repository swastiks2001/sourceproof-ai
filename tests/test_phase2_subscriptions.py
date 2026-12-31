"""Phase 2 tests: RFC 8058 headers, revoked anon RPCs, fail-closed Turnstile, honest UI."""

from pathlib import Path

from newsletter.deliver.base import EmailPayload
from newsletter.deliver.smtp_sender import build_mime_message


def test_mime_includes_rfc8058_https_and_mailto_headers() -> None:
    msg = build_mime_message(
        EmailPayload(
            to_email="reader@example.com",
            subject="Daily Brief",
            html_body="<p>Hi</p>",
            text_body="Hi",
            from_email="SourceProof AI <news@example.com>",
            unsubscribe_url="https://proj.supabase.co/functions/v1/one-click-unsubscribe?t=abc",
            unsubscribe_mailto="unsub@example.com",
        )
    )
    header = msg["List-Unsubscribe"]
    assert "<https://proj.supabase.co/functions/v1/one-click-unsubscribe?t=abc>" in header
    assert "<mailto:unsub@example.com?subject=Unsubscribe>" in header
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"


def test_migration_005_revokes_anon_and_uses_scoped_hashed_tokens() -> None:
    sql = Path("src/newsletter/store/migrations/005_scoped_tokens_and_revoke_anon.sql").read_text(encoding="utf-8")
    assert "REVOKE EXECUTE ON FUNCTION public.subscribe(TEXT, TEXT, TEXT[], TEXT[]) FROM anon, PUBLIC" in sql
    assert "REVOKE EXECUTE ON FUNCTION public.subscribe_v2(TEXT, TEXT) FROM anon, PUBLIC" in sql
    assert "REVOKE EXECUTE ON FUNCTION public.request_magic_link(TEXT, TEXT) FROM anon, PUBLIC" in sql
    assert "confirm_token_hash" in sql
    assert "manage_token_hash" in sql
    assert "v_new_pause := v_existing.paused_until" in sql


def test_subscribe_edge_fn_fails_closed_without_turnstile_secret() -> None:
    ts = Path("supabase/functions/subscribe-turnstile/index.ts").read_text(encoding="utf-8")
    assert "TURNSTILE_SECRET_KEY missing" in ts
    assert "status: 503" in ts
    assert "cf-connecting-ip" in ts


def test_site_forms_never_fake_success_when_unconfigured() -> None:
    sub = Path("site/src/pages/subscribe.astro").read_text(encoding="utf-8")
    prefs = Path("site/src/pages/preferences.astro").read_text(encoding="utf-8")
    unsub = Path("site/src/pages/unsubscribe.astro").read_text(encoding="utf-8")
    assert "not configured yet" in sub
    assert "not configured yet" in prefs
    assert "not configured yet" in unsub
    assert "get_preferences_by_token" in prefs
    assert "unsubscribe_v2" in unsub
