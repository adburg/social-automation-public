# Social Media Automation: System Design Specification

---

## Product Summary

| | |
|---|---|
| **Purpose** | Reusable per-customer template for AI-powered social media automation. Sold as a managed service to SMB clients. |
| **Stack** | GitHub Actions · Claude API · Google Sheets API · Meta Graph API · fal.ai · SMTP |
| **Cost model** | Zero recurring platform fees. API usage only (~NOK 10–15/month per customer). |

---

## 1. Product Overview

This document is the complete system design specification for the social media automation template. It is intended to be fed directly to Claude Code as an implementation brief.

The product is a **per-customer, template-based** automation system. Each customer gets their own isolated deployment (GitHub repo fork + config file). There is no shared infrastructure, no multi-tenant complexity, and no recurring platform fees.

### 1.1 What the System Does

- Generates platform-specific social media content using the Claude API, based on a customer config and content brief
- Supports three input modes: manual brief, scheduled content plan, and automated news-based generation
- Stores drafts in Google Sheets for human review and approval
- Auto-publishes approved posts to **Facebook** and **Instagram** via Meta Graph API on a schedule
- Generates LinkedIn posts but does **NOT** auto-publish — stores them in Sheets and emails a monthly batch to the customer for native scheduling
- Optionally generates images for posts using fal.ai when no image is provided

### 1.2 Why This Architecture

| Decision | Rationale |
|---|---|
| Per-customer repo fork (not multi-tenant) | Avoids auth/isolation complexity at small scale. Each customer is fully isolated. Onboarding = fork + fill config. |
| GitHub Actions as runner | Free tier (2,000 min/month), no server, cron scheduling built-in. |
| Google Sheets as approval layer | Zero cost, customers already use it, intuitive status column workflow. |
| LinkedIn not auto-published | LinkedIn's algorithm deprioritizes API-posted content. Native scheduling gets full algorithmic reach. Monthly email batch is better UX. |
| Meta Graph API for FB + IG | Free, stable, well-documented. Customer already has a Meta Business app from their ads setup. |
| fal.ai for image generation | Significantly cheaper than OpenAI image API (~$0.003–0.01/image vs $0.04+). |

---

## 2. Repository Structure

```
social-media-automation-template/
├── .github/
│   └── workflows/
│       ├── generate-drafts.yml       # Runs Mon/Wed/Fri — reads briefs, generates content
│       ├── publish-posts.yml         # Runs daily — publishes approved posts
│       └── monthly-linkedin.yml      # Runs 1st of month — emails LinkedIn batch
├── config/
│   └── config.yaml                   # ALL customer-specific parameters live here
├── prompts/
│   ├── system-prompt.txt             # Brand voice, industry context, tone guidelines
│   ├── facebook.txt                  # Platform-specific generation instructions
│   ├── instagram.txt
│   └── linkedin.txt
├── content_plan/
│   └── schedule.csv                  # Week number → theme → niche (Mode B)
├── src/
│   ├── generate.py                   # Content generation pipeline
│   ├── publish.py                    # Facebook + Instagram posting
│   ├── linkedin_batch.py             # Monthly LinkedIn email compilation
│   ├── sheets.py                     # Google Sheets read/write helpers
│   ├── image_gen.py                  # fal.ai image generation
│   └── news_fetch.py                 # News API fetch for Mode C
├── scripts/
│   └── setup.py                      # Interactive onboarding script
└── README.md                         # Setup guide for new deployments
```

---

## 3. config.yaml — Full Schema

Every customer-specific parameter is defined here. Nothing is hardcoded in `src/`. The config is loaded at runtime by all pipeline scripts.

```yaml
# config/config.yaml

customer:
  name: "Eksempelbedrift AS"
  industry: "marketing"          # accounting | real_estate | retail | construction | marketing | other
  language: "no"                  # no | en
  timezone: "Europe/Oslo"
  notification_email: "post@eksempel.no"

platforms:
  facebook:
    enabled: true
    page_id: ""                   # Meta Page ID — from Business Manager
  instagram:
    enabled: true
    account_id: ""                # Instagram Business Account ID
  linkedin:
    enabled: true                 # true = generate only, never auto-post

posting:
  facebook_per_week: 3
  instagram_per_week: 2           # Instagram always requires image
  linkedin_per_week: 3
  preferred_post_times:           # 24h format, Oslo time
    - "08:00"
    - "12:00"
    - "17:00"

content:
  input_mode: "scheduled"         # manual | scheduled | automated
  brand_voice: "professional but approachable, no jargon"
  primary_topics:
    - "AI automation"
    - "accounting efficiency"
    - "time savings for Norwegian SMBs"
  call_to_action: "Ta kontakt med oss på eksempel.no"

images:
  enabled: true
  generate_if_missing: true       # If no image in brief, generate one via fal.ai
  style_prompt: "clean, professional, blue tones, no text overlay, business context"
  aspect_ratio: "1:1"

approval:
  required: true                  # false = auto-publish without human review
  google_sheet_id: ""             # Google Sheet ID for the content queue

linkedin_digest:
  day_of_month: 1                 # Send on 1st of each month
  subject: "Dine LinkedIn-innlegg for denne måneden er klare"

news_fetch:                       # Only used when input_mode: automated
  enabled: false
  sources:
    - "https://e24.no/rss"
    - "https://www.dn.no/rss"
  relevance_keywords:
    - "AI"
    - "automatisering"
    - "SMB"
```

### 3.1 GitHub Secrets Required

Set in repo Settings → Secrets → Actions. Never stored in config.yaml.

| Secret Name | Description | Where to Get It |
|---|---|---|
| `ANTHROPIC_API_KEY` | Claude API key for content generation | console.anthropic.com |
| `META_ACCESS_TOKEN` | Long-lived Meta Page access token | Meta Business Manager → System Users |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Full JSON of GCP service account | Google Cloud Console → IAM → Service Accounts |
| `FAL_API_KEY` | fal.ai key for image generation | fal.ai dashboard |
| `SMTP_PASSWORD` | Email password for LinkedIn digest | Your email provider |
| `GITHUB_TOKEN` | For image hosting via Release assets | Auto-provided by GitHub Actions |

---

## 4. Google Sheet — Data Model

The Google Sheet is the content queue, approval interface, and audit log. It has two tabs.

### 4.1 Tab 1: Content Queue

Each row is one post for one platform.

| Column | Type | Values / Notes |
|---|---|---|
| `id` | String | Auto-generated UUID. e.g. `post_20260310_001` |
| `created_at` | Datetime | ISO 8601. Set by generate.py |
| `source_mode` | String | `manual` \| `scheduled` \| `automated` |
| `week_theme` | String | From schedule.csv (Mode B) or blank |
| `brief` | String | The input brief — topic, angle, key message |
| `platform` | String | `facebook` \| `instagram` \| `linkedin` |
| `generated_copy` | String | AI-generated post text. Editable by customer. |
| `image_url` | String | URL of image to use. Blank = generate if enabled. |
| `generated_image_url` | String | URL of fal.ai generated image if used. |
| `scheduled_time` | Datetime | When to publish. Set by pipeline or manually. |
| `status` | String | `draft` \| `approved` \| `scheduled` \| `posted` \| `failed` \| `pending_generation` |
| `posted_at` | Datetime | Filled by publish.py on success. |
| `post_id` | String | Platform post ID returned by API. |
| `notes` | String | Customer notes. Not used by pipeline. |

### 4.2 Tab 2: Config Log

Read-only audit log. Each row records a pipeline run: timestamp, mode, posts generated, posts published, errors.

---

## 5. Input Modes

All three modes produce identical output: a row in the Content Queue sheet with `status: draft`. The downstream approval and publish pipeline is mode-agnostic.

### Mode A — Manual Brief

The customer (or operator) adds a row to the Content Queue sheet with `status: pending_generation` and fills in the `brief` column. `generate.py` picks up these rows on its next scheduled run.

**Flow:** Customer adds row → `generate.py` detects `pending_generation` → generates copy → sets `status: draft`

### Mode B — Scheduled Content Plan

A content calendar (`schedule.csv`) is pre-loaded at the start of the year or quarter. Each row maps a week number to a theme and niche focus.

```csv
# content_plan/schedule.csv
week,theme,niche_focus,post_angle
10,AI adoption trends in Norway,accounting,educational
11,Time savings case study,real_estate,social_proof
12,Free walkthrough offer,all,cta
13,AI myth busting,retail,pain_point
```

On each scheduled generation run, `generate.py` reads the current week number, finds the matching row, and uses the theme + angle as the brief for all configured platforms.

### Mode C — Automated (News-Based)

`news_fetch.py` pulls recent articles from configured RSS feeds. It summarizes 3–5 relevant items using the Claude API, then passes the summary as context to the content generation step. Produces posts grounded in current Norwegian business news relevant to the customer's industry.

> **Note:** Adds ~$0.01–0.03 per run in additional API cost. Recommended only after Mode A/B are validated for a customer.

---

## 6. Pipeline: Generate Drafts

**File:** `.github/workflows/generate-drafts.yml`
**Schedule:** Mon/Wed/Fri at 06:00 Oslo time (cron: `0 5 * * 1,3,5`)
**Trigger:** Also supports `workflow_dispatch` for manual runs.

```yaml
name: Generate Drafts

on:
  schedule:
    - cron: "0 5 * * 1,3,5"
  workflow_dispatch:

jobs:
  generate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -r requirements.txt
      - run: python src/generate.py
        env:
          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
          GOOGLE_SERVICE_ACCOUNT_JSON: ${{ secrets.GOOGLE_SERVICE_ACCOUNT_JSON }}
          FAL_API_KEY: ${{ secrets.FAL_API_KEY }}
```

### 6.1 generate.py — Logic Flow

| Step | Action | Key Detail |
|---|---|---|
| 1 | Load config.yaml | Determines input_mode, platforms, language, brand voice |
| 2 | Determine briefs for this run | Mode A: read `pending_generation` rows. Mode B: read schedule.csv for current week. Mode C: fetch + summarize news first. |
| 3 | For each brief × each enabled platform | Generate platform-specific copy via Claude API |
| 4 | Image handling | If `images.generate_if_missing` and no `image_url`: call fal.ai → store URL |
| 5 | Write to Sheet | New row per platform per brief. `status: draft`. Timestamp. Source mode logged. |
| 6 | Log run | Append to Config Log tab |

### 6.2 Claude API Prompt Structure

Two-layer prompt system per generation call:

```
# Layer 1: System prompt (prompts/system-prompt.txt)
# Contains: brand voice, industry, language, constraints
You are a social media content writer for {customer.name}, an {customer.industry}
business in Norway. Write in Norwegian. Tone: {content.brand_voice}.
Never use jargon. Always end with: {content.call_to_action}.

# Layer 2: Platform-specific instructions (prompts/{platform}.txt)
# Example: prompts/facebook.txt
Write a Facebook post. Start with a hook question or surprising stat.
Use 1-2 short paragraphs. Include 2-3 relevant emojis. End with CTA.

# User message: the brief
Topic: {brief.theme}. Angle: {brief.post_angle}. Week context: {week_theme}.
```

---

## 7. Pipeline: Publish Posts

**File:** `.github/workflows/publish-posts.yml`
**Schedule:** Daily at 07:30, 11:30, and 16:30 Oslo time (three cron entries).

### 7.1 publish.py — Logic Flow

| Step | Action |
|---|---|
| 1 | Read Sheet rows where `status = approved` AND `scheduled_time <= now()` |
| 2 | For each row: check platform. If `facebook` or `instagram` → call Meta Graph API |
| 3 | Facebook: `POST /{page_id}/feed` with message + optionally attached photo |
| 4 | Instagram: Upload image to `/{account_id}/media` → publish via `/{account_id}/media_publish` |
| 5 | On success: update Sheet row — `status: posted`, `posted_at: now()`, `post_id: returned ID` |
| 6 | On failure: update Sheet row — `status: failed`, `notes: error message`. Log to Config Log. |

### 7.2 Image Hosting for Instagram

The Instagram API requires a publicly accessible image URL. The pipeline handles this as follows:

- If `image_url` is set in the Sheet row (customer-provided): use directly
- If `generated_image_url` is set (fal.ai generated): upload to a GitHub Release asset and use that URL
- GitHub Release assets are publicly accessible without auth — no S3 or CDN needed
- Use one release per month (e.g. `media-2026-03`) as the upload target
- `GITHUB_TOKEN` is auto-provided in Actions — no extra setup

---

## 8. Pipeline: LinkedIn Monthly Digest

**File:** `.github/workflows/monthly-linkedin.yml`
**Schedule:** 1st of every month at 09:00 Oslo time (cron: `0 8 1 * *`)

```yaml
name: Monthly LinkedIn Digest

on:
  schedule:
    - cron: "0 8 1 * *"
  workflow_dispatch:

jobs:
  linkedin-digest:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
      - run: pip install -r requirements.txt
      - run: python src/linkedin_batch.py
        env:
          GOOGLE_SERVICE_ACCOUNT_JSON: ${{ secrets.GOOGLE_SERVICE_ACCOUNT_JSON }}
          SMTP_PASSWORD: ${{ secrets.SMTP_PASSWORD }}
```

### 8.1 Email Format

Each post is presented as a numbered block containing:

- Post number and suggested posting date (evenly distributed across the month)
- Full generated copy — ready to copy-paste into LinkedIn's native scheduler
- Image URL if available (customer clicks to download)
- Link to Sheet row if customer wants to edit copy before posting
- Footer: "Reply to this email if you want any post rewritten."

SMTP is used directly via Python's `smtplib`. No third-party email service required.

---

## 9. Customer Onboarding Checklist

Estimated setup time per new customer: **45–90 minutes**.

| Step | Action | Time | Who |
|---|---|---|---|
| 1 | Fork template repo → rename to `social-automation-{customer-slug}`. Set to Private. | 2 min | Operator |
| 2 | Fill in `config/config.yaml` with customer params | 10 min | Operator |
| 3 | Write/edit `prompts/system-prompt.txt` for brand voice and industry | 15 min | Operator |
| 4 | Pre-fill `content_plan/schedule.csv` for next quarter (Mode B) | 15 min | Operator |
| 5 | Create Google Sheet from template, share with service account email | 5 min | Operator |
| 6 | Add all GitHub Secrets to repo settings | 10 min | Operator |
| 7 | Run `workflow_dispatch` on `generate-drafts.yml` to test generation | 5 min | Operator |
| 8 | Review output in Sheet, verify formatting, approve one test post | 5 min | Operator |
| 9 | Run `workflow_dispatch` on `publish-posts.yml` to test publishing | 5 min | Operator |
| 10 | Hand Sheet link to customer. Walk them through the approval flow. | 15 min | Operator + Customer |

---

## 10. Cost Model Per Customer

Assumes 3 posts/week across 3 platforms = ~36 posts/month.

| Cost Item | Calculation | Monthly Cost |
|---|---|---|
| Claude API — content generation | 36 posts × avg 800 tokens × $3/$15 per MTok | ~$0.50–1.00 |
| Claude API — news summarization (Mode C only) | 4 runs/month × ~2,000 tokens | ~$0.05 |
| fal.ai — image generation | 20 images/month × $0.006/image | ~$0.12 |
| GitHub Actions minutes | ~30 runs/month × ~2 min/run = 60 min | Free |
| Google Sheets API | Well within free quota | Free |
| Meta Graph API | No cost | Free |
| SMTP sending | One email/month | Free |
| **TOTAL PER CUSTOMER** | | **~$0.70–1.20/month** |

> At NOK 3,000–5,000/month per customer, gross margin is ~99%.

---

## 11. Future Upgrade Path

| Trigger | Upgrade | What Changes |
|---|---|---|
| 10+ customers | Central config management repo | One meta-repo lists all customer repos. Operator dashboard for monitoring. |
| 20+ customers | Shared image hosting | Move from GitHub Release assets to S3/Cloudflare R2 (~$0.01/GB) |
| 50+ customers | Multi-tenant SaaS migration | config.yaml becomes DB schema. Approval UI replaces Sheets. Self-onboarding portal. |
| Customer request | Additional platforms | Add new publisher class in `src/publish.py`. TikTok, X follow same pattern. |
| Customer request | Video content | Replace `image_gen.py` with video generation API (Runway, Kling). Same pipeline. |
