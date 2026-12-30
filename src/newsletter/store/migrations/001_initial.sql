-- SourceProof AI initial schema for Supabase Postgres + pgvector.
-- Use the Supabase SESSION POOLER connection string from GitHub Actions (IPv4-only).

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS citext;

CREATE TABLE IF NOT EXISTS threads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_update_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'dormant')),
    centroid vector(768),
    source_count INT NOT NULL DEFAULT 1,
    signal_score INT NOT NULL DEFAULT 0,
    signal_label TEXT NOT NULL DEFAULT 'Single-source / rumor'
);

CREATE INDEX IF NOT EXISTS idx_threads_centroid_hnsw
    ON threads USING hnsw (centroid vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_threads_last_update
    ON threads (last_update_at DESC);

CREATE TABLE IF NOT EXISTS articles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    url TEXT UNIQUE NOT NULL,
    url_hash TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    author TEXT,
    published_at TIMESTAMPTZ,
    summary_raw TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    category TEXT,
    relevance_score INT,
    thread_id UUID REFERENCES threads(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_articles_published_at ON articles (published_at DESC);
CREATE INDEX IF NOT EXISTS idx_articles_thread_id ON articles (thread_id);

CREATE TABLE IF NOT EXISTS thread_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id UUID NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    article_id UUID NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    event_date TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    what_changed TEXT NOT NULL DEFAULT '',
    is_novel BOOLEAN NOT NULL DEFAULT TRUE,
    UNIQUE (thread_id, article_id)
);

CREATE TABLE IF NOT EXISTS artifacts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id UUID REFERENCES threads(id) ON DELETE CASCADE,
    article_id UUID REFERENCES articles(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('paper', 'repo', 'model', 'dataset', 'docs', 'demo', 'pricing')),
    url TEXT NOT NULL,
    verified BOOLEAN NOT NULL DEFAULT FALSE,
    github_stars INT,
    hf_downloads INT,
    hf_likes INT,
    measured_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (article_id, url)
);

CREATE TABLE IF NOT EXISTS claims (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id UUID REFERENCES threads(id) ON DELETE CASCADE,
    article_id UUID NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    claim TEXT NOT NULL,
    claim_type TEXT NOT NULL CHECK (claim_type IN ('benchmark', 'capability', 'availability', 'pricing', 'other')),
    self_reported BOOLEAN NOT NULL DEFAULT TRUE,
    supported_by_primary BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS signal_scores (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id UUID NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    run_date DATE NOT NULL,
    score INT NOT NULL CHECK (score >= 0 AND score <= 100),
    label TEXT NOT NULL,
    components JSONB NOT NULL DEFAULT '{}'::jsonb,
    rationale TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (thread_id, run_date)
);

CREATE TABLE IF NOT EXISTS promises (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    entity TEXT NOT NULL,
    promise TEXT NOT NULL,
    source_article_id UUID REFERENCES articles(id) ON DELETE SET NULL,
    made_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    due_estimate DATE,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'kept', 'overdue', 'broken', 'unclear')),
    evidence_article_id UUID REFERENCES articles(id) ON DELETE SET NULL,
    resolved_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS hindsight (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    thread_id UUID NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    horizon_days INT NOT NULL CHECK (horizon_days IN (7, 30)),
    stars_delta INT NOT NULL DEFAULT 0,
    downloads_delta INT NOT NULL DEFAULT 0,
    followup_count INT NOT NULL DEFAULT 0,
    hindsight_score INT NOT NULL CHECK (hindsight_score >= 0 AND hindsight_score <= 100),
    measured_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (thread_id, horizon_days)
);

CREATE TABLE IF NOT EXISTS newsletters (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    issue_date DATE NOT NULL,
    edition TEXT NOT NULL CHECK (edition IN ('daily', 'weekly')),
    persona TEXT NOT NULL DEFAULT 'default',
    subject TEXT NOT NULL,
    intro TEXT NOT NULL DEFAULT '',
    html TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'held', 'sent', 'failed')),
    prompt_versions JSONB NOT NULL DEFAULT '{}'::jsonb,
    models JSONB NOT NULL DEFAULT '{}'::jsonb,
    overall_score NUMERIC(4, 2),
    heal_iterations INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    sent_at TIMESTAMPTZ,
    UNIQUE (issue_date, edition, persona)
);

CREATE TABLE IF NOT EXISTS newsletter_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    newsletter_id UUID NOT NULL REFERENCES newsletters(id) ON DELETE CASCADE,
    thread_id UUID REFERENCES threads(id) ON DELETE SET NULL,
    article_id UUID REFERENCES articles(id) ON DELETE SET NULL,
    section TEXT NOT NULL DEFAULT 'Top Stories',
    position INT NOT NULL,
    blurb TEXT NOT NULL,
    lens_line TEXT NOT NULL DEFAULT '',
    try_it TEXT,
    status TEXT NOT NULL DEFAULT 'kept' CHECK (status IN ('kept', 'revised', 'dropped'))
);

CREATE TABLE IF NOT EXISTS subscribers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email CITEXT UNIQUE NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'active', 'unsubscribed')),
    token UUID UNIQUE NOT NULL DEFAULT gen_random_uuid(),
    persona TEXT NOT NULL DEFAULT 'engineer',
    stack_tags TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    editions TEXT[] NOT NULL DEFAULT ARRAY['daily', 'weekly']::TEXT[],
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    confirmed_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS send_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    newsletter_id UUID NOT NULL REFERENCES newsletters(id) ON DELETE CASCADE,
    subscriber_id UUID NOT NULL REFERENCES subscribers(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN ('sent', 'failed', 'skipped')),
    error TEXT,
    sent_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (newsletter_id, subscriber_id)
);

CREATE TABLE IF NOT EXISTS eval_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    newsletter_id UUID REFERENCES newsletters(id) ON DELETE SET NULL,
    run_kind TEXT NOT NULL DEFAULT 'pipeline' CHECK (run_kind IN ('pipeline', 'golden', 'calibration')),
    dataset TEXT,
    overall_score NUMERIC(4, 2),
    passed BOOLEAN NOT NULL DEFAULT FALSE,
    prompt_versions JSONB NOT NULL DEFAULT '{}'::jsonb,
    models JSONB NOT NULL DEFAULT '{}'::jsonb,
    metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
    llm_calls INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS eval_item_scores (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    eval_run_id UUID NOT NULL REFERENCES eval_runs(id) ON DELETE CASCADE,
    article_id UUID REFERENCES articles(id) ON DELETE SET NULL,
    check_name TEXT NOT NULL,
    score NUMERIC(4, 2),
    passed BOOLEAN NOT NULL,
    judge_reasoning TEXT NOT NULL DEFAULT '',
    failure_tags TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    iteration INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS source_health (
    source_name TEXT PRIMARY KEY,
    url TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'healthy' CHECK (status IN ('healthy', 'degraded', 'disabled')),
    consecutive_failures INT NOT NULL DEFAULT 0,
    last_error TEXT,
    last_ok_at TIMESTAMPTZ,
    last_run_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS reader_feedback (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    newsletter_id UUID REFERENCES newsletters(id) ON DELETE SET NULL,
    article_id UUID REFERENCES articles(id) ON DELETE SET NULL,
    subscriber_token UUID,
    vote INT NOT NULL CHECK (vote IN (-1, 1)),
    comment TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (newsletter_id, article_id, subscriber_token)
);

CREATE TABLE IF NOT EXISTS improvement_proposals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_date DATE NOT NULL,
    title TEXT NOT NULL,
    diagnosis TEXT NOT NULL,
    change_kind TEXT NOT NULL CHECK (change_kind IN ('prompt', 'threshold', 'signal_weight', 'source')),
    target_metric TEXT NOT NULL,
    baseline_score NUMERIC(6, 4),
    candidate_score NUMERIC(6, 4),
    status TEXT NOT NULL CHECK (status IN ('accepted', 'rejected', 'pr_opened', 'merged')),
    pr_url TEXT,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
