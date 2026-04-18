"""
linkedin_batch.py — Monthly LinkedIn digest email.

Compiles all LinkedIn draft posts from the current month,
formats them as a numbered copy-paste-ready email, and sends
it to the customer's notification email via SMTP.

Entry point: main()
Called by .github/workflows/monthly-linkedin.yml
"""

import calendar
import datetime
import math
import os
import smtplib
import sys
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import pytz
import yaml

from src import sheets
from src.sheets import SheetsError


CONFIG_PATH = "config/config.yaml"


def main() -> None:
    with open(CONFIG_PATH) as f:
        config = yaml.safe_load(f)

    if not config.get("enabled", False):
        print("[linkedin_batch] Repo not enabled — set enabled: true in config.yaml to activate.")
        sys.exit(0)

    sid = config["approval"]["google_sheet_id"]
    recipient = config["customer"]["notification_email"]
    subject = config["linkedin_digest"]["subject"]
    tz = pytz.timezone(config["customer"]["timezone"])
    now = datetime.datetime.now(tz)

    print("[linkedin_batch] Compiling LinkedIn drafts for monthly digest...")

    try:
        all_rows = sheets.read_all_rows(sid, tab="LinkedIn")
    except SheetsError as exc:
        print(f"[linkedin_batch] Fatal: could not read sheet: {exc}", file=sys.stderr)
        sys.exit(1)

    linkedin_drafts = [
        row for row in all_rows
        if row.get("status") in ("draft", "approved")
        and _is_this_month(row.get("created_at", ""), now)
    ]

    if not linkedin_drafts:
        print("[linkedin_batch] No LinkedIn drafts found for this month — skipping email.")
        return

    print(f"[linkedin_batch] Found {len(linkedin_drafts)} draft(s). Building digest email...")

    plain_body = _build_plain_body(linkedin_drafts, now, sid)
    html_body = _build_html_body(linkedin_drafts, now, sid)

    _send_email(config, recipient, subject, plain_body, html_body)
    print(f"[linkedin_batch] Digest sent to {recipient}.")


# ---------------------------------------------------------------------------
# Email body builders
# ---------------------------------------------------------------------------

def _suggested_dates(num_posts: int, now: datetime.datetime) -> list:
    """
    Distribute num_posts evenly across the current month.
    E.g., 4 posts in a 28-day month → 7th, 14th, 21st, 28th.
    """
    _, days_in_month = calendar.monthrange(now.year, now.month)
    dates = []
    for i in range(num_posts):
        day = math.floor((i + 1) * days_in_month / (num_posts + 1)) + 1
        day = min(day, days_in_month)
        dates.append(datetime.date(now.year, now.month, day))
    return dates


def _build_plain_body(drafts: list, now: datetime.datetime, sheet_id_str: str) -> str:
    dates = _suggested_dates(len(drafts), now)
    sheet_url = f"https://docs.google.com/spreadsheets/d/{sheet_id_str}"

    month_name = now.strftime("%B %Y")
    lines = [
        f"Dine LinkedIn-innlegg for {month_name} er klare.",
        "",
        f"Se og rediger alle innlegg i Google Sheet: {sheet_url}",
        "",
        "=" * 60,
        "",
    ]

    for i, (row, post_date) in enumerate(zip(drafts, dates), start=1):
        copy = row.get("generated_copy", "").strip()
        image_url = row.get("image_url") or row.get("generated_image_url") or ""
        date_str = post_date.strftime("%-d. %B")

        lines.append(f"INNLEGG {i}  —  Foreslått dato: {date_str}")
        lines.append("-" * 40)
        lines.append(copy)
        if image_url:
            lines.append("")
            lines.append(f"Bilde: {image_url}")
        lines.append("")
        lines.append("=" * 60)
        lines.append("")

    lines.append(
        "Svar på denne e-posten hvis du vil at et innlegg skal skrives om."
    )
    return "\n".join(lines)


def _build_html_body(drafts: list, now: datetime.datetime, sheet_id_str: str) -> str:
    dates = _suggested_dates(len(drafts), now)
    sheet_url = f"https://docs.google.com/spreadsheets/d/{sheet_id_str}"
    month_name = now.strftime("%B %Y")

    parts = [
        "<html><body style='font-family:sans-serif;max-width:680px;margin:auto;color:#222'>",
        f"<h2>LinkedIn-innlegg for {month_name}</h2>",
        f"<p><a href='{sheet_url}'>Åpne Google Sheet for å redigere innleggene</a></p>",
        "<hr>",
    ]

    for i, (row, post_date) in enumerate(zip(drafts, dates), start=1):
        copy_html = row.get("generated_copy", "").strip().replace("\n", "<br>")
        image_url = row.get("image_url") or row.get("generated_image_url") or ""
        date_str = post_date.strftime("%-d. %B")

        parts.append(
            f"<h3 style='margin-bottom:4px'>Innlegg {i}"
            f"<span style='font-weight:normal;font-size:0.9em;color:#555'>"
            f" — Foreslått dato: {date_str}</span></h3>"
        )
        parts.append(
            f"<div style='background:#f9f9f9;border-left:3px solid #4a90d9;"
            f"padding:12px 16px;margin:8px 0;white-space:pre-wrap'>{copy_html}</div>"
        )
        if image_url:
            parts.append(
                f"<p style='margin:4px 0'>"
                f"<a href='{image_url}'>Last ned bilde</a></p>"
            )
        parts.append("<hr>")

    parts.append(
        "<p><em>Svar på denne e-posten hvis du vil at et innlegg skal skrives om.</em></p>"
    )
    parts.append("</body></html>")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# SMTP send
# ---------------------------------------------------------------------------

def _send_email(
    config: dict,
    recipient: str,
    subject: str,
    plain_body: str,
    html_body: str,
) -> None:
    smtp_cfg = config["smtp"]
    host = smtp_cfg["host"]
    port = int(smtp_cfg["port"])
    username = smtp_cfg["username"]
    from_address = smtp_cfg["from_address"]
    password = os.environ["SMTP_PASSWORD"]

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = from_address
    msg["To"] = recipient
    msg.attach(MIMEText(plain_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP(host, port) as server:
        server.ehlo()
        server.starttls()
        server.login(username, password)
        server.sendmail(from_address, [recipient], msg.as_string())


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _is_this_month(created_at_str: str, now: datetime.datetime) -> bool:
    """Return True if the created_at timestamp is in the current month."""
    if not created_at_str:
        return False
    try:
        dt = datetime.datetime.fromisoformat(created_at_str)
        return dt.month == now.month and dt.year == now.year
    except ValueError:
        return False


if __name__ == "__main__":
    main()
