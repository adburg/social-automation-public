"""
setup.py — Interactive onboarding helper for new customer deployments.

Run this script after forking the template repo to validate your config
and get a step-by-step checklist of what still needs to be done.

Usage:
    python scripts/setup.py
"""

import json
import os
import sys

import yaml


CONFIG_PATH = "config/config.yaml"

REQUIRED_SECRETS = [
    "ANTHROPIC_API_KEY",
    "META_ACCESS_TOKEN",
    "GOOGLE_SERVICE_ACCOUNT_JSON",
    "FAL_API_KEY",
    "SMTP_PASSWORD",
]

CHECKLIST = [
    ("Fork template repo and rename to social-automation-{customer-slug}", True),
    ("Fill in config/config.yaml with customer parameters", False),
    ("Write prompts/system-prompt.txt for brand voice and industry", False),
    ("Pre-fill content_plan/schedule.csv for next quarter (Mode B)", False),
    ("Create Google Sheet from template, share with service account email", True),
    ("Add all GitHub Secrets to repo settings", True),
    ("Run workflow_dispatch on generate-drafts.yml to test generation", True),
    ("Review output in Sheet, verify formatting, approve one test post", True),
    ("Run workflow_dispatch on publish-posts.yml to test publishing", True),
    ("Hand Sheet link to customer and walk them through approval flow", True),
]


def check_config() -> list[str]:
    """Validate config.yaml and return a list of issues."""
    issues = []
    if not os.path.exists(CONFIG_PATH):
        return [f"{CONFIG_PATH} not found — copy from template and fill in values"]

    with open(CONFIG_PATH) as f:
        config = yaml.safe_load(f)

    customer = config.get("customer", {})
    if not customer.get("name") or customer["name"] == "Eksempelbedrift AS":
        issues.append("config.customer.name is still the example value — update it")
    if not customer.get("notification_email") or "eksempel.no" in customer.get("notification_email", ""):
        issues.append("config.customer.notification_email is still the example — update it")

    if not config.get("approval", {}).get("google_sheet_id"):
        issues.append("config.approval.google_sheet_id is empty — add your Google Sheet ID")

    platforms = config.get("platforms", {})
    if platforms.get("facebook", {}).get("enabled") and not platforms["facebook"].get("page_id"):
        issues.append("platforms.facebook.page_id is empty — add your Meta Page ID")
    if platforms.get("instagram", {}).get("enabled") and not platforms["instagram"].get("account_id"):
        issues.append("platforms.instagram.account_id is empty — add your Instagram Business Account ID")

    return issues


def check_env_secrets() -> list[str]:
    """Check which required secrets are present as environment variables."""
    missing = [s for s in REQUIRED_SECRETS if not os.environ.get(s)]
    return missing


def check_google_service_account() -> list[str]:
    """Validate the structure of GOOGLE_SERVICE_ACCOUNT_JSON if present."""
    issues = []
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not raw:
        return issues  # Already caught by check_env_secrets
    try:
        info = json.loads(raw)
        required_keys = ["type", "project_id", "private_key", "client_email"]
        for key in required_keys:
            if key not in info:
                issues.append(f"GOOGLE_SERVICE_ACCOUNT_JSON missing field: '{key}'")
    except json.JSONDecodeError:
        issues.append("GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON")
    return issues


def main() -> None:
    print("=" * 60)
    print("  Social Media Automation — Customer Setup Checker")
    print("=" * 60)
    print()

    all_ok = True

    # Config validation
    print("--- config/config.yaml ---")
    config_issues = check_config()
    if config_issues:
        all_ok = False
        for issue in config_issues:
            print(f"  [!] {issue}")
    else:
        print("  [OK] config.yaml looks good")
    print()

    # Env / secrets check
    print("--- GitHub Secrets (checked via env vars) ---")
    missing_secrets = check_env_secrets()
    if missing_secrets:
        all_ok = False
        for s in missing_secrets:
            print(f"  [!] Missing: {s}")
        print("  Note: secrets only visible during GitHub Actions runs")
    else:
        print("  [OK] All required env vars/secrets present")

    service_account_issues = check_google_service_account()
    for issue in service_account_issues:
        print(f"  [!] {issue}")
        all_ok = False
    print()

    # Onboarding checklist
    print("--- Onboarding Checklist ---")
    for i, (step, manual) in enumerate(CHECKLIST, 1):
        tag = "(manual)" if manual else "(auto-checked above)"
        print(f"  {i:2d}. [ ] {step} {tag}")
    print()

    # Final verdict
    if all_ok:
        print("[OK] Automated checks passed. Complete the manual checklist steps above.")
    else:
        print("[!] Issues found — fix them before running the pipeline.")
        sys.exit(1)


if __name__ == "__main__":
    main()
