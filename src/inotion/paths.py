from __future__ import annotations

import os
from pathlib import Path

from platformdirs import user_config_dir, user_data_dir

APP_NAME = "iNotion"


def data_dir() -> Path:
    base = Path(user_data_dir(APP_NAME, appauthor=False))
    base.mkdir(parents=True, exist_ok=True)
    return base


def config_dir() -> Path:
    base = Path(user_config_dir(APP_NAME, appauthor=False))
    base.mkdir(parents=True, exist_ok=True)
    return base


def db_path() -> Path:
    override = os.environ.get("INOTION_DB")
    if override:
        p = Path(override).expanduser()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    return data_dir() / "inotion.db"


def legacy_attachments_dir() -> Path:
    """مسیر قدیمی پیوست‌ها (داخل کانتینر روی volume نیست و با rebuild پاک می‌شود)."""
    return data_dir() / "attachments"


def attachments_dir() -> Path:
    """INOTION_ATTACHMENTS_DIR، وگرنه کنار INOTION_DB (روی volume)، وگرنه مسیر قدیمی."""
    env = os.environ.get("INOTION_ATTACHMENTS_DIR", "").strip()
    if env:
        p = Path(env).expanduser()
    else:
        db = os.environ.get("INOTION_DB", "").strip()
        p = Path(db).expanduser().parent / "attachments" if db else legacy_attachments_dir()
    p.mkdir(parents=True, exist_ok=True)
    return p


def default_timezone() -> str:
    return os.environ.get("INOTION_TZ", "Asia/Tehran")


def client_secret_path() -> Path:
    env = os.environ.get("INOTION_GOOGLE_CLIENT_SECRET")
    if env:
        return Path(env).expanduser()
    return config_dir() / "client_secret.json"


def google_token_path() -> Path:
    return config_dir() / "google_token.json"
