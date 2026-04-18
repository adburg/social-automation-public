"""
sheets.py — Google Sheets read/write helpers.

Each platform has its own tab: "Facebook", "LinkedIn", "Instagram".
Audit entries go to "Config Log".
Uses gspread + google-auth with a service account loaded from the
GOOGLE_SERVICE_ACCOUNT_JSON environment variable.
"""

import datetime
import json
import os

import gspread
from google.oauth2.service_account import Credentials

SHEET_COLUMNS = [
    "id",
    "created_at",
    "source_mode",
    "week_theme",
    "brief",
    "platform",
    "generated_copy",
    "image_url",
    "generated_image_url",
    "scheduled_time",
    "status",
    "posted_at",
    "post_id",
    "notes",
]

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


class SheetsError(Exception):
    pass


def get_client() -> gspread.Client:
    """Return an authorized gspread client using the service account JSON from env."""
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not raw:
        raise SheetsError("GOOGLE_SERVICE_ACCOUNT_JSON environment variable is not set")
    try:
        info = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SheetsError(f"GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON: {exc}") from exc
    try:
        creds = Credentials.from_service_account_info(info, scopes=SCOPES)
        return gspread.authorize(creds)
    except Exception as exc:
        raise SheetsError(f"Failed to authorize Google Sheets client: {exc}") from exc


def get_worksheet(sheet_id: str, tab_name: str) -> gspread.Worksheet:
    """Open a Google Sheet by ID and return the named worksheet tab."""
    try:
        client = get_client()
        spreadsheet = client.open_by_key(sheet_id)
        return spreadsheet.worksheet(tab_name)
    except SheetsError:
        raise
    except gspread.exceptions.SpreadsheetNotFound:
        raise SheetsError(f"Spreadsheet not found: {sheet_id}")
    except gspread.exceptions.WorksheetNotFound:
        raise SheetsError(f"Worksheet tab not found: '{tab_name}' in sheet {sheet_id}")
    except Exception as exc:
        raise SheetsError(f"Failed to open worksheet '{tab_name}': {exc}") from exc


def read_all_rows(sheet_id: str, tab: str = "Content Queue") -> list[dict]:
    """Return all rows from the given tab as a list of dicts keyed by column header."""
    try:
        ws = get_worksheet(sheet_id, tab)
        return ws.get_all_records(default_blank="")
    except SheetsError:
        raise
    except Exception as exc:
        raise SheetsError(f"Failed to read rows from '{tab}': {exc}") from exc


def get_rows_by_status(sheet_id: str, status: str, tab: str = "Content Queue") -> list[dict]:
    """
    Return all rows where the 'status' column matches the given value.
    Each returned dict includes '_row_index' (1-based sheet row number, accounting for header).
    """
    try:
        ws = get_worksheet(sheet_id, tab)
        all_values = ws.get_all_values()
    except SheetsError:
        raise
    except Exception as exc:
        raise SheetsError(f"Failed to fetch rows by status: {exc}") from exc

    if not all_values:
        return []

    headers = all_values[0]
    try:
        status_col = headers.index("status")
    except ValueError:
        raise SheetsError("'status' column not found in sheet headers")

    result = []
    for row_idx, row in enumerate(all_values[1:], start=2):  # row 1 is header
        # Pad short rows so column access doesn't fail
        padded = row + [""] * (len(headers) - len(row))
        if padded[status_col] == status:
            row_dict = dict(zip(headers, padded))
            row_dict["_row_index"] = row_idx
            result.append(row_dict)
    return result


def append_row(sheet_id: str, row_data: dict, tab: str = "Content Queue") -> None:
    """
    Append a new row to the given tab in the canonical SHEET_COLUMNS order.
    Missing fields default to empty string.
    """
    try:
        ws = get_worksheet(sheet_id, tab)
        row = [row_data.get(col, "") for col in SHEET_COLUMNS]
        ws.append_row(row, value_input_option="USER_ENTERED")
    except SheetsError:
        raise
    except Exception as exc:
        raise SheetsError(f"Failed to append row to '{tab}': {exc}") from exc


def update_row(sheet_id: str, row_index: int, updates: dict, tab: str = "Content Queue") -> None:
    """
    Update specific cells in an existing row identified by its 1-based row index.
    `updates` is a dict mapping column name to new value.
    """
    try:
        ws = get_worksheet(sheet_id, tab)
        headers = ws.row_values(1)
        cell_updates = []
        for col_name, value in updates.items():
            try:
                col_index = headers.index(col_name) + 1  # gspread is 1-based
            except ValueError:
                raise SheetsError(f"Column '{col_name}' not found in sheet headers")
            cell_updates.append(
                gspread.Cell(row=row_index, col=col_index, value=value)
            )
        if cell_updates:
            ws.update_cells(cell_updates, value_input_option="USER_ENTERED")
    except SheetsError:
        raise
    except Exception as exc:
        raise SheetsError(f"Failed to update row {row_index} in '{tab}': {exc}") from exc


def count_rows_this_week(sheet_id: str, tab: str, iso_week: int, iso_year: int) -> int:
    """Count rows in the given tab whose created_at falls in the given ISO week."""
    try:
        rows = read_all_rows(sheet_id, tab)
    except SheetsError:
        return 0
    count = 0
    for row in rows:
        created_at = row.get("created_at", "")
        if not created_at:
            continue
        try:
            dt = datetime.datetime.fromisoformat(created_at)
            cal = dt.isocalendar()
            if cal[0] == iso_year and cal[1] == iso_week:
                count += 1
        except ValueError:
            continue
    return count


def append_log(sheet_id: str, log_entry: dict) -> None:
    """Append an audit entry to the 'Config Log' tab."""
    try:
        ws = get_worksheet(sheet_id, "Config Log")
        # Write columns in insertion order of the log_entry dict
        row = list(log_entry.values())
        ws.append_row(row, value_input_option="USER_ENTERED")
    except SheetsError:
        raise
    except Exception as exc:
        raise SheetsError(f"Failed to append to Config Log: {exc}") from exc
