-- Phase 2: Revoke anon execute on subscribe/subscribe_v2/request_magic_link,
-- add separate purpose-scoped hashed tokens (confirm 48h single-use, manage long-lived rotatable),
-- and preserve active pause when saving preferences.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Purpose-scoped hashed token columns (raw tokens exist only in outbound emails).
ALTER TABLE subscribers
    ADD COLUMN IF NOT EXISTS confirm_token_hash TEXT,
    ADD COLUMN IF NOT EXISTS confirm_expires_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS manage_token_hash TEXT,
    ADD COLUMN IF NOT EXISTS manage_rotated_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_subscribers_confirm_token_hash
    ON subscribers (confirm_token_hash) WHERE confirm_token_hash IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_subscribers_manage_token_hash
    ON subscribers (manage_token_hash) WHERE manage_token_hash IS NOT NULL;

-- Backfill manage_token_hash from prior token_hash or legacy token column without exposing plaintext.
UPDATE subscribers
SET manage_token_hash = COALESCE(token_hash, encode(digest(token::text, 'sha256'), 'hex'))
WHERE manage_token_hash IS NULL AND (token_hash IS NOT NULL OR token IS NOT NULL);

-- HARD SECURITY BOUNDARY: anon may NEVER call subscribe, subscribe_v2, or request_magic_link directly.
-- Only the Edge Functions (using service_role after server-side Turnstile verification) may execute them.
REVOKE EXECUTE ON FUNCTION public.subscribe(TEXT, TEXT, TEXT[], TEXT[]) FROM anon, PUBLIC;
REVOKE EXECUTE ON FUNCTION public.subscribe_v2(TEXT, TEXT) FROM anon, PUBLIC;
REVOKE EXECUTE ON FUNCTION public.request_magic_link(TEXT, TEXT) FROM anon, PUBLIC;

GRANT EXECUTE ON FUNCTION public.subscribe_v2(TEXT, TEXT) TO service_role;
GRANT EXECUTE ON FUNCTION public.request_magic_link(TEXT, TEXT) TO service_role;

-- Service-role subscribe RPC: creates pending / resends pending / re-arms unsubscribed,
-- issues a fresh single-use 48h confirm token hash, returns raw token ONLY to the Edge Function to email.
CREATE OR REPLACE FUNCTION public.subscribe_service(
    p_email TEXT,
    p_ip_hash TEXT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_email TEXT := lower(trim(p_email));
    v_raw_confirm TEXT;
    v_confirm_hash TEXT;
    v_manage_hash TEXT;
    v_existing subscribers%ROWTYPE;
    v_should_send BOOLEAN := TRUE;
    v_kind TEXT := 'confirm';
BEGIN
    IF NOT public._check_rate_limit('sub:' || COALESCE(NULLIF(p_ip_hash, ''), 'unknown'), 8, 60) THEN
        RETURN jsonb_build_object('ok', true, 'send_email', false, 'message', 'If that email is valid, check your inbox for a confirmation link.');
    END IF;
    IF NOT public._check_rate_limit('sub-email:' || v_email, 3, 60) THEN
        RETURN jsonb_build_object('ok', true, 'send_email', false, 'message', 'If that email is valid, check your inbox for a confirmation link.');
    END IF;
    IF v_email !~* '^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$' THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Please enter a valid email address.');
    END IF;

    SELECT * INTO v_existing FROM subscribers WHERE email = v_email;
    v_raw_confirm := encode(gen_random_bytes(32), 'hex');
    v_confirm_hash := encode(digest(v_raw_confirm, 'sha256'), 'hex');

    IF NOT FOUND THEN
        v_manage_hash := encode(digest(encode(gen_random_bytes(32), 'hex'), 'sha256'), 'hex');
        INSERT INTO subscribers (
            email, status, persona, editions, frequency, format,
            confirm_token_hash, confirm_expires_at, manage_token_hash
        )
        VALUES (
            v_email, 'pending', 'engineer', ARRAY['daily', 'weekly']::TEXT[], 'daily', 'full',
            v_confirm_hash, NOW() + INTERVAL '48 hours', v_manage_hash
        );
    ELSIF v_existing.status IN ('pending', 'unsubscribed') THEN
        -- Resend confirmation for pending OR re-subscribe flow for unsubscribed users.
        UPDATE subscribers
        SET status = 'pending',
            confirm_token_hash = v_confirm_hash,
            confirm_expires_at = NOW() + INTERVAL '48 hours',
            unsubscribed_at = NULL
        WHERE id = v_existing.id;
    ELSE
        -- Already active: do not leak account existence; optionally suppress duplicate confirm email.
        v_should_send := FALSE;
        v_kind := 'already_active';
    END IF;

    RETURN jsonb_build_object(
        'ok', true,
        'send_email', v_should_send,
        'email_kind', v_kind,
        'confirm_token', CASE WHEN v_should_send THEN v_raw_confirm ELSE NULL END,
        'message', 'If that email is valid, check your inbox for a confirmation link.'
    );
END;
$$;

REVOKE EXECUTE ON FUNCTION public.subscribe_service(TEXT, TEXT) FROM anon, PUBLIC;
GRANT EXECUTE ON FUNCTION public.subscribe_service(TEXT, TEXT) TO service_role;

-- Service-role magic-link generator: rotates manage token and returns raw token ONLY to Edge Function.
CREATE OR REPLACE FUNCTION public.issue_magic_link_service(
    p_email TEXT,
    p_ip_hash TEXT
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_email TEXT := lower(trim(p_email));
    v_raw_manage TEXT;
    v_manage_hash TEXT;
BEGIN
    IF NOT public._check_rate_limit('ml:' || COALESCE(NULLIF(p_ip_hash, ''), 'unknown'), 5, 60) THEN
        RETURN jsonb_build_object('ok', true, 'send_email', false, 'message', 'If that email is subscribed, we sent a fresh link to your inbox.');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM subscribers WHERE email = v_email) THEN
        RETURN jsonb_build_object('ok', true, 'send_email', false, 'message', 'If that email is subscribed, we sent a fresh link to your inbox.');
    END IF;

    v_raw_manage := encode(gen_random_bytes(32), 'hex');
    v_manage_hash := encode(digest(v_raw_manage, 'sha256'), 'hex');
    UPDATE subscribers
    SET manage_token_hash = v_manage_hash,
        manage_rotated_at = NOW()
    WHERE email = v_email;

    RETURN jsonb_build_object(
        'ok', true,
        'send_email', true,
        'manage_token', v_raw_manage,
        'message', 'If that email is subscribed, we sent a fresh link to your inbox.'
    );
END;
$$;

REVOKE EXECUTE ON FUNCTION public.issue_magic_link_service(TEXT, TEXT) FROM anon, PUBLIC;
GRANT EXECUTE ON FUNCTION public.issue_magic_link_service(TEXT, TEXT) TO service_role;

-- Single-use 48h confirmation RPC (safe for anon; consumes confirm token and rotates a manage token).
CREATE OR REPLACE FUNCTION public.confirm_subscription_v2(p_confirm_token TEXT)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_hash TEXT := encode(digest(COALESCE(p_confirm_token, ''), 'sha256'), 'hex');
    v_sub subscribers%ROWTYPE;
    v_raw_manage TEXT;
    v_manage_hash TEXT;
BEGIN
    SELECT * INTO v_sub
    FROM subscribers
    WHERE confirm_token_hash = v_hash
      AND confirm_expires_at IS NOT NULL
      AND confirm_expires_at > NOW()
    LIMIT 1;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('ok', false, 'error', 'This confirmation link is invalid or expired.');
    END IF;

    v_raw_manage := encode(gen_random_bytes(32), 'hex');
    v_manage_hash := encode(digest(v_raw_manage, 'sha256'), 'hex');

    UPDATE subscribers
    SET status = 'active',
        confirmed_at = NOW(),
        confirm_token_hash = NULL,
        confirm_expires_at = NULL,
        manage_token_hash = v_manage_hash,
        manage_rotated_at = NOW(),
        paused_until = NULL,
        unsubscribed_at = NULL
    WHERE id = v_sub.id;

    RETURN jsonb_build_object(
        'ok', true,
        'manage_token', v_raw_manage,
        'message', 'Subscription confirmed.'
    );
END;
$$;

GRANT EXECUTE ON FUNCTION public.confirm_subscription_v2(TEXT) TO anon;

-- Scoped manage-token preferences reader (NO legacy plaintext `token` fallback!).
CREATE OR REPLACE FUNCTION public.get_preferences_by_token(p_token TEXT)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_hash TEXT := encode(digest(COALESCE(p_token, ''), 'sha256'), 'hex');
    v_sub subscribers%ROWTYPE;
    v_masked TEXT;
BEGIN
    SELECT * INTO v_sub FROM subscribers WHERE manage_token_hash = v_hash LIMIT 1;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('ok', false, 'error', 'invalid_token');
    END IF;
    v_masked := left(split_part(v_sub.email::text, '@', 1), 1) || '***@' || split_part(v_sub.email::text, '@', 2);
    RETURN jsonb_build_object(
        'ok', true,
        'masked_email', v_masked,
        'status', v_sub.status,
        'persona', v_sub.persona,
        'stack_tags', v_sub.stack_tags,
        'frequency', v_sub.frequency,
        'format', v_sub.format,
        'paused_until', v_sub.paused_until
    );
END;
$$;

-- Scoped preferences update: preserves active `paused_until` unless p_pause_action explicitly changes it!
-- p_pause_action: 'keep' (default) | 'resume' | '30' | '60' | '90'
CREATE OR REPLACE FUNCTION public.update_preferences_v2(
    p_token TEXT,
    p_persona TEXT,
    p_stack_tags TEXT[] DEFAULT ARRAY[]::TEXT[],
    p_frequency TEXT DEFAULT 'daily',
    p_format TEXT DEFAULT 'full',
    p_pause_days INT DEFAULT NULL,
    p_pause_action TEXT DEFAULT 'keep'
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_hash TEXT := encode(digest(COALESCE(p_token, ''), 'sha256'), 'hex');
    v_existing subscribers%ROWTYPE;
    v_new_pause TIMESTAMPTZ;
BEGIN
    SELECT * INTO v_existing FROM subscribers WHERE manage_token_hash = v_hash LIMIT 1;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('ok', false, 'error', 'invalid_token');
    END IF;
    IF p_persona NOT IN ('engineer', 'researcher', 'product', 'leader', 'student') THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Invalid role lens.');
    END IF;
    IF p_frequency NOT IN ('daily', 'weekly') THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Invalid frequency.');
    END IF;
    IF p_format NOT IN ('full', 'glance') THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Invalid format.');
    END IF;

    IF p_pause_action = 'resume' THEN
        v_new_pause := NULL;
    ELSIF p_pause_days IN (30, 60, 90) THEN
        v_new_pause := NOW() + make_interval(days => p_pause_days);
    ELSE
        -- Preserve existing active pause when saving unrelated preferences!
        v_new_pause := v_existing.paused_until;
    END IF;

    UPDATE subscribers
    SET persona = p_persona,
        stack_tags = COALESCE(p_stack_tags, ARRAY[]::TEXT[]),
        frequency = p_frequency,
        format = p_format,
        paused_until = v_new_pause
    WHERE id = v_existing.id;

    RETURN jsonb_build_object('ok', true, 'paused_until', v_new_pause, 'message', 'Preferences saved.');
END;
$$;

-- Unsubscribe using manage_token_hash ONLY (never legacy plaintext `token`).
CREATE OR REPLACE FUNCTION public.unsubscribe_v2(
    p_token TEXT,
    p_reason TEXT DEFAULT NULL
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_hash TEXT := encode(digest(COALESCE(p_token, ''), 'sha256'), 'hex');
BEGIN
    UPDATE subscribers
    SET status = 'unsubscribed',
        unsubscribed_at = NOW(),
        unsubscribe_reason = COALESCE(left(p_reason, 200), unsubscribe_reason)
    WHERE manage_token_hash = v_hash;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('ok', false, 'error', 'invalid_token');
    END IF;
    RETURN jsonb_build_object('ok', true, 'message', 'You are unsubscribed.');
END;
$$;

-- Resubscribe using manage_token_hash ONLY.
CREATE OR REPLACE FUNCTION public.resubscribe_by_token(p_token TEXT)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_hash TEXT := encode(digest(COALESCE(p_token, ''), 'sha256'), 'hex');
BEGIN
    UPDATE subscribers
    SET status = 'active', paused_until = NULL, unsubscribed_at = NULL
    WHERE manage_token_hash = v_hash;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('ok', false, 'error', 'invalid_token');
    END IF;
    RETURN jsonb_build_object('ok', true, 'message', 'Welcome back — you are resubscribed.');
END;
$$;

-- Revoke legacy plaintext confirm/unsubscribe/preferences RPCs from anon.
REVOKE EXECUTE ON FUNCTION public.confirm_subscription(UUID) FROM anon, PUBLIC;
REVOKE EXECUTE ON FUNCTION public.unsubscribe(UUID) FROM anon, PUBLIC;
REVOKE EXECUTE ON FUNCTION public.update_preferences(UUID, TEXT, TEXT[], TEXT[]) FROM anon, PUBLIC;
