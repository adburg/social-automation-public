"""
publish.py — Facebook + Instagram publishing pipeline.

Reads approved rows from the Google Sheet (status='approved', scheduled_time <= now)
and publishes them via the Meta Graph API.

Entry point: main()
Called by .github/workflows/publish-posts.yml
"""

import datetime
import os
import sys

import pytz
import requests
import yaml

from src import sheets, github_assets
from src.sheets import SheetsError


CONFIG_PATH = "config/config.yaml"
GRAPH_BASE = "https://graph.facebook.com/v19.0"


def main() -> None:
    with open(CONFIG_PATH) as f:
        config = yaml.safe_load(f)

    if not config.get("enabled", False):
        print("[publish] Repo not enabled — set enabled: true in config.yaml to activate.")
        sys.exit(0)

    sid = config["approval"]["google_sheet_id"]
    tz = pytz.timezone(config["customer"]["timezone"])
    now = datetime.datetime.now(tz)
    access_token = os.environ["META_ACCESS_TOKEN"]

    print("[publish] Checking for approved posts to publish...")

    try:
        approved_rows = sheets.get_rows_by_status(sid, "approved", tab="Facebook")
    except SheetsError as exc:
        print(f"[publish] Fatal: could not read sheet: {exc}", file=sys.stderr)
        sys.exit(1)

    due_rows = [
        row for row in approved_rows
        if _is_due(row.get("scheduled_time", ""), now)
    ]

    if not due_rows:
        print("[publish] No posts due for publishing.")
        return

    print(f"[publish] {len(due_rows)} post(s) due.")

    for row in due_rows:
        platform = row.get("platform", "")
        row_idx = row["_row_index"]
        try:
            if platform == "facebook":
                post_id = _publish_facebook(row, config, access_token)
            elif platform == "instagram":
                post_id = _publish_instagram(row, config, access_token)
            else:
                print(f"[publish] Skipping unsupported platform: {platform}")
                continue

            sheets.update_row(sid, row_idx, {
                "status": "posted",
                "posted_at": now.isoformat(),
                "post_id": post_id,
            }, tab=platform.capitalize())
            print(f"[publish] Row {row_idx} posted to {platform}: {post_id}")

        except Exception as exc:
            print(f"[publish] ERROR on row {row_idx}: {exc}", file=sys.stderr)
            try:
                sheets.update_row(sid, row_idx, {
                    "status": "failed",
                    "notes": str(exc)[:500],
                }, tab=platform.capitalize())
            except SheetsError as sheet_exc:
                print(f"[publish] Warning: could not update failed row: {sheet_exc}", file=sys.stderr)

    print("[publish] Done.")


# ---------------------------------------------------------------------------
# Facebook
# ---------------------------------------------------------------------------

def _publish_facebook(row: dict, config: dict, access_token: str) -> str:
    page_id = config["platforms"]["facebook"]["page_id"]
    message = row.get("generated_copy", "")
    image_url = row.get("image_url") or row.get("generated_image_url") or ""

    if image_url:
        # Photo post — POST /{page_id}/photos with image URL and caption
        url = f"{GRAPH_BASE}/{page_id}/photos"
        payload = {
            "url": image_url,
            "caption": message,
            "access_token": access_token,
        }
    else:
        # Text-only post — POST /{page_id}/feed
        url = f"{GRAPH_BASE}/{page_id}/feed"
        payload = {
            "message": message,
            "access_token": access_token,
        }

    resp = requests.post(url, data=payload, timeout=30)
    _raise_for_meta_error(resp)
    data = resp.json()
    # /photos returns {"id": "<photo_id>"} and optionally {"post_id": "<post_id>"}
    # /feed returns {"id": "<page_id>_<post_id>"}
    return data.get("post_id") or data.get("id", "unknown")


# ---------------------------------------------------------------------------
# Instagram
# ---------------------------------------------------------------------------

def _publish_instagram(row: dict, config: dict, access_token: str) -> str:
    ig_account_id = config["platforms"]["instagram"]["account_id"]
    message = row.get("generated_copy", "")

    # Resolve image URL — Instagram requires a publicly accessible HTTPS URL
    image_url = row.get("image_url", "")
    generated_image_url = row.get("generated_image_url", "")

    if not image_url and generated_image_url:
        # fal.ai CDN URLs may expire — upload to GitHub Release for permanent hosting
        image_url = github_assets.upload_from_url(generated_image_url)

    if not image_url:
        raise RuntimeError(
            "Instagram requires an image — no image_url or generated_image_url available"
        )

    # Step 1: Create media container
    create_url = f"{GRAPH_BASE}/{ig_account_id}/media"
    create_payload = {
        "image_url": image_url,
        "caption": message,
        "access_token": access_token,
    }
    resp = requests.post(create_url, data=create_payload, timeout=30)
    _raise_for_meta_error(resp)
    creation_id = resp.json()["id"]

    # Step 2: Publish the container
    publish_url = f"{GRAPH_BASE}/{ig_account_id}/media_publish"
    publish_payload = {
        "creation_id": creation_id,
        "access_token": access_token,
    }
    resp = requests.post(publish_url, data=publish_payload, timeout=30)
    _raise_for_meta_error(resp)
    return resp.json()["id"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _raise_for_meta_error(resp: requests.Response) -> None:
    """Raise RuntimeError with the Meta API error message if the response failed."""
    if not resp.ok:
        try:
            error_data = resp.json().get("error", {})
            msg = error_data.get("message", resp.text)
        except Exception:
            msg = resp.text
        raise RuntimeError(f"Meta API error {resp.status_code}: {msg}")


def _is_due(scheduled_time_str: str, now: datetime.datetime) -> bool:
    """Return True if scheduled_time is blank (publish ASAP) or is in the past/now."""
    if not scheduled_time_str:
        return True
    try:
        scheduled = datetime.datetime.fromisoformat(scheduled_time_str)
        if scheduled.tzinfo is None:
            scheduled = scheduled.replace(tzinfo=now.tzinfo)
        return scheduled <= now
    except ValueError:
        return True


if __name__ == "__main__":
    main()
