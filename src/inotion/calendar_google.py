from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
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


def get_calendar_service(creds: Credentials):
    return build("calendar", "v3", credentials=creds, cache_discovery=False)


def create_event(
    service,
    *,
    summary: str,
    start: datetime,
    end: datetime,
    description: str | None = None,
    timezone: str,
    attendees: list[str] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "summary": summary,
        "description": description or "",
        "start": {"dateTime": start.isoformat(), "timeZone": timezone},
        "end": {"dateTime": end.isoformat(), "timeZone": timezone},
    }
    if attendees:
        body["attendees"] = [{"email": e.strip()} for e in attendees if e.strip()]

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
