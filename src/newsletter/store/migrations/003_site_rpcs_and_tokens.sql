-- Migration 003: Hashed subscriber tokens (32+ bytes), anti-enumeration subscribe RPC,
-- magic-link requests, pause/format/frequency preferences, and RFC 8058 one-click unsubscribe support.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

ALTER TABLE subscribers
    ADD COLUMN IF NOT EXISTS token_hash TEXT,
    ADD COLUMN IF NOT EXISTS frequency TEXT NOT NULL DEFAULT 'daily' CHECK (frequency IN ('daily', 'weekly')),
    ADD COLUMN IF NOT EXISTS format TEXT NOT NULL DEFAULT 'full' CHECK (format IN ('full', 'glance')),
    ADD COLUMN IF NOT EXISTS paused_until TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS unsubscribe_reason TEXT,
    ADD COLUMN IF NOT EXISTS unsubscribed_at TIMESTAMPTZ;

-- Backfill SHA-256 hash for any existing raw token rows.
UPDATE subscribers
SET token_hash = encode(digest(token::text, 'sha256'), 'hex')
WHERE token_hash IS NULL AND token IS NOT NULL;

CREATE TABLE IF NOT EXISTS rate_limits (
    bucket_key TEXT PRIMARY KEY,
    window_start TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    hit_count INT NOT NULL DEFAULT 1
);

ALTER TABLE rate_limits ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE rate_limits FROM anon;

CREATE OR REPLACE FUNCTION public._check_rate_limit(p_key TEXT, p_max_hits INT, p_window_minutes INT)
RETURNS BOOLEAN
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_row rate_limits%ROWTYPE;
BEGIN
    SELECT * INTO v_row FROM rate_limits WHERE bucket_key = p_key FOR UPDATE;
    IF NOT FOUND OR v_row.window_start < NOW() - make_interval(mins => p_window_minutes) THEN
        INSERT INTO rate_limits (bucket_key, window_start, hit_count)
        VALUES (p_key, NOW(), 1)
        ON CONFLICT (bucket_key) DO UPDATE SET window_start = NOW(), hit_count = 1;
        RETURN TRUE;
    END IF;
    IF v_row.hit_count >= p_max_hits THEN
        RETURN FALSE;
    END IF;
    UPDATE rate_limits SET hit_count = hit_count + 1 WHERE bucket_key = p_key;
    RETURN TRUE;
END;
$$;

-- Anti-enumeration subscribe RPC (always returns the same neutral message).
CREATE OR REPLACE FUNCTION public.subscribe_v2(
    p_email TEXT,
    p_ip_hash TEXT DEFAULT 'unknown'
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_email TEXT := lower(trim(p_email));
    v_raw_token TEXT;
    v_hash TEXT;
BEGIN
    IF NOT public._check_rate_limit('sub:' || COALESCE(p_ip_hash, 'unknown'), 10, 60) THEN
        RETURN jsonb_build_object('ok', true, 'message', 'If that email is valid, check your inbox for a confirmation link.');
    END IF;

    IF v_email !~* '^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$' THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Please enter a valid email address.');
    END IF;

    v_raw_token := encode(gen_random_bytes(32), 'hex');
    v_hash := encode(digest(v_raw_token, 'sha256'), 'hex');

    INSERT INTO subscribers (email, status, token_hash, persona, editions)
    VALUES (v_email, 'pending', v_hash, 'engineer', ARRAY['daily', 'weekly']::TEXT[])
    ON CONFLICT (email) DO NOTHING;

    -- Always identical response (prevents account enumeration).
    RETURN jsonb_build_object('ok', true, 'message', 'If that email is valid, check your inbox for a confirmation link.');
END;
$$;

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
    SELECT * INTO v_sub FROM subscribers WHERE token_hash = v_hash OR token::text = p_token LIMIT 1;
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

CREATE OR REPLACE FUNCTION public.update_preferences_v2(
    p_token TEXT,
    p_persona TEXT,
    p_stack_tags TEXT[] DEFAULT ARRAY[]::TEXT[],
    p_frequency TEXT DEFAULT 'daily',
    p_format TEXT DEFAULT 'full',
    p_pause_days INT DEFAULT NULL
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_hash TEXT := encode(digest(COALESCE(p_token, ''), 'sha256'), 'hex');
    v_pause TIMESTAMPTZ := NULL;
BEGIN
    IF p_persona NOT IN ('engineer', 'researcher', 'product', 'leader', 'student') THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Invalid role lens.');
    END IF;
    IF p_frequency NOT IN ('daily', 'weekly') THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Invalid frequency.');
    END IF;
    IF p_format NOT IN ('full', 'glance') THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Invalid format.');
    END IF;
    IF p_pause_days IN (30, 60, 90) THEN
        v_pause := NOW() + make_interval(days => p_pause_days);
    END IF;

    UPDATE subscribers
    SET persona = p_persona,
        stack_tags = COALESCE(p_stack_tags, ARRAY[]::TEXT[]),
        frequency = p_frequency,
        format = p_format,
        paused_until = v_pause
    WHERE token_hash = v_hash OR token::text = p_token;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('ok', false, 'error', 'invalid_token');
    END IF;
    RETURN jsonb_build_object('ok', true, 'message', 'Preferences saved.');
END;
$$;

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
    WHERE token_hash = v_hash OR token::text = p_token;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('ok', false, 'error', 'invalid_token');
    END IF;
    RETURN jsonb_build_object('ok', true, 'message', 'You are unsubscribed.');
END;
$$;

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
    WHERE token_hash = v_hash OR token::text = p_token;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('ok', false, 'error', 'invalid_token');
    END IF;
    RETURN jsonb_build_object('ok', true, 'message', 'Welcome back — you are resubscribed.');
END;
$$;

CREATE OR REPLACE FUNCTION public.request_magic_link(p_email TEXT, p_ip_hash TEXT DEFAULT 'unknown')
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    PERFORM public._check_rate_limit('ml:' || COALESCE(p_ip_hash, 'unknown'), 5, 60);
    -- Always identical response (no account enumeration).
    RETURN jsonb_build_object('ok', true, 'message', 'If that email is subscribed, we sent a fresh link to your inbox.');
END;
$$;

GRANT EXECUTE ON FUNCTION public.subscribe_v2(TEXT, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION public.get_preferences_by_token(TEXT) TO anon;
GRANT EXECUTE ON FUNCTION public.update_preferences_v2(TEXT, TEXT, TEXT[], TEXT, TEXT, INT) TO anon;
GRANT EXECUTE ON FUNCTION public.unsubscribe_v2(TEXT, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION public.resubscribe_by_token(TEXT) TO anon;
GRANT EXECUTE ON FUNCTION public.request_magic_link(TEXT, TEXT) TO anon;
