"""Tests for the Pishgam Rayan OTP integration (API v2.2)."""
from __future__ import annotations

import pytest

from inotion.web import pishgam_otp


def test_to_pishgam_number_09_format() -> None:
    assert pishgam_otp._to_pishgam_number("09121234567") == "989121234567"


def test_to_pishgam_number_already_98_format() -> None:
    assert pishgam_otp._to_pishgam_number("989121234567") == "989121234567"


def test_to_pishgam_number_with_extra_chars() -> None:
    assert pishgam_otp._to_pishgam_number("0912-123-4567") == "989121234567"


def test_send_otp_missing_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INOTION_PISHGAM_TOKEN", raising=False)
    monkeypatch.delenv("INOTION_PISHGAM_OTP_ID", raising=False)
    monkeypatch.delenv("INOTION_PISHGAM_SENDER_NUMBER", raising=False)
    ok, detail = pishgam_otp.send_otp_sms(mobile="09121234567", code="123456")
    assert not ok
    assert "INOTION_PISHGAM_TOKEN" in detail


def test_send_otp_missing_otp_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_PISHGAM_TOKEN", "test-token")
    monkeypatch.delenv("INOTION_PISHGAM_OTP_ID", raising=False)
    monkeypatch.delenv("INOTION_PISHGAM_SENDER_NUMBER", raising=False)
    ok, detail = pishgam_otp.send_otp_sms(mobile="09121234567", code="123456")
    assert not ok
    assert "INOTION_PISHGAM_OTP_ID" in detail


def test_send_otp_missing_sender(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INOTION_PISHGAM_TOKEN", "test-token")
    monkeypatch.setenv("INOTION_PISHGAM_OTP_ID", "100481")
    monkeypatch.delenv("INOTION_PISHGAM_SENDER_NUMBER", raising=False)
    ok, detail = pishgam_otp.send_otp_sms(mobile="09121234567", code="123456")
    assert not ok
    assert "INOTION_PISHGAM_SENDER_NUMBER" in detail
