"""Sanity-check the Google OAuth setup without printing any secret.

Usage (from backend/):  .venv/bin/python scripts/check_google.py

Loads backend/.env, validates the shape of GOOGLE_CLIENT_ID / SECRET /
REFRESH_TOKEN, refreshes an access token, and lists the calendars User A can
see (names + access role only). Exits non-zero with a hint on failure.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ENV = Path(__file__).resolve().parents[1] / ".env"
KEYS = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN", "GOOGLE_CALENDAR_ID")


def fail(msg: str) -> None:
    print(f"FAIL: {msg}")
    sys.exit(1)


def main() -> None:
    shadowed = [k for k in KEYS if k in os.environ]
    if shadowed:
        print(f"WARN: shell env vars override .env: {shadowed} (run `unset {' '.join(shadowed)}`)")
    load_dotenv(ENV)
    v = {k: (os.getenv(k) or "") for k in KEYS}

    for k, val in v.items():
        if not val:
            fail(f"{k} is empty")
        if val != val.strip() or val[:1] in "\"'":
            fail(f"{k} has surrounding whitespace or quotes")
    if not v["GOOGLE_CLIENT_ID"].endswith(".apps.googleusercontent.com"):
        fail("GOOGLE_CLIENT_ID should end with .apps.googleusercontent.com")
    if not v["GOOGLE_CLIENT_SECRET"].startswith("GOCSPX-"):
        print("WARN: GOOGLE_CLIENT_SECRET usually starts with GOCSPX-")
    if v["GOOGLE_REFRESH_TOKEN"].startswith("ya29."):
        fail("GOOGLE_REFRESH_TOKEN is an ACCESS token (ya29.*). Copy the *refresh* token (starts with 1//).")
    if not v["GOOGLE_REFRESH_TOKEN"].startswith("1//"):
        print("WARN: refresh tokens normally start with 1//")
    print(f"OK: env shape (client id len={len(v['GOOGLE_CLIENT_ID'])}, refresh token len={len(v['GOOGLE_REFRESH_TOKEN'])})")

    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError

    creds = Credentials(
        token=None,
        refresh_token=v["GOOGLE_REFRESH_TOKEN"],
        client_id=v["GOOGLE_CLIENT_ID"],
        client_secret=v["GOOGLE_CLIENT_SECRET"],
        token_uri="https://oauth2.googleapis.com/token",
    )
    try:
        creds.refresh(Request())
    except RefreshError as e:
        code = (e.args[1] or {}).get("error") if len(e.args) > 1 and isinstance(e.args[1], dict) else str(e.args[0])
        hints = {
            "invalid_client": "client ID/secret wrong or client deleted -> recopy from GCP Credentials.",
            "unauthorized_client": "token was issued to a different client -> in OAuth Playground tick "
                                   "'Use your own OAuth credentials' with THIS client, then re-authorize.",
            "invalid_grant": "token revoked/expired (Testing-mode tokens expire after 7 days) -> regenerate.",
        }
        fail(f"token refresh: {code}. {hints.get(code, '')}")
    print(f"OK: access token refreshed, scopes={sorted(creds.granted_scopes or [])}")

    svc = build("calendar", "v3", credentials=creds, cache_discovery=False)
    try:
        cals = svc.calendarList().list().execute().get("items", [])
    except HttpError as e:
        fail(f"calendarList: HTTP {e.status_code} {e.reason} (is calendar.readonly scope granted?)")
    print("Calendars visible to User A:")
    target = None
    for c in cals:
        mark = "  <- GOOGLE_CALENDAR_ID" if c["id"] == v["GOOGLE_CALENDAR_ID"] else ""
        target = target or (c if mark else None)
        print(f"  - {c.get('summary')} [{c.get('accessRole')}]{mark}")
    if not target:
        fail("GOOGLE_CALENDAR_ID is not in User A's calendar list")
    if target.get("accessRole") not in ("owner", "writer"):
        fail("User A cannot write to the shared calendar")
    print("ALL GOOD")


if __name__ == "__main__":
    main()
