from __future__ import annotations

import json

import pytest

from inotion.web import pishgam_otp


def test_url_with_query_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_PISHGAM_TOKEN_QUERY_PARAM", "apiKey")
    u = pishgam_otp._url_with_query_token("https://x.example/send", "tok+en")
    assert u.startswith("https://x.example/send?")
    assert "apiKey=" in u


def test_build_json_body_template_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_PISHGAM_BODY_TEMPLATE_JSON", '{"bad": __MOBILE__}')
    with pytest.raises(ValueError, match="BODY_TEMPLATE_JSON"):
        pishgam_otp._build_json_body("09121111111", "123456")


def test_build_json_body_template_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "INOTION_PISHGAM_BODY_TEMPLATE_JSON",
        json.dumps({"mobile": "__MOBILE__", "code": "__CODE__"}),
    )
    body = pishgam_otp._build_json_body("09121111111", "123456")
    assert body == {"mobile": "09121111111", "code": "123456"}
