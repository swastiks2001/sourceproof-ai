# SourceProof AI

> **AI news, with receipts** — a 100% free, cloud-hosted AI newsletter powered by Google AI Studio (Gemini free tier), Supabase Postgres + pgvector, GitHub Actions, and GitHub Pages. No paid APIs, no credit card, no laptop cron.

*(Product name, tagline, slug, and Bot User-Agent are 100% configurable via `.env`.)*

---

## Why This Exists (vs. Generic AI Newsletters)

Most AI newsletters summarize headlines with zero verification. **SourceProof AI** competes on **trust and memory**:

1. **Signal Score + Receipts** — deterministic 0–100 score + status label (`Shipped & verifiable` | `Announced, not available` | `Research result` | `Single-source / rumor`) with primary-source links only (papers, repos, model cards, official docs).
2. **Story Threads (RAG memory)** — clusters articles over time (`cosine >= 0.85`, 30-day window); follow-ups ship only when genuinely novel.
3. **Promise Ledger** — extracts forward-looking commitments and reports **Kept** vs. **Overdue** weekly.
4. **Hindsight Score** — re-measures adopted traction 7 and 30 days later (GitHub stars delta, Hugging Face downloads delta, follow-up coverage) and publishes *Loudest vs. actually adopted*.
5. **Role Lenses** — max 5 variants (Engineer, Researcher, Product/Business, Leader, Student), never per-subscriber LLM generation.
6. **Open Scorecard** — every issue publishes its eval metrics, dropped items + reasons, models, and prompt versions.
7. **5-Minute Cap** — hard reading-time budget (~1000 words), *If you read only one thing*, and verified *Try it in 5 minutes* links.

---

## Architecture

### Daily Pipeline + Eval / Auto-Heal

```mermaid
flowchart TD
    A["Ingest (RSS, arXiv, HN, HF, GH)"] --> B["Enrich (Primary Sources & Artifacts)"]
    B --> C["Threads RAG 1 (768d HNSW, >= 0.85)"]
    C --> D["Novelty RAG 2 (vs prior thread_events)"]
    D --> E["Rank -> Signal Score -> Write -> Lenses -> Edit"]
    E --> F{"Gate 1 (Deterministic) + Gate 2 (Judge)"}
    F -- "Fail (iter <= 2)" --> G["Auto-Heal (Revise / Drop & Promote)"]
    G --> F
    F -- "Held" --> H["Hold + GitHub Issue + Owner Alert"]
    F -- "Pass" --> I["Render HTML/Text + Variants + /site + Scorecard"]
    I --> J["SMTP Send (idempotent send_log)"]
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

Code asks `ModelRouter` for a **role**, never a hardcoded model name.

| Role | Provider | Default Model | Thinking | Fallback | Notes |
|---|---|---|---|---|---|
| `ranker` | Google | `gemini-3.5-flash-lite` | Off | `writer` | Batch triage & lenses |
| `extractor` | Google | `gemini-3.5-flash-lite` | Off | `writer` | Claims, novelty, promises |
| `writer` | Google | `gemini-3.8-flash` | Moderate | `ranker` | Blurbs & editor copy |
| `reviser` | Google | `gemini-3.8-flash` | Moderate | `ranker` | Fixes failed items |
| `judge` | Google | `gemini-3.6-flash` | High | `writer` | Distinct model version from writer |
| `judge_2` | Groq | `openai/gpt-oss-120b` | Default | skip | Optional cross-family judge |
| `improver` | Google | `gemini-3.6-flash` | High | `writer` | Weekly 4w analysis |
| `illustrator` | Google | *(disabled)* | — | skip | Off by default |
| Embeddings | Google | `gemini-embedding-001` | — | hash fallback | 768 dims (≤ 2000 HNSW) |

---

## Scoring Formulas (`config/signal.yaml`)

- **Signal Score (0–100):** `primary_source (25) + verifiable_artifact (25) + corroboration (20, capped at 4 distinct outlets) + third_party_benchmark (15) + available_now (15) - hype_penalty (max 15) - rumor_penalty (10)`.
- **Hindsight Score (0–100):** `100 × (0.40 × min(stars_delta/5000, 1) + 0.35 × min(downloads_delta/100000, 1) + 0.25 × min(followup_count/10, 1))`.

---

## Feature Status (Honest Audit)

| Feature | Status | Notes |
|---|---|---|
| Ingestion (RSS, arXiv, HN, HF, GH) + `url_hash` dedup | **Live** | Verified live (82 unique articles saved to Supabase). |
| Primary-source enrichment (`enrich`) | **Live** | GitHub REST + HF Hub APIs + HTTP verification. |
| Daily end-to-end pipeline (`run-daily`) | **Live** | DB → `robots.txt` extract → `task_type` embeddings → pgvector HNSW threads → rank → signal → write → eval/heal → persist → send. |
| MJML "Proof Receipt" email renderer + 5 role lenses | **Live** | Compiled via Node `npx mjml`, `< 90 KB` guard, dark mode + mobile QA'd. |
| Static Astro 5 website (GitHub Pages) | **Live** | Reads real issue JSON from `site/src/content/issues/`; zero fake data. |
| Supabase RLS + hashed confirm/manage tokens | **Live** | Migrations `001`–`005` applied; `anon` revoked from `subscribe*` / `request_magic_link`. |
| Turnstile + transactional confirmation Edge Function | **Partial** | Code complete & fails closed; requires deploying Edge Function + setting `TURNSTILE_SECRET_KEY`, `RESEND_API_KEY`, `PUBLIC_TURNSTILE_SITE_KEY`, `PUBLIC_SUBSCRIBE_FN_URL`. |
| RFC 8058 One-Click Unsubscribe Edge Function | **Partial** | Code complete; requires deploying `one-click-unsubscribe` Edge Function & setting `EDGE_UNSUBSCRIBE_BASE_URL`. |
| Weekly edition (`weekly`) & Self-improvement agent (`improve`) | **Partial** | Real DB queries + PR creator wired; populates once 7d/30d hindsight & eval history accumulate. |
| Optional "Ask the archive" web chat | **Planned** | Template under `supabase/functions/ask-archive/`, feature-flagged OFF. |

---

## CLI Quick Reference

```bash
uv run newsletter models check          # Verify live free-tier model IDs
uv run newsletter init-db               # Apply SQL migrations to Supabase
uv run newsletter ingest --dry-run      # Test all RSS/arXiv/HN/HF/GH sources
uv run newsletter enrich --limit 30     # Discover & verify primary artifacts
uv run newsletter build --dry-run       # Render out/preview.html + preview.txt
uv run newsletter weekly --dry-run      # Render out/weekly-preview.html
uv run newsletter eval calibrate        # Judge agreement vs human_labels.jsonl
uv run newsletter eval demo-heal        # Offline fail -> revise -> pass demo
uv run newsletter eval run              # Offline golden dataset evaluation
uv run newsletter improve --dry-run     # Run weekly self-improvement analyzer
uv run newsletter subscribers list      # Inspect subscribers in Postgres
uv run newsletter promises list         # Inspect Promise Ledger
uv run newsletter ask "your question"   # Cited RAG Q&A over archive
```

---

## Deliverability (Custom Domain: SPF / DKIM / DMARC)

Gmail SMTP works for small personal tests. Before sending to a public list, configure a custom sending domain on **Brevo**, **Resend**, or **Amazon SES** free tiers and publish these DNS records:

- **SPF (TXT `@`):** authorize your provider (e.g. `v=spf1 include:spf.brevo.com ~all` or provider-specified value).
- **DKIM (TXT/CNAME):** add the exact cryptographic key records issued by Brevo / Resend / SES.
- **DMARC (TXT `_dmarc`):** start with `v=DMARC1; p=none; rua=mailto:dmarc@yourdomain.com`, then tighten to `p=quarantine` / `p=reject` after verifying alignment.
- **Bounces & Complaints:** add hard-bounced or complained addresses to the `suppressions` table (`006_suppressions.sql`) — `send_to_subscribers` always skips suppressed emails.

---

## Troubleshooting

- **Supabase IPv6 error on GitHub Actions:** Always use the **Session Pooler** URI (`*.pooler.supabase.com:5432`, username `postgres.<ref>`), never the Direct connection host (`db.<ref>.supabase.co`).
- **`getaddrinfo failed` in `DATABASE_URL`:** URL-encode special characters in your DB password (`@` → `%40`, `#` → `%23`, `/` → `%2F`, `:` → `%3A`).
- **Gmail SMTP auth error:** Enable 2-Step Verification and generate a 16-char **App Password** (spaces removed).
- **Gemini 429s:** `LLMClient` retries with exponential backoff, falls back to the role's fallback, skips optional stages (`illustrator` → `judge_2` → `lens`), and enforces `MAX_LLM_CALLS_PER_RUN=100`.
- **Untrusted judge calibration:** `eval-gate.yml` runs `newsletter eval calibrate` whenever `prompts/` or `config/` changes and flags any judge with `< 80%` within-1 agreement.
