"""
generate.py — Content generation pipeline.

Reads briefs (via manual Sheet rows, scheduled CSV, or automated news fetch),
calls the OpenAI API to generate platform-specific copy, optionally generates
images via fal.ai (with headline overlay and logo), and writes draft rows to
the Google Sheet.

Entry point: main()
Called by .github/workflows/generate-drafts.yml
"""

import csv
import datetime
import sys
import uuid
import os

import openai
import pytz
import yaml

from src import image_gen, news_fetch, sheets, github_assets
from src.sheets import SheetsError

MODEL = "gpt-4.1"
MODEL_MINI = "gpt-4.1-mini"
CONFIG_PATH = "config/config.yaml"


# ---------------------------------------------------------------------------
# Config helpers
# ---------------------------------------------------------------------------

def load_config() -> dict:
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def enabled_platforms(config: dict) -> list[str]:
    return [
        p for p in ["facebook", "instagram", "linkedin"]
        if config["platforms"][p]["enabled"]
    ]


def sheet_id(config: dict) -> str:
    return config["approval"]["google_sheet_id"]


# ---------------------------------------------------------------------------
# Brief determination
# ---------------------------------------------------------------------------

def briefs_manual(config: dict) -> list[dict]:
    """Mode A: pick up rows with status 'pending_generation'."""
    rows = sheets.get_rows_by_status(sheet_id(config), "pending_generation")
    result = []
    for row in rows:
        result.append({
            "brief": row.get("brief", ""),
            "week_theme": row.get("week_theme", ""),
            "source_mode": "manual",
            "original_row_index": row["_row_index"],
            "image_url": row.get("image_url", ""),
        })
    return result


def briefs_scheduled(config: dict) -> list[dict]:
    """Mode B: find this week's theme in schedule.csv."""
    tz = pytz.timezone(config["customer"]["timezone"])
    now = datetime.datetime.now(tz)
    current_week = now.isocalendar()[1]

    with open("content_plan/schedule.csv", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if int(row["week"]) == current_week:
                brief_text = (
                    f"Theme: {row['theme']}. "
                    f"Niche focus: {row['niche_focus']}. "
                    f"Post angle: {row['post_angle']}."
                )
                return [{
                    "brief": brief_text,
                    "week_theme": row["theme"],
                    "post_angle": row.get("post_angle", ""),
                    "source_mode": "scheduled",
                    "original_row_index": None,
                    "image_url": "",
                }]

    print(f"[generate] No schedule entry found for week {current_week} — skipping run.")
    return []


def briefs_automated(config: dict) -> list[dict]:
    """Mode C: fetch Norwegian/international news and build brief from summary. Falls back to scheduled."""
    result = news_fetch.fetch_news_brief(config)
    if not result:
        print("[generate] No news summary returned — falling back to scheduled briefs.")
        return briefs_scheduled(config)

    # result may be a dict (rich) or plain string (fallback)
    if isinstance(result, dict):
        brief_text = result.get("brief", "")
        key_stats = result.get("key_stats", "")
        source_url = result.get("source_url", "")
        full_brief = brief_text
        if key_stats and key_stats != "Ingen konkrete tall funnet":
            full_brief += f"\n\nNøkkeltall: {key_stats}"
        if source_url:
            full_brief += f"\n\nKilde: {source_url}"
    else:
        full_brief = result
        source_url = ""

    return [{
        "brief": full_brief,
        "week_theme": "",
        "post_angle": "source-grounded",
        "source_mode": "automated",
        "original_row_index": None,
        "image_url": "",
        "source_url": source_url,
    }]


def briefs_service_anchored(config: dict) -> list[dict]:
    """
    Mode: scheduled brief anchored to a specific customer service/use case.

    Picks a service from config.content.services in round-robin order based on
    the ISO week number, then appends service context so the LLM ties the post
    to a concrete offering and links back to the customer's website.
    """
    scheduled = briefs_scheduled(config)
    if not scheduled:
        return []

    services = config["content"].get("services", [])
    if not services:
        # No services configured — fall back to plain scheduled
        return scheduled

    tz = pytz.timezone(config["customer"]["timezone"])
    now = datetime.datetime.now(tz)
    iso_week = now.isocalendar()[1]
    service = services[iso_week % len(services)]

    brief = scheduled[0].copy()
    service_context = (
        f"\n\nTjenesteanker: Dette innlegget skal naturlig lede mot tjenesten "
        f"«{service['name']}» — {service['description']} "
        f"CTA skal peke til {service['url']}"
    )
    brief["brief"] = brief["brief"] + service_context
    brief["source_mode"] = "service_anchored"
    brief["post_angle"] = "cta"
    return [brief]


def briefs_rotation(config: dict) -> list[dict]:
    """
    Mode: rotate through news → scheduled → service-anchored across Mon/Wed/Fri runs.

    Monday    (weekday 0): news-based (automated)
    Wednesday (weekday 2): schedule-based
    Friday    (weekday 4): schedule + service anchor
    Other days (manual trigger): falls through to automated as default
    """
    tz = pytz.timezone(config["customer"]["timezone"])
    weekday = datetime.datetime.now(tz).weekday()  # 0=Mon … 6=Sun

    if weekday == 0:
        print("[generate] Rotation: Monday → news-based brief.")
        return briefs_automated(config)
    elif weekday == 2:
        print("[generate] Rotation: Wednesday → scheduled brief.")
        return briefs_scheduled(config)
    elif weekday == 4:
        print("[generate] Rotation: Friday → service-anchored brief.")
        return briefs_service_anchored(config)
    else:
        # Manual trigger on an off-day — default to news with scheduled fallback
        print(f"[generate] Rotation: off-schedule day (weekday={weekday}) → automated brief.")
        return briefs_automated(config)


def determine_briefs(config: dict) -> list[dict]:
    mode = config["content"]["input_mode"]
    if mode == "manual":
        return briefs_manual(config)
    elif mode == "scheduled":
        return briefs_scheduled(config)
    elif mode == "automated":
        return briefs_automated(config)
    elif mode == "rotation":
        return briefs_rotation(config)
    else:
        raise ValueError(f"Unknown input_mode: '{mode}'")


# ---------------------------------------------------------------------------
# Prompt loading
# ---------------------------------------------------------------------------

def load_prompts(platform: str) -> tuple[str, str]:
    system_prompt = open("prompts/system-prompt.txt").read()
    platform_prompt = open(f"prompts/{platform}.txt").read()
    return system_prompt, platform_prompt


# ---------------------------------------------------------------------------
# OpenAI API calls
# ---------------------------------------------------------------------------

def generate_copy(brief: dict, platform: str, config: dict) -> str:
    client = openai.OpenAI()
    system_prompt, platform_prompt = load_prompts(platform)

    week_theme = brief.get("week_theme", "")
    post_angle = brief.get("post_angle", "")
    brief_text = brief["brief"]
    source_url = brief.get("source_url", "")

    user_message = f"Emne: {brief_text}."
    if source_url:
        user_message += f"\n\nKildemateriale: {brief_text}. Bruk disse dataene som forankring for innlegget."
    if post_angle and post_angle != "source-grounded":
        user_message += f" Vinkel: {post_angle}."
    if week_theme:
        user_message += f" Ukestema: {week_theme}."

    response = client.chat.completions.create(
        model=MODEL,
        max_tokens=1024,
        messages=[
            {"role": "system", "content": system_prompt + "\n\n" + platform_prompt},
            {"role": "user", "content": user_message},
        ],
    )
    return response.choices[0].message.content.strip()


def generate_image_prompt(copy_text: str, brief: str) -> str:
    """Generate a vivid, contextually relevant scene description for fal.ai."""
    client = openai.OpenAI()
    prompt = (
        "You are a creative director producing a professional social media image for a Norwegian marketing firm.\n\n"
        f"Post copy:\n{copy_text[:600]}\n\n"
        f"Brief: {brief[:300]}\n\n"
        "Write a single image generation prompt (max 120 words) describing a photorealistic scene "
        "that fits the post topic. The scene should feel like a Norwegian professional office environment. "
        "Style rules: photorealistic, professional, warm Norwegian office lighting, no text in image, no people's faces visible.\n\n"
        "Respond with only the image prompt, nothing else."
    )
    response = client.chat.completions.create(
        model=MODEL_MINI,
        max_tokens=200,
        messages=[{"role": "user", "content": prompt}],
    )
    return response.choices[0].message.content.strip()


def generate_headline(copy_text: str) -> str:
    """Extract a punchy 4-6 word Norwegian headline from generated copy."""
    client = openai.OpenAI()
    prompt = (
        "Extract a punchy 4-6 word Norwegian headline from this social media post. "
        "The headline should be bold and direct — suitable for overlaying on an image. "
        "Respond with only the headline, no punctuation at the end.\n\n"
        f"Post:\n{copy_text[:800]}"
    )
    response = client.chat.completions.create(
        model=MODEL_MINI,
        max_tokens=30,
        messages=[{"role": "user", "content": prompt}],
    )
    return response.choices[0].message.content.strip()


# ---------------------------------------------------------------------------
# Row ID generation
# ---------------------------------------------------------------------------

def make_post_id() -> str:
    tz = pytz.timezone("Europe/Oslo")
    now = datetime.datetime.now(tz)
    short_uuid = uuid.uuid4().hex[:6]
    return f"post_{now.strftime('%Y%m%d')}_{short_uuid}"


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def main() -> None:
    config = load_config()

    if not config.get("enabled", False):
        print("[generate] Repo not enabled — set enabled: true in config.yaml to activate.")
        sys.exit(0)

    sid = sheet_id(config)
    tz = pytz.timezone(config["customer"]["timezone"])
    now = datetime.datetime.now(tz)
    logo_path = config["images"].get("logo_path", "assets/logo.png")

    errors = []
    posts_generated = 0

    # --- 1. Determine briefs ---
    try:
        briefs = determine_briefs(config)
    except Exception as exc:
        print(f"[generate] Fatal: could not determine briefs: {exc}", file=sys.stderr)
        sys.exit(1)

    if not briefs:
        print("[generate] No briefs to process this run.")
        _log_run(sid, now, config["content"]["input_mode"], 0, ["No briefs for this run"])
        return

    platforms = enabled_platforms(config)
    iso_cal = now.isocalendar()
    iso_year, iso_week = iso_cal[0], iso_cal[1]

    # --- 2. For each brief × platform ---
    for brief in briefs:
        # Mark manual rows as processing before we start
        if brief["source_mode"] == "manual" and brief.get("original_row_index"):
            try:
                sheets.update_row(sid, brief["original_row_index"], {"status": "processing"})
            except SheetsError as exc:
                print(f"[generate] Warning: could not mark row as processing: {exc}")

        for platform in platforms:
            # --- Weekly cap check ---
            cap = config["posting"].get(f"{platform}_per_week", 0)
            tab = platform.capitalize()
            existing = sheets.count_rows_this_week(sid, tab, iso_week, iso_year)
            if existing >= cap:
                print(f"[generate] {platform}: already at cap ({existing}/{cap}) for week {iso_week} — skipping.")
                continue

            try:
                # --- Generate copy ---
                print(f"[generate] Generating {platform} copy for: {brief['brief'][:60]}...")
                copy = generate_copy(brief, platform, config)

                # --- Image handling ---
                generated_image_url = ""
                if (
                    config["images"].get("generate_if_missing")
                    and not brief.get("image_url")
                ):
                    try:
                        # Build contextual image prompt from the generated copy
                        img_prompt = generate_image_prompt(copy, brief["brief"])
                        print(f"[generate] Image prompt: {img_prompt[:80]}...")

                        base_url = image_gen.generate_image(
                            img_prompt,
                            config["images"]["aspect_ratio"],
                        )
                        print(f"[generate] Base image generated: {base_url}")

                        image_bytes = image_gen.compose_image(base_url, logo_path)

                        # Upload composited image to GitHub Releases for permanent hosting
                        filename = f"{make_post_id()}_{platform}.png"
                        try:
                            generated_image_url = github_assets.upload_bytes(image_bytes, filename)
                            print(f"[generate] Composited image uploaded: {generated_image_url}")
                        except Exception as upload_exc:
                            # Upload failed — leave blank so the sheet cell is clearly empty
                            # rather than silently storing an uncomposited fal.ai URL
                            generated_image_url = ""
                            print(f"[generate] Warning: GitHub Release upload failed: {upload_exc}")

                    except Exception as img_exc:
                        print(f"[generate] Warning: image generation failed: {img_exc}")

                # --- Build sheet row ---
                status = "draft" if config["approval"]["required"] else "approved"
                row_data = {
                    "id": make_post_id(),
                    "created_at": now.isoformat(),
                    "source_mode": brief["source_mode"],
                    "week_theme": brief.get("week_theme", ""),
                    "brief": brief["brief"],
                    "platform": platform,
                    "generated_copy": copy,
                    "image_url": brief.get("image_url", ""),
                    "generated_image_url": generated_image_url,
                    "scheduled_time": "",
                    "status": status,
                    "posted_at": "",
                    "post_id": "",
                    "notes": "",
                }

                sheets.append_row(sid, row_data, tab=platform.capitalize())
                posts_generated += 1
                print(f"[generate] Written to {platform.capitalize()} tab with status='{status}'.")

            except Exception as exc:
                msg = f"{platform} / brief='{brief['brief'][:40]}': {exc}"
                errors.append(msg)
                print(f"[generate] ERROR: {msg}", file=sys.stderr)

        # Mark manual source row as draft (or failed if all platforms errored)
        if brief["source_mode"] == "manual" and brief.get("original_row_index"):
            final_status = "draft" if posts_generated > 0 else "failed"
            try:
                sheets.update_row(sid, brief["original_row_index"], {"status": final_status})
            except SheetsError as exc:
                print(f"[generate] Warning: could not update source row status: {exc}")

    # --- 3. Log run ---
    _log_run(sid, now, config["content"]["input_mode"], posts_generated, errors)

    if errors and posts_generated == 0:
        print("[generate] All generations failed — exiting with error.", file=sys.stderr)
        sys.exit(1)

    print(f"[generate] Done. {posts_generated} post(s) written, {len(errors)} error(s).")


def _log_run(
    sheet_id: str,
    timestamp: datetime.datetime,
    mode: str,
    posts_generated: int,
    errors: list[str],
) -> None:
    entry = {
        "timestamp": timestamp.isoformat(),
        "mode": mode,
        "posts_generated": posts_generated,
        "errors": "; ".join(errors) if errors else "",
    }
    try:
        sheets.append_log(sheet_id, entry)
    except SheetsError as exc:
        print(f"[generate] Warning: could not write to Config Log: {exc}")


if __name__ == "__main__":
    main()
