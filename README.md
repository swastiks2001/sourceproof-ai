# SourceProof AI

> **AI news, proven at the source.** — a 100% free, cloud-hosted AI newsletter powered by Google AI Studio (Gemini free tier), Supabase Postgres + pgvector, Cloudflare Turnstile, Resend, GitHub Actions, and GitHub Pages. No paid APIs, no credit card, no laptop cron.

*(Product name, tagline, slug, colors, logo, and Bot User-Agent are configurable via `.env` and `config/brand.yaml`.)*

---

## Why This Exists (vs. Generic AI Newsletters)

Most AI newsletters summarize headlines with zero verification. **SourceProof AI** competes on **trust and memory**:

1. **Signal Score + Receipts** — deterministic 0–100 verifiability score + status label (`Shipped & verifiable` | `Announced, not available` | `Research result` | `Single-source / rumor`) with primary-source links only (papers, repos, model cards, official docs).
2. **Impact Score** — separate 0–100 ranking score (source authority, distinct-outlet corroboration, GitHub star/HF velocity, recency). **Rank by Impact, display Signal.**
3. **Story Threads (RAG memory)** — clusters articles over time (`cosine >= 0.85`, 30-day window) with distinct-outlet corroboration via `thread_sources`; follow-ups ship only when genuinely novel.
4. **Promise Ledger** — extracts forward-looking commitments and reports **Kept** vs. **Overdue** weekly.
5. **Hindsight Score** — re-measures adopted traction 7 and 30 days later (GitHub stars delta, Hugging Face downloads delta, follow-up coverage) and publishes *Loudest vs. actually adopted*.
6. **Role Lenses** — max 5 variants (Engineer, Researcher, Product/Business, Leader, Student), never per-subscriber LLM generation.
7. **Open Scorecard** — every issue publishes its eval metrics, `stories_considered` + per-source counts, dropped items + reasons, models, prompt versions, and a `"suspicious leniency"` flag if every item scores `5.0`.
8. **5-Minute Cap** — featured lead story + max 4 full stories + remaining items as 2-column Quick Hits, *If you read only one thing*, and verified *Try it in 5 minutes* link (featured only).

---

## Architecture

### Daily Pipeline + Eval / Auto-Heal

```mermaid
flowchart TD
    A["Ingest (RSS, arXiv, HN, HF, GH Releases & Star Deltas)"] --> B["Enrich (Primary Sources, Stars, License, Language, Release)"]
    B --> C["Threads RAG 1 (768d HNSW, clustering task_type, >= 0.85)"]
    C --> D["Novelty RAG 2 (vs prior thread_events; >=0.96 skipped)"]
    D --> E["Balanced Pre-filter -> Rank (Impact) -> Signal -> Write (Batch) -> Lenses -> Edit"]
    E --> F{"Gate 1 (Deterministic) + Gate 2 (Judge + Newsworthiness)"}
    F -- "Fail (iter <= 2)" --> G["Auto-Heal (Revise / Drop & Promote from backup_pool)"]
    G --> F
    F -- "Held" --> H["Hold + GitHub Issue + Owner Alert"]
    F -- "Pass" --> I["Render MJML/Text + Variants + Issue JSON + Astro /site"]
    I --> J["SMTP Send (HMAC tokens, suppressions, idempotent send_log)"]
```

### Weekly Intelligence + Self-Improvement Agent

```mermaid
flowchart LR
    A["Hindsight (7d/30d) + Promise Ledger"] --> B["Weekly Edition (weekly.yml)"]
    B --> C["Analyze 4w History (improve.yml)"]
    C --> D["Propose 1 Change (Hard Guardrails)"]
    D --> E["Experiment vs Baseline"]
    E -- "Improves & 0 Faithfulness Drop" --> F["Open PR (never auto-merge to main)"]
```

---

## Model Routing (100% Free Tier — `config/models.yaml`)

Code asks `ModelRouter` for a **role**, never a hardcoded model name. Models are split across 3 verified independent free-tier quota buckets with per-run caps and RPM pacing.

| Role | Provider | Model | Max Calls/Run | Pacing | Fallback | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| `ranker` | Google | `gemini-3.5-flash-lite` | 20 | 0s | `writer` | Batch triage, ranking & lenses (~500 free RPD) |
| `extractor` | Google | `gemini-3.5-flash-lite` | 20 | 0s | `writer` | Batched novelty, claims, promises & signal evidence |
| `writer` | Google | `gemini-3.1-flash-lite` | 8 | 4s | `judge` | Batched news-style blurbs & editor copy |
| `reviser` | Google | `gemini-3.1-flash-lite` | 4 | 4s | `ranker` | Fixes items failing Gate 1 / Gate 2 |
| `judge` | Google | `gemini-2.5-flash` | 4 | 12s | `ranker` | Full Flash tier (stronger than & distinct from `writer`) |
| `judge_2` | Groq | `openai/gpt-oss-120b` | 4 | 2s | skip | Optional cross-family judge (`GROQ_API_KEY`) |
| `improver` | Google | `gemini-2.5-flash` | 2 | 12s | `ranker` | Weekly 4-week history analysis |
| `illustrator` | Google | *(disabled)* | 1 | 0s | skip | Off by default |
| Embeddings | Google | `gemini-embedding-001` | — | — | skip clustering | 768 dims (`<= 2000` HNSW); never stores hash vectors in `threads.centroid` |

---

## Scoring Formulas (`config/signal.yaml`)

- **Signal Score (0–100, verifiability):** `primary_source (25) + verifiable_artifact (25) + corroboration (20, capped at 4 distinct outlets) + third_party_benchmark (15) + available_now (15) - hype_penalty (max 15) - rumor_penalty (10)`.
- **Impact Score (0–100, ranking & momentum):** `source_authority (35) + corroboration (25, distinct outlets) + velocity (25, star delta / HF likes) + recency (15)`.
- **Hindsight Score (0–100):** `100 × (0.40 × min(stars_delta/5000, 1) + 0.35 × min(downloads_delta/100000, 1) + 0.25 × min(followup_count/10, 1))`.

---

## Feature Status (Honest Audit)

| Feature | Status | Notes |
| --- | --- | --- |
| Ingestion (RSS, arXiv, HN, HF, GH Releases & star snapshots) | **Live** | `url_hash` dedup, UTC `published_at` required, per-source lookback limits. |
| Primary-source enrichment (`enrich`) | **Live** | GitHub REST (stars, deltas, license, language, latest release) + HF Hub APIs + HTTP verification. |
| Daily end-to-end pipeline (`run-daily`) | **Live** | Balanced round-robin pre-filter, `repo_model_cap: 2`, `per_category_cap: 3`, split Impact/Signal, batched LLM calls, `robots.txt`, dry-run transaction rollback. |
| Threads & distinct corroboration (`thread_sources`) | **Live** | Migration `009`; `source_count` = distinct outlets only; embedding failure skips clustering cleanly. |
| MJML "Proof Receipt" email renderer + 5 role lenses | **Live** | Node `npx mjml`, `< 90 KB` cap, dark mode + `[data-ogsc]`/`[data-ogsb]`, welcome strip, Quick Hits grid, repo receipt row, web-anchored glance links, zero-LLM `render-issue`. |
| Static Astro 5 website (GitHub Pages) | **Live** | [swastiks2001.github.io/sourceproof-ai](https://swastiks2001.github.io/sourceproof-ai/) — 14+ static pages incl. `/archive/<date>/`, `/feedback/`, `/scorecard/`, matching Proof Receipt components. |
| Stateless HMAC-SHA256 tokens & Supabase RLS | **Live** | Migrations `001`–`009` live; legacy plaintext `token` column dropped; `token_version` rotation; `private_config` locked to `SECURITY DEFINER`. |
| Turnstile signup + Resend confirmation Edge Function | **Live** | `subscribe-turnstile` deployed (fails closed, exact CORS `https://swastiks2001.github.io`); wired into homepage & `/subscribe/`. |
| RFC 8058 One-Click Unsubscribe Edge Function | **Live** | `one-click-unsubscribe` deployed; `/unsubscribe/` also saves optional `p_reason` radio feedback. |
| Real judge calibration (`export-for-labeling` / `import-labels`) | **Partial** | CLI & strict rule live (`>= 40` real items, `within-1 >= 80%`, `kappa >= 0.40`); synthetic sets moved to `tests/fixtures/`. Judge remains **UNTRUSTED** until >= 40 real items are labeled. |
| Weekly edition (`weekly`) & Self-improvement agent (`improve`) | **Partial** | Real DB queries + PR creator wired; populates once 7d/30d hindsight & eval history accumulate. |
| Optional "Ask the archive" web chat | **Planned** | Template under `supabase/functions/ask-archive/`, feature-flagged OFF. |

---

## CLI Quick Reference

```bash
uv run newsletter models check                                 # Verify live free-tier model IDs
uv run newsletter init-db                                      # Apply SQL migrations 001-009 to Supabase
uv run newsletter ingest --dry-run                             # Test all RSS/arXiv/HN/HF/GH sources
uv run newsletter enrich --limit 30                            # Discover & verify primary artifacts + repo metadata
uv run newsletter run-daily --dry-run                          # Run full DB pipeline without writing threads/signals or sending
uv run newsletter render-issue --date 2026-12-31 --persona engineer  # Re-render stored issue JSON (0 LLM calls)
uv run newsletter render-issue --date 2026-12-31 --send-preview      # Send 1 preview email to OWNER_EMAIL only
uv run newsletter weekly --dry-run                             # Render out/weekly-preview.html
uv run newsletter eval export-for-labeling --last 50           # Export real items to CSV for human scoring
uv run newsletter eval import-labels out/labeling.csv          # Import human scores into evals/datasets/human_labels.jsonl
uv run newsletter eval calibrate --live                        # Check >=40 items, within-1 >= 80%, kappa >= 0.40
uv run newsletter eval demo-heal                               # Offline fail -> revise -> pass demo
uv run newsletter eval run                                     # Offline golden dataset evaluation
uv run newsletter improve --dry-run                            # Run weekly self-improvement analyzer
uv run newsletter subscribers list                             # Inspect subscribers in Postgres
uv run newsletter promises list                                # Inspect Promise Ledger
uv run newsletter ask "your question"                          # Cited RAG Q&A over archive
```

---

## Configuration (Secrets & Variables)

### GitHub Actions Secrets
- `GOOGLE_API_KEY`, `DATABASE_URL` (Supabase **Session Pooler** IPv4 URL)
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `FROM_EMAIL`, `OWNER_EMAIL`
- `MANAGE_TOKEN_SECRET` (same 32+ byte secret as Supabase Edge Functions and `private_config`)
- Optional: `GROQ_API_KEY`, `LANGSMITH_API_KEY`

### GitHub Actions Variables (public)
- `PUBLIC_SUPABASE_URL`, `PUBLIC_SUPABASE_ANON_KEY`, `PUBLIC_SUBSCRIBE_FN_URL`, `PUBLIC_TURNSTILE_SITE_KEY`
- `EDGE_UNSUBSCRIBE_BASE_URL`, `UNSUBSCRIBE_MAILTO`

### Supabase Edge Function Secrets
- `MANAGE_TOKEN_SECRET`, `TURNSTILE_SECRET_KEY`, `RESEND_API_KEY`, `FROM_EMAIL`, `SITE_ORIGIN`, `SITE_BASE_URL`

---

## Deliverability (Custom Domain: SPF / DKIM / DMARC)

Gmail SMTP works for small personal tests, and `onboarding@resend.dev` works for owner testing on Resend. Before sending to a public list, verify a custom sending domain on **Brevo**, **Resend**, or **Amazon SES** and publish:

- **SPF (TXT `@`):** authorize your provider (e.g., `v=spf1 include:spf.brevo.com ~all` or provider-specified record).
- **DKIM (TXT/CNAME):** add the exact cryptographic records issued by Brevo / Resend / SES.
- **DMARC (TXT `_dmarc`):** start with `v=DMARC1; p=none; rua=mailto:dmarc@yourdomain.com`, then tighten to `p=quarantine` / `p=reject`.
- **Bounces & Complaints:** add hard-bounced or complained addresses to the `suppressions` table (`006_suppressions.sql`) — `send_to_subscribers` always skips suppressed emails.

---

## Troubleshooting

- **Supabase IPv6 error on GitHub Actions:** Always use the **Session Pooler** URI (`*.pooler.supabase.com:5432`, username `postgres.<ref>`), never Direct (`db.<ref>.supabase.co`).
- **`getaddrinfo failed` in `DATABASE_URL`:** URL-encode special characters in your DB password (`@` → `%40`, `#` → `%23`, `/` → `%2F`, `:` → `%3A`).
- **Gmail SMTP auth error:** Enable 2-Step Verification and generate a 16-char **App Password** (spaces removed).
- **Gemini 429s:** `LLMClient` enforces per-model caps + RPM pacing, retries transient errors, falls back across the 3 independent free-tier buckets, and skips optional stages (`illustrator` → `judge_2` → `lens`).
- **Untrusted judge calibration:** `eval-gate.yml` reports the judge as **UNTRUSTED** until >= 40 real human-labeled items exist in `evals/datasets/human_labels.jsonl` with `within-1 >= 80%` and `Cohen's kappa >= 0.40`.
