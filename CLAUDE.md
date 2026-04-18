# CLAUDE.md — Social Media Automation Template

## What This Is

A per-customer, template-based system that generates and publishes social media content using AI. Each customer gets their own fork of this repo with their own `config/config.yaml`. No shared infrastructure. No multi-tenant complexity.

## Feedback to claude from earlier tasks:
- none yet

## Stack

- **Runner:** GitHub Actions (free, no server)
- **Content generation:** Claude API (`claude-sonnet-4-20250514`)
- **Approval queue:** Google Sheets API
- **Publishing:** Meta Graph API (Facebook + Instagram only)
- **Image generation:** fal.ai
- **LinkedIn:** Generate only — monthly email digest, never auto-post
- **Email:** Python smtplib (no third-party service)

## Critical Constraints

1. **LinkedIn is NEVER auto-posted via API.** LinkedIn's algorithm suppresses API-posted content. Generate copy and store in Sheets → send monthly email batch to customer for native scheduling.
2. **Instagram requires a hosted image URL** — not raw bytes. Use GitHub Release assets for hosting generated images. `GITHUB_TOKEN` is auto-provided in Actions.
3. **All customer parameters live in `config/config.yaml`** — nothing is hardcoded in `src/`.
4. **`approval.required: true` by default** — pipeline writes `status: draft`, human sets `status: approved`, then publish pipeline picks it up.

## Three Input Modes

| Mode | How it works |
|---|---|
| `manual` | Customer adds row to Sheet with `status: pending_generation`. Pipeline generates copy. |
| `scheduled` | Pipeline reads `content_plan/schedule.csv` for current week number → uses theme as brief. |
| `automated` | `news_fetch.py` pulls RSS feeds → summarizes via Claude → uses as brief. |

## Key Files

| File | Purpose |
|---|---|
| `config/config.yaml` | All customer params — platforms, frequency, industry, language, API IDs |
| `prompts/system-prompt.txt` | Brand voice + industry context for this customer |
| `prompts/{platform}.txt` | Platform-specific generation instructions (facebook / instagram / linkedin) |
| `content_plan/schedule.csv` | Weekly content calendar (Mode B) |
| `src/generate.py` | Reads briefs → calls Claude API → writes drafts to Sheet |
| `src/publish.py` | Reads approved Sheet rows → posts to Facebook + Instagram |
| `src/linkedin_batch.py` | Compiles monthly LinkedIn drafts → sends email digest |
| `src/sheets.py` | Google Sheets read/write helpers — used by all other src files |
| `src/image_gen.py` | Calls fal.ai if `images.generate_if_missing: true` and no image provided |
| `src/news_fetch.py` | RSS fetch + Claude summarization for Mode C |

## GitHub Actions Workflows

| Workflow | Schedule | What it does |
|---|---|---|
| `generate-drafts.yml` | Mon/Wed/Fri 06:00 Oslo | Runs generate.py |
| `publish-posts.yml` | Daily at 09:00, 12:00, 16:00 Oslo | Runs publish.py |
| `monthly-linkedin.yml` | 1st of month 09:00 Oslo | Runs linkedin_batch.py |

All workflows also support `workflow_dispatch` for manual triggering.

## GitHub Secrets Required

`ANTHROPIC_API_KEY` · `META_ACCESS_TOKEN` · `GOOGLE_SERVICE_ACCOUNT_JSON` · `FAL_API_KEY` · `SMTP_PASSWORD` · `GITHUB_TOKEN` (auto-provided)

## Google Sheet Structure

Two tabs: **Content Queue** and **Config Log**.

Content Queue columns: `id, created_at, source_mode, week_theme, brief, platform, generated_copy, image_url, generated_image_url, scheduled_time, status, posted_at, post_id, notes`

Status flow: `pending_generation → draft → approved → posted` (or `failed`)

## Cost Per Customer

~$0.70–1.20/month in API costs at 36 posts/month across 3 platforms.

---

*See `SPEC.md` for full schema, annotated config, workflow YAML, onboarding checklist, and upgrade path. only if needed*
