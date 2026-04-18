"""
github_assets.py — Shared GitHub Release asset upload utility.

Provides permanent image hosting via GitHub Release assets.
Used by both generate.py (upload composited images) and publish.py (re-host fal.ai URLs).
"""

import datetime
import os

import requests


def upload_bytes(image_bytes: bytes, filename: str) -> str:
    """Upload raw bytes to the monthly GitHub Release and return permanent URL."""
    upload_url_base, headers = _get_monthly_release_upload_url()
    content_type = "image/png" if filename.lower().endswith(".png") else "image/jpeg"
    upload_resp = requests.post(
        upload_url_base,
        headers={**headers, "Content-Type": content_type},
        params={"name": filename},
        data=image_bytes,
        timeout=60,
    )
    upload_resp.raise_for_status()
    return upload_resp.json()["browser_download_url"]


def upload_from_url(source_url: str) -> str:
    """Download image from URL and re-upload to GitHub Releases. Returns permanent URL."""
    img_resp = requests.get(source_url, timeout=60)
    img_resp.raise_for_status()
    image_bytes = img_resp.content

    raw_name = source_url.split("/")[-1].split("?")[0]
    filename = raw_name if raw_name and "." in raw_name else \
        f"image_{datetime.datetime.utcnow().strftime('%Y%m%d%H%M%S')}.jpg"

    return upload_bytes(image_bytes, filename)


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------

def _get_monthly_release_upload_url() -> tuple[str, dict]:
    """Get or create the monthly GitHub Release and return (upload_url_base, auth_headers)."""
    token = os.environ.get("GITHUB_TOKEN", "")
    repo = os.environ.get("GITHUB_REPO", "")
    if not token or not repo:
        raise RuntimeError(
            "GITHUB_TOKEN and GITHUB_REPO must be set for GitHub Release image hosting"
        )

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    api_base = f"https://api.github.com/repos/{repo}"
    tag = datetime.datetime.utcnow().strftime("media-%Y-%m")

    resp = requests.get(f"{api_base}/releases/tags/{tag}", headers=headers, timeout=15)
    if resp.status_code == 200:
        release = resp.json()
    elif resp.status_code == 404:
        create_resp = requests.post(
            f"{api_base}/releases",
            headers=headers,
            json={
                "tag_name": tag,
                "name": f"Media assets {tag}",
                "body": "Auto-generated image assets for social media posts.",
                "draft": False,
                "prerelease": False,
            },
            timeout=15,
        )
        create_resp.raise_for_status()
        release = create_resp.json()
    else:
        resp.raise_for_status()

    upload_url_base = release["upload_url"].split("{")[0]
    return upload_url_base, headers
