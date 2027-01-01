-- Round 2 Section C: Distinct outlet corroboration per thread via `thread_sources`.

CREATE TABLE IF NOT EXISTS thread_sources (
    thread_id UUID NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
    source_name TEXT NOT NULL,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (thread_id, source_name)
);

-- Backfill distinct sources from existing linked articles.
INSERT INTO thread_sources (thread_id, source_name)
SELECT DISTINCT thread_id, source
FROM articles
WHERE thread_id IS NOT NULL AND source IS NOT NULL AND source <> ''
ON CONFLICT (thread_id, source_name) DO NOTHING;

-- Sync threads.source_count to true distinct outlet count.
UPDATE threads t
SET source_count = COALESCE(sub.cnt, 1)
FROM (
    SELECT thread_id, COUNT(*)::int AS cnt
    FROM thread_sources
    GROUP BY thread_id
) sub
WHERE t.id = sub.thread_id;
