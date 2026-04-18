from __future__ import annotations

import secrets
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from inotion.calendar_google import build_web_flow
from inotion.paths import client_secret_path
from inotion.repository import Repository
from inotion.web import settings_web

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _base_url(request: Request) -> str:
    pub = settings_web.public_base_url()
    if pub:
        return pub
    return str(request.base_url).rstrip("/")


@router.get("/me")
def auth_me(request: Request) -> dict[str, Any]:
    if not settings_web.auth_enabled():
        return {"auth": False, "email": None}
    email = request.session.get("email")
    if not email:
        return {"auth": True, "logged_in": False}
    r = Repository()
    try:
        u = r.get_user_by_email(email)
    finally:
        r.close()
    return {
        "auth": True,
        "logged_in": True,
        "email": email,
        "name": u.get("name") if u else None,
        "picture": u.get("picture") if u else None,
        "has_calendar": bool(u and u.get("calendar_credentials_json")),
    }


@router.get("/google")
def google_start(request: Request) -> RedirectResponse:
    if not settings_web.auth_enabled():
        raise HTTPException(status_code=503, detail="auth disabled")
    redir = settings_web.google_redirect_uri()
    if not redir:
        raise HTTPException(status_code=500, detail="INOTION_GOOGLE_REDIRECT_URI not set")
    secret = client_secret_path()
    if not secret.is_file():
        raise HTTPException(status_code=500, detail="client_secret.json missing")
    state = secrets.token_urlsafe(32)
    request.session["oauth_state"] = state
    flow = build_web_flow(
        client_secret=secret,
        redirect_uri=redir,
        scopes=settings_web.oauth_scopes(),
    )
    url, _ = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
        state=state,
    )
    return RedirectResponse(url)


@router.get("/callback")
def google_callback(request: Request, code: str | None = None, state: str | None = None) -> RedirectResponse:
    if not settings_web.auth_enabled():
        raise HTTPException(status_code=503, detail="auth disabled")
    if not code or not state:
        raise HTTPException(status_code=400, detail="missing code or state")
    if state != request.session.get("oauth_state"):
        raise HTTPException(status_code=400, detail="invalid oauth state")
    request.session.pop("oauth_state", None)

    redir = settings_web.google_redirect_uri()
    if not redir:
        raise HTTPException(status_code=500, detail="INOTION_GOOGLE_REDIRECT_URI not set")
    secret = client_secret_path()
    flow = build_web_flow(
        client_secret=secret,
        redirect_uri=redir,
        scopes=settings_web.oauth_scopes(),
    )
    base = _base_url(request)
    auth_response = f"{base}/api/auth/callback?{request.url.query}"
    flow.fetch_token(authorization_response=auth_response)
    creds = flow.credentials
    token = creds.token
    if not token:
        raise HTTPException(status_code=400, detail="no access token")
    prof = httpx.get(
        "https://www.googleapis.com/oauth2/v2/userinfo",
        headers={"Authorization": f"Bearer {token}"},
        timeout=30.0,
    )
    prof.raise_for_status()
    info = prof.json()
    email = (info.get("email") or "").strip().lower()
    if not email:
        raise HTTPException(status_code=400, detail="no email from Google")
    allow = settings_web.allowed_emails()
    if allow is not None and email not in allow:
        raise HTTPException(status_code=403, detail="email not allowed")

    sub = str(info.get("id") or info.get("sub") or email)
    name = info.get("name")
    picture = info.get("picture")
    cal_json = creds.to_json()

    r = Repository()
    try:
        r.upsert_user_google(
            google_sub=sub,
            email=email,
            name=name,
            picture=picture,
            calendar_credentials_json=cal_json,
        )
    finally:
        r.close()

    request.session["email"] = email
    return RedirectResponse(f"{base}/")


@router.post("/logout")
def logout(request: Request) -> dict[str, bool]:
    request.session.clear()
    return {"ok": True}


@router.get("/logout")
def logout_get(request: Request) -> RedirectResponse:
    request.session.clear()
    base = _base_url(request)
    return RedirectResponse(f"{base}/")
