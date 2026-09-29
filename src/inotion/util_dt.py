from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo


def parse_local_datetime(raw: str, tz_name: str) -> datetime:
    """Parse local wall time into an aware datetime in tz_name."""
    s = raw.strip()
    tz = ZoneInfo(tz_name)
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.strptime(s, fmt)
            return dt.replace(tzinfo=tz)
        except ValueError:
            continue
    # date-only
    try:
        d = date.fromisoformat(s)
        return datetime(d.year, d.month, d.day, 9, 0, tzinfo=tz)
    except ValueError as e:
        raise ValueError(
            f"زمان نامعتبر: {raw!r} — مثال معتبر: 2026-04-20 15:30 یا 2026-04-20"
        ) from e


def to_utc_iso(dt: datetime) -> str:
    return dt.astimezone(ZoneInfo("UTC")).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_to_utc_iso(raw: str, tz_name: str) -> str:
    """Convert local wall time or an already-aware ISO string to UTC Zulu."""
    s = (raw or "").strip()
    if not s:
        raise ValueError("زمان خالی است")
    if s.endswith("Z") or s.endswith("z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo(tz_name))
        return to_utc_iso(dt)
    except ValueError:
        return to_utc_iso(parse_local_datetime(raw, tz_name))
