-- Phase 5: Bounce / complaint suppression list (never email suppressed addresses).
CREATE TABLE IF NOT EXISTS suppressions (
    email CITEXT PRIMARY KEY,
    reason TEXT NOT NULL CHECK (reason IN ('hard_bounce', 'complaint', 'manual')),
    details TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE suppressions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE suppressions FROM anon;
