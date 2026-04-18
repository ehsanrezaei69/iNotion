from zoneinfo import ZoneInfo

from inotion.util_dt import parse_local_datetime, to_utc_iso


def test_parse_local_datetime_full() -> None:
    dt = parse_local_datetime("2026-04-20 15:30", "Asia/Tehran")
    assert dt.tzinfo == ZoneInfo("Asia/Tehran")
    assert dt.hour == 15


def test_parse_date_only_defaults_morning() -> None:
    dt = parse_local_datetime("2026-04-20", "Asia/Tehran")
    assert dt.hour == 9


def test_to_utc_iso_roundtrip_shape() -> None:
    dt = parse_local_datetime("2026-01-01 12:00", "UTC")
    s = to_utc_iso(dt)
    assert s.endswith("Z")
