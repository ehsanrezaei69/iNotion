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
