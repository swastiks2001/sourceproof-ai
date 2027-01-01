-- Round 2 Section A: GitHub star snapshots for momentum deltas + impact_score columns.

CREATE TABLE IF NOT EXISTS github_star_snapshots (
    id BIGSERIAL PRIMARY KEY,
    repo_full_name TEXT NOT NULL,
    stars INT NOT NULL,
    forks INT NOT NULL DEFAULT 0,
    measured_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_gh_star_snapshots_repo_time
    ON github_star_snapshots (repo_full_name, measured_at DESC);

ALTER TABLE articles
    ADD COLUMN IF NOT EXISTS impact_score INT NOT NULL DEFAULT 0;

ALTER TABLE threads
    ADD COLUMN IF NOT EXISTS impact_score INT NOT NULL DEFAULT 0;

ALTER TABLE artifacts
    ADD COLUMN IF NOT EXISTS license TEXT,
    ADD COLUMN IF NOT EXISTS language TEXT,
    ADD COLUMN IF NOT EXISTS latest_release_tag TEXT,
    ADD COLUMN IF NOT EXISTS latest_release_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS stars_delta_24h INT,
    ADD COLUMN IF NOT EXISTS stars_delta_7d INT;
