-- Round 2 Section B: Stateless HMAC-SHA256 manage/unsub/feedback tokens,
-- token_version rotation, signed feedback RPC, and dropping the legacy plaintext `token` column.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1. Add token_version for instant stateless token rotation.
ALTER TABLE subscribers
    ADD COLUMN IF NOT EXISTS token_version INT NOT NULL DEFAULT 1;

-- 2. Private key store (RLS enabled, NO anon/authenticated/public access; read only by SECURITY DEFINER).
-- Set once in Supabase SQL editor:
--   INSERT INTO private_config (key, value) VALUES ('manage_token_secret', '<SAME AS MANAGE_TOKEN_SECRET>')
--   ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = NOW();
CREATE TABLE IF NOT EXISTS private_config (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
ALTER TABLE private_config ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE private_config FROM anon, authenticated, PUBLIC;

-- 2b. Support 1-5 issue ratings keyed by subscriber_id in reader_feedback.
ALTER TABLE reader_feedback
    ADD COLUMN IF NOT EXISTS subscriber_id UUID REFERENCES subscribers(id) ON DELETE SET NULL;
ALTER TABLE reader_feedback DROP CONSTRAINT IF EXISTS reader_feedback_vote_check;
ALTER TABLE reader_feedback
    ADD CONSTRAINT reader_feedback_vote_check CHECK (vote IN (-1, 1, 2, 3, 4, 5));

-- 3. Drop legacy plaintext `token` column (all RPCs now verify HMAC-SHA256 signatures + token_version).
ALTER TABLE subscribers DROP CONSTRAINT IF EXISTS subscribers_token_key;
ALTER TABLE subscribers DROP COLUMN IF EXISTS token;

-- 4. Helper: verify `<subscriber_id>.<purpose>.<token_version>.<hex_hmac_sha256>`.
-- Fails CLOSED if manage_token_secret is not configured.
CREATE OR REPLACE FUNCTION public._verify_signed_token(
    p_token TEXT,
    p_expected_purpose TEXT DEFAULT NULL
)
RETURNS UUID
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_secret TEXT;
    v_parts TEXT[];
    v_sid_text TEXT;
    v_purpose TEXT;
    v_ver_text TEXT;
    v_sig TEXT;
    v_sid UUID;
    v_ver INT;
    v_expected TEXT;
    v_current_ver INT;
BEGIN
    v_secret := NULLIF(current_setting('app.manage_token_secret', true), '');
    IF v_secret IS NULL THEN
        SELECT value INTO v_secret FROM private_config WHERE key = 'manage_token_secret';
    END IF;
    IF v_secret IS NULL OR length(v_secret) < 16 THEN
        RETURN NULL;
    END IF;

    v_parts := string_to_array(trim(COALESCE(p_token, '')), '.');
    IF array_length(v_parts, 1) IS DISTINCT FROM 4 THEN
        RETURN NULL;
    END IF;

    v_sid_text := v_parts[1];
    v_purpose := v_parts[2];
    v_ver_text := v_parts[3];
    v_sig := lower(v_parts[4]);

    IF v_purpose NOT IN ('manage', 'unsub', 'feedback') THEN
        RETURN NULL;
    END IF;
    IF p_expected_purpose IS NOT NULL AND v_purpose <> p_expected_purpose THEN
        RETURN NULL;
    END IF;

    BEGIN
        v_sid := v_sid_text::UUID;
        v_ver := v_ver_text::INT;
    EXCEPTION WHEN OTHERS THEN
        RETURN NULL;
    END;

    v_expected := encode(
        hmac(convert_to(v_sid_text || ':' || v_purpose || ':' || v_ver_text, 'UTF8'), convert_to(v_secret, 'UTF8'), 'sha256'),
        'hex'
    );
    -- Constant-length compare via sha256 digest of both strings to avoid timing leaks on prefix.
    IF encode(digest(v_sig, 'sha256'), 'hex') <> encode(digest(v_expected, 'sha256'), 'hex') THEN
        RETURN NULL;
    END IF;

    SELECT token_version INTO v_current_ver FROM subscribers WHERE id = v_sid;
    IF NOT FOUND OR v_current_ver IS DISTINCT FROM v_ver THEN
        RETURN NULL;
    END IF;

    RETURN v_sid;
END;
$$;

REVOKE EXECUTE ON FUNCTION public._verify_signed_token(TEXT, TEXT) FROM anon, authenticated, PUBLIC;

-- 5. Service-role magic-link RPC returns subscriber_id + token_version so Edge Function signs HMAC token.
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
    v_sub subscribers%ROWTYPE;
BEGIN
    IF NOT public._check_rate_limit('ml:' || COALESCE(NULLIF(p_ip_hash, ''), 'unknown'), 5, 60) THEN
        RETURN jsonb_build_object('ok', true, 'send_email', false, 'message', 'If that email is subscribed, we sent a fresh link to your inbox.');
    END IF;
    SELECT * INTO v_sub FROM subscribers WHERE email = v_email;
    IF NOT FOUND THEN
        RETURN jsonb_build_object('ok', true, 'send_email', false, 'message', 'If that email is subscribed, we sent a fresh link to your inbox.');
    END IF;

    UPDATE subscribers
    SET token_version = token_version + 1,
        manage_rotated_at = NOW()
    WHERE id = v_sub.id
    RETURNING * INTO v_sub;

    RETURN jsonb_build_object(
        'ok', true,
        'send_email', true,
        'subscriber_id', v_sub.id::text,
        'token_version', v_sub.token_version,
        'message', 'If that email is subscribed, we sent a fresh link to your inbox.'
    );
END;
$$;

REVOKE EXECUTE ON FUNCTION public.issue_magic_link_service(TEXT, TEXT) FROM anon, PUBLIC;
GRANT EXECUTE ON FUNCTION public.issue_magic_link_service(TEXT, TEXT) TO service_role;

-- 6. Preferences / Unsubscribe / Resubscribe / Feedback RPCs using signed HMAC verification.
CREATE OR REPLACE FUNCTION public.get_preferences_by_token(p_token TEXT)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_sid UUID := public._verify_signed_token(p_token, 'manage');
    v_sub subscribers%ROWTYPE;
    v_masked TEXT;
BEGIN
    IF v_sid IS NULL THEN
        RETURN jsonb_build_object('ok', false, 'error', 'invalid_token');
    END IF;
    SELECT * INTO v_sub FROM subscribers WHERE id = v_sid;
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
    p_pause_days INT DEFAULT NULL,
    p_pause_action TEXT DEFAULT 'keep'
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_sid UUID := public._verify_signed_token(p_token, 'manage');
    v_existing subscribers%ROWTYPE;
    v_new_pause TIMESTAMPTZ;
BEGIN
    IF v_sid IS NULL THEN
        RETURN jsonb_build_object('ok', false, 'error', 'invalid_token');
    END IF;
    SELECT * INTO v_existing FROM subscribers WHERE id = v_sid;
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
        v_new_pause := v_existing.paused_until;
    END IF;

    UPDATE subscribers
    SET persona = p_persona,
        stack_tags = COALESCE(p_stack_tags, ARRAY[]::TEXT[]),
        frequency = p_frequency,
        format = p_format,
        paused_until = v_new_pause
    WHERE id = v_sid;

    RETURN jsonb_build_object('ok', true, 'paused_until', v_new_pause, 'message', 'Preferences saved.');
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
    v_sid UUID := public._verify_signed_token(p_token, 'unsub');
BEGIN
    IF v_sid IS NULL THEN
        v_sid := public._verify_signed_token(p_token, 'manage');
    END IF;
    IF v_sid IS NULL THEN
        RETURN jsonb_build_object('ok', false, 'error', 'invalid_token');
    END IF;
    UPDATE subscribers
    SET status = 'unsubscribed',
        unsubscribed_at = NOW(),
        unsubscribe_reason = COALESCE(left(p_reason, 200), unsubscribe_reason)
    WHERE id = v_sid;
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
    v_sid UUID := public._verify_signed_token(p_token, 'unsub');
BEGIN
    IF v_sid IS NULL THEN
        v_sid := public._verify_signed_token(p_token, 'manage');
    END IF;
    IF v_sid IS NULL THEN
        RETURN jsonb_build_object('ok', false, 'error', 'invalid_token');
    END IF;
    UPDATE subscribers
    SET status = 'active', paused_until = NULL, unsubscribed_at = NULL
    WHERE id = v_sid;
    RETURN jsonb_build_object('ok', true, 'message', 'Welcome back — you are resubscribed.');
END;
$$;

CREATE OR REPLACE FUNCTION public.submit_feedback_by_token(
    p_token TEXT,
    p_issue_date TEXT,
    p_vote INT,
    p_comment TEXT DEFAULT NULL
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_sid UUID := public._verify_signed_token(p_token, 'feedback');
    v_nid UUID;
BEGIN
    IF v_sid IS NULL THEN
        RETURN jsonb_build_object('ok', false, 'error', 'invalid_token');
    END IF;
    IF p_vote < 1 OR p_vote > 5 THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Rating must be between 1 and 5.');
    END IF;
    SELECT id INTO v_nid FROM newsletters WHERE issue_date::text = p_issue_date LIMIT 1;
    INSERT INTO reader_feedback (subscriber_id, newsletter_id, vote, comment)
    VALUES (v_sid, v_nid, p_vote, left(NULLIF(trim(COALESCE(p_comment, '')), ''), 500));
    RETURN jsonb_build_object('ok', true, 'message', 'Thanks for the rating.');
END;
$$;

GRANT EXECUTE ON FUNCTION public.get_preferences_by_token(TEXT) TO anon;
GRANT EXECUTE ON FUNCTION public.update_preferences_v2(TEXT, TEXT, TEXT[], TEXT, TEXT, INT, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION public.unsubscribe_v2(TEXT, TEXT) TO anon;
GRANT EXECUTE ON FUNCTION public.resubscribe_by_token(TEXT) TO anon;
GRANT EXECUTE ON FUNCTION public.submit_feedback_by_token(TEXT, TEXT, INT, TEXT) TO anon;
