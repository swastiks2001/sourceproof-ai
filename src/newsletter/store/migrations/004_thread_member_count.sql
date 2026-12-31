-- Phase 1: Track member_count on threads for exact running-mean centroid updates.
ALTER TABLE threads
    ADD COLUMN IF NOT EXISTS member_count INT NOT NULL DEFAULT 1;
