from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow, InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from inotion.paths import client_secret_path, google_token_path

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]


def _load_credentials(token_file: Path, client_secret: Path) -> Credentials | None:
    if not token_file.is_file():
        return None
    return Credentials.from_authorized_user_file(str(token_file), SCOPES)


def _save_credentials(creds: Credentials, token_file: Path) -> None:
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(creds.to_json(), encoding="utf-8")


def connect_calendar(*, client_secret: Path | None = None, token_file: Path | None = None) -> Credentials:
    csecret = client_secret or client_secret_path()
    token = token_file or google_token_path()
    if not csecret.is_file():
        raise FileNotFoundError(
            f"فایل OAuth پیدا نشد: {csecret}\n"
            "از Google Cloud یک OAuth Client نوع Desktop بساز و JSON را اینجا بگذار "
            "یا مسیر را با INOTION_GOOGLE_CLIENT_SECRET بده."
        )

    creds = _load_credentials(token, csecret)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        _save_credentials(creds, token)
        return creds
    if creds and creds.valid:
        return creds

    flow = InstalledAppFlow.from_client_secrets_file(str(csecret), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")
    _save_credentials(creds, token)
    return creds


def credentials_from_json(json_str: str) -> Credentials:
    """Restore OAuth credentials from JSON (e.g. stored per user after web login)."""
    info = json.loads(json_str)
    return Credentials.from_authorized_user_info(info)


def refresh_credentials_if_needed(creds: Credentials) -> Credentials:
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    return creds


def get_calendar_service(creds: Credentials):
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


def get_calendar_service_from_token_json(json_str: str) -> tuple[Any, Credentials]:
    creds = refresh_credentials_if_needed(credentials_from_json(json_str))
    return get_calendar_service(creds), creds


def create_event(
    service,
    *,
    summary: str,
    start: datetime,
    end: datetime,
    description: str | None = None,
    timezone: str,
    attendees: list[str] | None = None,
    reminders_minutes_before: list[int] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "summary": summary,
        "description": description or "",
        "start": {"dateTime": start.isoformat(), "timeZone": timezone},
        "end": {"dateTime": end.isoformat(), "timeZone": timezone},
    }
    if attendees:
        body["attendees"] = [{"email": e.strip()} for e in attendees if e.strip()]

    mins = reminders_minutes_before if reminders_minutes_before is not None else [60]
    overrides: list[dict[str, Any]] = []
    for m in mins:
        overrides.append({"method": "popup", "minutes": int(m)})
        overrides.append({"method": "email", "minutes": int(m)})
    body["reminders"] = {"useDefault": False, "overrides": overrides}

    try:
        created = (
            service.events()
            .insert(calendarId="primary", body=body, sendUpdates="none")
            .execute()
        )
        return created
    except HttpError as e:
        raise RuntimeError(f"Google Calendar API error: {e}") from e


def revoke_local_token(token_file: Path | None = None) -> bool:
    token = token_file or google_token_path()
    if token.is_file():
        token.unlink()
        return True
    return False


def load_client_config_dict(secret_path: Path) -> dict[str, Any]:
    raw = json.loads(secret_path.read_text(encoding="utf-8"))
    if "web" in raw:
        return raw
    if "installed" in raw:
        i = raw["installed"]
        return {
            "web": {
                "client_id": i["client_id"],
                "client_secret": i["client_secret"],
                "auth_uri": i.get("auth_uri", "https://accounts.google.com/o/oauth2/auth"),
                "token_uri": i.get("token_uri", "https://oauth2.googleapis.com/token"),
            }
        }
    raise ValueError("client_secret.json must contain 'web' or 'installed'")


def build_web_flow(
    *,
    client_secret: Path,
    redirect_uri: str,
    scopes: list[str],
) -> Flow:
    cfg = load_client_config_dict(client_secret)
    return Flow.from_client_config(
        cfg,
        scopes=scopes,
        redirect_uri=redirect_uri,
    )
