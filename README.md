# Social Media Automation Template

A per-customer, template-based system that generates and publishes social media content using AI. Each customer gets their own fork of this repo with their own `config/config.yaml`. No shared infrastructure.

**Cost:** ~$0.70–1.20/month per customer in API costs at 36 posts/month.

---

## Stack

| Component | Technology |
|---|---|
| Runner | GitHub Actions |
| Content generation | Claude API (`claude-sonnet-4-20250514`) |
| Approval queue | Google Sheets |
| Publishing | Meta Graph API (Facebook + Instagram) |
| Image generation | fal.ai |
| LinkedIn | Generate only — monthly email digest |
| Email | Python smtplib |

---

## Onboarding a New Customer

**Estimated time: 45–90 minutes**

### 1. Fork and configure

```bash
# Fork this repo → rename to social-automation-{customer-slug} → set to Private
# Then fill in config/config.yaml:
nano config/config.yaml
```

Key fields to fill in:
- `customer.name`, `customer.notification_email`
- `platforms.facebook.page_id`, `platforms.instagram.account_id`
- `approval.google_sheet_id`
- `content.input_mode` (`manual` | `scheduled` | `automated`)

### 2. Set up Google Sheet

1. Create a new Google Sheet with two tabs: **Content Queue** and **Config Log**
2. Add these columns to Content Queue (row 1):
   `id, created_at, source_mode, week_theme, brief, platform, generated_copy, image_url, generated_image_url, scheduled_time, status, posted_at, post_id, notes`
3. Share the sheet with your GCP service account email (Editor access)
4. Copy the Sheet ID from the URL into `config.approval.google_sheet_id`

### 3. Add GitHub Secrets

Go to repo **Settings → Secrets and variables → Actions** and add:

| Secret | Where to get it |
|---|---|
| `ANTHROPIC_API_KEY` | console.anthropic.com |
| `META_ACCESS_TOKEN` | Meta Business Manager → System Users |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Google Cloud Console → IAM → Service Accounts |
| `FAL_API_KEY` | fal.ai dashboard |
| `SMTP_PASSWORD` | Your email provider |

`GITHUB_TOKEN` is provided automatically by GitHub Actions.

### 4. Customize prompts

Edit `prompts/system-prompt.txt` with the customer's brand voice and industry context.
Platform-specific instructions are in `prompts/facebook.txt`, `prompts/instagram.txt`, `prompts/linkedin.txt`.

### 5. Pre-fill content calendar (Mode B)

Edit `content_plan/schedule.csv` with week themes for the coming quarter.

### 6. Validate setup

```bash
pip install -r requirements.txt
python scripts/setup.py
```

### 7. Test end-to-end

1. Go to **Actions → Generate Drafts → Run workflow**
2. Check the Google Sheet — you should see rows with `status: draft`
3. Set one row's status to `approved` and set a `scheduled_time` in the past
4. Go to **Actions → Publish Posts → Run workflow**
5. Confirm the post appears on Facebook/Instagram

---

## How It Works

### Input Modes

| Mode | Config value | How it works |
|---|---|---|
| Manual | `input_mode: manual` | Customer adds a row to Sheet with `status: pending_generation`. Pipeline generates copy on next run. |
| Scheduled | `input_mode: scheduled` | Pipeline reads `content_plan/schedule.csv` for the current week number and uses that theme as the brief. |
| Automated | `input_mode: automated` | `news_fetch.py` pulls RSS feeds, summarizes via Claude, uses summary as brief. |

### Status Flow

```
pending_generation → processing → draft → approved → posted
                                                   → failed
```

### Schedules

| Workflow | Schedule | Action |
|---|---|---|
| `generate-drafts.yml` | Mon/Wed/Fri 06:00 Oslo | Reads briefs → calls Claude → writes drafts to Sheet |
| `publish-posts.yml` | Daily 09:00, 12:00, 16:00 Oslo | Reads approved rows → posts to Facebook + Instagram |
| `monthly-linkedin.yml` | 1st of month 09:00 Oslo | Compiles LinkedIn drafts → sends email digest |

All workflows also support manual triggering via `workflow_dispatch`.

### LinkedIn

LinkedIn posts are **never auto-published**. LinkedIn's algorithm suppresses API-posted content. Instead:
1. `generate.py` writes LinkedIn copy to the Sheet with `status: draft`
2. On the 1st of each month, `linkedin_batch.py` emails all that month's LinkedIn drafts to `customer.notification_email`
3. Customer copy-pastes into LinkedIn's native scheduler

---

## Repository Structure

```
.github/workflows/      GitHub Actions workflow definitions
config/config.yaml      All customer parameters
content_plan/schedule.csv  Weekly content calendar (Mode B)
prompts/                System prompt + per-platform instructions
src/
  generate.py           Content generation pipeline
  publish.py            Facebook + Instagram posting
  linkedin_batch.py     Monthly LinkedIn email
  sheets.py             Google Sheets helpers
  image_gen.py          fal.ai image generation
  news_fetch.py         RSS fetch + Claude summarization (Mode C)
scripts/setup.py        Interactive onboarding validator
requirements.txt        Python dependencies
```

---

## Local Development

```bash
pip install -r requirements.txt

# Set required env vars
export ANTHROPIC_API_KEY=sk-ant-...
export GOOGLE_SERVICE_ACCOUNT_JSON='{"type":"service_account",...}'
export FAL_API_KEY=...

# Run generation pipeline
python src/generate.py

# Run setup validator
python scripts/setup.py
```

---

## Cost Model (per customer, ~36 posts/month)

| Item | Cost |
|---|---|
| Claude API (content generation) | ~$0.50–1.00 |
| fal.ai (image generation, 20 images) | ~$0.12 |
| GitHub Actions | Free |
| Google Sheets API | Free |
| Meta Graph API | Free |
| **Total** | **~$0.70–1.20/month** |
