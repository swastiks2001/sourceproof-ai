-- Phase 6: Row Level Security (RLS) + SECURITY DEFINER RPCs for public signup/preferences/feedback.
-- `anon` may ONLY execute these RPC functions and can NEVER read tables directly.

ALTER TABLE articles ENABLE ROW LEVEL SECURITY;
ALTER TABLE threads ENABLE ROW LEVEL SECURITY;
ALTER TABLE thread_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE artifacts ENABLE ROW LEVEL SECURITY;
ALTER TABLE claims ENABLE ROW LEVEL SECURITY;
ALTER TABLE signal_scores ENABLE ROW LEVEL SECURITY;
ALTER TABLE promises ENABLE ROW LEVEL SECURITY;
ALTER TABLE hindsight ENABLE ROW LEVEL SECURITY;
ALTER TABLE newsletters ENABLE ROW LEVEL SECURITY;
ALTER TABLE newsletter_items ENABLE ROW LEVEL SECURITY;
ALTER TABLE subscribers ENABLE ROW LEVEL SECURITY;
ALTER TABLE send_log ENABLE ROW LEVEL SECURITY;
ALTER TABLE eval_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE eval_item_scores ENABLE ROW LEVEL SECURITY;
ALTER TABLE source_health ENABLE ROW LEVEL SECURITY;
ALTER TABLE reader_feedback ENABLE ROW LEVEL SECURITY;
ALTER TABLE improvement_proposals ENABLE ROW LEVEL SECURITY;

-- Explicitly revoke direct table access from anon/authenticated
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon;

CREATE OR REPLACE FUNCTION public.subscribe(
    p_email TEXT,
    p_persona TEXT DEFAULT 'engineer',
    p_stack_tags TEXT[] DEFAULT ARRAY[]::TEXT[],
    p_editions TEXT[] DEFAULT ARRAY['daily', 'weekly']::TEXT[]
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
DECLARE
    v_email TEXT := lower(trim(p_email));
    v_token UUID;
BEGIN
    IF v_email !~* '^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$' THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Invalid email address.');
    END IF;
    IF p_persona NOT IN ('engineer', 'researcher', 'product', 'leader', 'student') THEN
        p_persona := 'engineer';
    END IF;

    INSERT INTO subscribers (email, status, persona, stack_tags, editions)
    VALUES (v_email, 'pending', p_persona, COALESCE(p_stack_tags, ARRAY[]::TEXT[]), COALESCE(p_editions, ARRAY['daily', 'weekly']::TEXT[]))
    ON CONFLICT (email) DO UPDATE SET
        persona = EXCLUDED.persona,
        stack_tags = EXCLUDED.stack_tags,
        editions = EXCLUDED.editions,
        status = CASE WHEN subscribers.status = 'active' THEN 'active' ELSE 'pending' END
    RETURNING token INTO v_token;

    RETURN jsonb_build_object('ok', true, 'message', 'Check your inbox to confirm your subscription.');
END;
$$;

CREATE OR REPLACE FUNCTION public.confirm_subscription(p_token UUID)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    UPDATE subscribers
    SET status = 'active', confirmed_at = NOW()
    WHERE token = p_token;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Invalid or expired token.');
    END IF;
    RETURN jsonb_build_object('ok', true, 'message', 'Subscription confirmed.');
END;
$$;

CREATE OR REPLACE FUNCTION public.unsubscribe(p_token UUID)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    UPDATE subscribers
    SET status = 'unsubscribed'
    WHERE token = p_token;

    IF NOT FOUND THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Invalid token.');
    END IF;
    RETURN jsonb_build_object('ok', true, 'message', 'You have been unsubscribed.');
END;
$$;

CREATE OR REPLACE FUNCTION public.update_preferences(
    p_token UUID,
    p_persona TEXT,
    p_stack_tags TEXT[] DEFAULT ARRAY[]::TEXT[],
    p_editions TEXT[] DEFAULT ARRAY['daily', 'weekly']::TEXT[]
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    IF p_persona NOT IN ('engineer', 'researcher', 'product', 'leader', 'student') THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Invalid role persona.');
    END IF;

    UPDATE subscribers
    SET persona = p_persona,
        stack_tags = COALESCE(p_stack_tags, ARRAY[]::TEXT[]),
        editions = COALESCE(p_editions, ARRAY['daily', 'weekly']::TEXT[])
    WHERE token = p_token AND status = 'active';

    IF NOT FOUND THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Active subscriber not found for token.');
    END IF;
    RETURN jsonb_build_object('ok', true, 'message', 'Preferences updated.');
END;
$$;

CREATE OR REPLACE FUNCTION public.record_feedback(
    p_token UUID,
    p_newsletter_id UUID,
    p_article_id UUID,
    p_vote INT,
    p_comment TEXT DEFAULT NULL
)
RETURNS JSONB
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    IF p_vote NOT IN (-1, 1) THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Vote must be -1 or 1.');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM subscribers WHERE token = p_token) THEN
        RETURN jsonb_build_object('ok', false, 'error', 'Invalid subscriber token.');
    END IF;

    INSERT INTO reader_feedback (newsletter_id, article_id, subscriber_token, vote, comment)
    VALUES (p_newsletter_id, p_article_id, p_token, p_vote, left(p_comment, 500))
    ON CONFLICT (newsletter_id, article_id, subscriber_token) DO UPDATE SET
        vote = EXCLUDED.vote,
        comment = EXCLUDED.comment;

    RETURN jsonb_build_object('ok', true, 'message', 'Thanks for the feedback.');
END;
$$;

GRANT EXECUTE ON FUNCTION public.subscribe(TEXT, TEXT, TEXT[], TEXT[]) TO anon;
GRANT EXECUTE ON FUNCTION public.confirm_subscription(UUID) TO anon;
GRANT EXECUTE ON FUNCTION public.unsubscribe(UUID) TO anon;
GRANT EXECUTE ON FUNCTION public.update_preferences(UUID, TEXT, TEXT[], TEXT[]) TO anon;
GRANT EXECUTE ON FUNCTION public.record_feedback(UUID, UUID, UUID, INT, TEXT) TO anon;
