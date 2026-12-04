"""Thin wrapper over the Google Calendar v3 API.

The backend talks to the shared calendar as User A (the calendar owner) using
an OAuth 2.0 refresh token (GOOGLE_REFRESH_TOKEN) from the project's OAuth
client. Access tokens are refreshed automatically. The acting *user* (A or B)
comes from Google Sign-In (web) or user-scoped API keys (AI) and is written
into each event's private extendedProperties.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol

from .config import get_settings

SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.readonly",
]


class CalendarClient(Protocol):
    def list(self, time_min: datetime, time_max: datetime, q: str | None = None) -> list[dict]: ...
    def get(self, event_id: str) -> dict: ...
    def insert(self, body: dict) -> dict: ...
    def patch(self, event_id: str, body: dict) -> dict: ...
    def delete(self, event_id: str) -> None: ...


class GoogleCalendarClient:
    def __init__(self, calendar_id: str, client_id: str, client_secret: str, refresh_token: str):
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds = Credentials(
            token=None,  # fetched/refreshed automatically from the refresh token
            refresh_token=refresh_token,
            client_id=client_id,
            client_secret=client_secret,
            token_uri="https://oauth2.googleapis.com/token",
            scopes=SCOPES,
        )
        self._creds = creds
        self._svc = build("calendar", "v3", credentials=creds, cache_discovery=False)
        self._cal = calendar_id

    def _run(self, request):
        """httplib2 connections are not thread-safe and go stale when a
        serverless instance is frozen (ssl 'record layer failure'), so every
        call gets its own authorized connection, as Google recommends."""
        import google_auth_httplib2
        import httplib2

        http = google_auth_httplib2.AuthorizedHttp(self._creds, http=httplib2.Http(timeout=20))
        return request.execute(http=http, num_retries=2)

    def list(self, time_min: datetime, time_max: datetime, q: str | None = None) -> list[dict]:
        items: list[dict] = []
        token = None
        while True:
            kw: dict[str, Any] = dict(
                calendarId=self._cal,
                timeMin=time_min.isoformat(),
                timeMax=time_max.isoformat(),
                singleEvents=True,  # expand recurring events into instances
                orderBy="startTime",
                maxResults=250,
                pageToken=token,
            )
            if q:
                kw["q"] = q
            resp = self._run(self._svc.events().list(**kw))
            items.extend(resp.get("items", []))
            token = resp.get("nextPageToken")
            if not token:
                return items

    def get(self, event_id: str) -> dict:
        return self._run(self._svc.events().get(calendarId=self._cal, eventId=event_id))

    def insert(self, body: dict) -> dict:
        return self._run(self._svc.events().insert(calendarId=self._cal, body=body))

    def patch(self, event_id: str, body: dict) -> dict:
        return self._run(self._svc.events().patch(calendarId=self._cal, eventId=event_id, body=body))

    def delete(self, event_id: str) -> None:
        self._run(self._svc.events().delete(calendarId=self._cal, eventId=event_id))


class InMemoryCalendar:
    """Local dev / test stand-in for Google Calendar (USE_FAKE_CALENDAR=1)."""

    def __init__(self):
        import itertools

        self.events: dict[str, dict] = {}
        self._ids = itertools.count(1)

    @staticmethod
    def _dt(part: dict) -> datetime:
        return datetime.fromisoformat(part["dateTime"])

    def list(self, time_min, time_max, q=None):
        out = []
        for e in self.events.values():
            if "dateTime" not in e["start"]:
                continue
            if self._dt(e["start"]) < time_max and self._dt(e["end"]) > time_min:
                text = (e.get("summary") or "") + " " + (e.get("description") or "")
                if q and q.lower() not in text.lower():
                    continue
                out.append(e)
        return sorted(out, key=lambda e: self._dt(e["start"]))

    def get(self, event_id):
        from fastapi import HTTPException

        if event_id not in self.events:
            raise HTTPException(404, "Event not found")
        return self.events[event_id]

    def insert(self, body):
        eid = f"ev{next(self._ids)}"
        ev = {"id": eid, "status": "confirmed", "creator": {"email": "service-account@local"},
              "updated": datetime.now().isoformat(), **body}
        self.events[eid] = ev
        return ev

    def patch(self, event_id, body):
        self.get(event_id).update(body)
        return self.events[event_id]

    def delete(self, event_id):
        self.get(event_id)
        del self.events[event_id]


_client: CalendarClient | None = None


def get_calendar() -> CalendarClient:
    global _client
    if _client is None:
        import os

        s = get_settings()
        if os.getenv("USE_FAKE_CALENDAR") == "1":
            _client = InMemoryCalendar()
            return _client
        if not (s.google_client_id and s.google_client_secret and s.google_refresh_token and s.calendar_id):
            raise RuntimeError(
                "Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN and GOOGLE_CALENDAR_ID"
            )
        _client = GoogleCalendarClient(
            s.calendar_id, s.google_client_id, s.google_client_secret, s.google_refresh_token
        )
    return _client


def set_calendar(client: CalendarClient) -> None:
    """Used by tests to inject a fake."""
    global _client
    _client = client
