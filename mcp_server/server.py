"""MCP server exposing the shared calendar to Claude (Desktop / claude.ai) or Gemini.

Transports
----------
* stdio (Claude Desktop):   python server.py
    env: BACKEND_URL, BACKEND_API_KEY (user-scoped key), USER_TIMEZONE
* Streamable HTTP (remote): MCP_TRANSPORT=http PORT=8001 python server.py
    Each user connects with their own key: https://<host>/mcp?key=<API_KEY>
    (or an `Authorization: Bearer <API_KEY>` header if the client supports it).
    The key is only forwarded to the backend, which decides who the user is.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from mcp.server.mcpserver import Context, MCPServer

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000").rstrip("/")
DEFAULT_TZ = os.getenv("USER_TIMEZONE", "Asia/Kolkata")

INSTRUCTIONS = """Shared Google Calendar for a small team.
Always call get_current_time first when the user says today/tomorrow/next week.
Times are wall-clock in the given IANA timezone (default Asia/Kolkata = IST).
To edit or cancel, first find the event with list_events (use `query`), then use its id.
If a tool returns status="conflict", tell the user whose booking overlaps and the time range,
list the suggested slots, and wait for the user to choose before booking one.
Never pass allow_conflict=true unless the user explicitly insists on double-booking."""

mcp = MCPServer(name="shared-calendar", instructions=INSTRUCTIONS)


def _api_key(ctx: Context | None) -> str:
    if ctx is not None:
        try:
            req = ctx.request_context.request
        except Exception:
            req = None
        if req is not None:
            auth = (getattr(req, "headers", {}) or {}).get("authorization", "")
            if auth.lower().startswith("bearer "):
                return auth.split(" ", 1)[1]
            qp = getattr(req, "query_params", None)
            if qp and qp.get("key"):
                return qp.get("key")
    key = os.getenv("BACKEND_API_KEY")
    if not key:
        raise RuntimeError("No API key: set BACKEND_API_KEY or connect with ?key=<your key>")
    return key


async def _call(ctx: Context | None, method: str, path: str, **kw) -> Any:
    headers = {"Authorization": f"Bearer {_api_key(ctx)}"}
    async with httpx.AsyncClient(base_url=BACKEND_URL, timeout=20) as c:
        r = await c.request(method, path, headers=headers, **kw)
    if r.status_code == 409:
        d = r.json()
        return {
            "status": "conflict",
            "message": d["message"],
            "conflicts": [
                {"title": x["title"], "booked_by": x["owner_name"], "email": x["owner_email"], "when": x["label"]}
                for x in d["conflicts"]
            ],
            "suggested_slots": [{"start": s["start"], "end": s["end"], "when": s["label"]} for s in d["suggestions"]],
            "next_step": "Ask the user which suggested slot they want, then call the same tool again with that start/end.",
        }
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail", r.text)
        except Exception:
            detail = r.text
        return {"status": "error", "http_status": r.status_code, "detail": detail}
    return r.json()


def _brief(e: dict, tz: str) -> dict:
    z = ZoneInfo(tz)
    out = {"id": e["id"], "title": e["title"], "booked_by": e["owner_name"], "owner_email": e["owner_email"]}
    if e.get("all_day"):
        out["when"] = f"all day {e['start'][:10]}"
    elif e.get("start"):
        s = datetime.fromisoformat(e["start"]).astimezone(z)
        en = datetime.fromisoformat(e["end"]).astimezone(z)
        out.update(start=s.isoformat(), end=en.isoformat(),
                   when=f"{s:%a %d %b} {s:%I:%M %p}–{en:%I:%M %p} {s.tzname()}")
    if e.get("description"):
        out["description"] = e["description"]
    return out


@mcp.tool()
async def get_current_time(timezone: str = DEFAULT_TZ) -> dict:
    """Current date/time in the user's timezone. Call before resolving 'today', 'tomorrow', etc."""
    now = datetime.now(ZoneInfo(timezone))
    return {"now": now.isoformat(), "weekday": now.strftime("%A"), "timezone": timezone}


@mcp.tool()
async def whoami(ctx: Context) -> dict:
    """Which Google account this assistant is acting as on the shared calendar."""
    return await _call(ctx, "GET", "/me")


@mcp.tool()
async def list_events(
    ctx: Context,
    date: str | None = None,
    days: int = 1,
    query: str | None = None,
    timezone: str = DEFAULT_TZ,
) -> dict:
    """List shared-calendar events.

    date: YYYY-MM-DD start day (default today). days: how many days to cover.
    query: optional text to match in title/description (e.g. "architecture review").
    """
    z = ZoneInfo(timezone)
    d0 = datetime.fromisoformat(date).replace(tzinfo=z) if date else datetime.now(z).replace(hour=0, minute=0, second=0, microsecond=0)
    d1 = d0 + timedelta(days=max(1, days))
    params = {"start": d0.isoformat(), "end": d1.isoformat(), "tz": timezone}
    if query:
        params["q"] = query
    res = await _call(ctx, "GET", "/events", params=params)
    if isinstance(res, dict):
        return res
    return {"timezone": timezone, "count": len(res), "events": [_brief(e, timezone) for e in res]}


@mcp.tool()
async def create_event(
    ctx: Context,
    title: str,
    start: str,
    end: str | None = None,
    duration_minutes: int | None = None,
    timezone: str = DEFAULT_TZ,
    description: str | None = None,
    allow_conflict: bool = False,
) -> dict:
    """Add an event to the shared calendar.

    start/end: local wall-clock 'YYYY-MM-DDTHH:MM' in `timezone` (or full ISO with offset).
    Give either end or duration_minutes (default 60).
    Returns status="conflict" with suggested_slots if the time overlaps someone's booking.
    """
    if end is None:
        s = datetime.fromisoformat(start)
        end = (s + timedelta(minutes=duration_minutes or 60)).isoformat()
    body = {"title": title, "start": start, "end": end, "timezone": timezone,
            "description": description, "allow_conflict": allow_conflict}
    res = await _call(ctx, "POST", "/events", json=body)
    if isinstance(res, dict) and res.get("id"):
        return {"status": "created", "event": _brief(res, timezone)}
    return res


@mcp.tool()
async def update_event(
    ctx: Context,
    event_id: str,
    title: str | None = None,
    start: str | None = None,
    end: str | None = None,
    timezone: str = DEFAULT_TZ,
    description: str | None = None,
    allow_conflict: bool = False,
) -> dict:
    """Edit / reschedule an event (find its id with list_events first).

    If only `start` is given the event keeps its current duration.
    Returns status="conflict" with suggested_slots on overlap.
    """
    body: dict[str, Any] = {"timezone": timezone, "allow_conflict": allow_conflict}
    for k, v in {"title": title, "start": start, "end": end, "description": description}.items():
        if v is not None:
            body[k] = v
    res = await _call(ctx, "PATCH", f"/events/{event_id}", json=body)
    if isinstance(res, dict) and res.get("id"):
        return {"status": "updated", "event": _brief(res, timezone)}
    return res


@mcp.tool()
async def delete_event(ctx: Context, event_id: str) -> dict:
    """Remove/cancel an event by id (find it with list_events first)."""
    return await _call(ctx, "DELETE", f"/events/{event_id}")


@mcp.tool()
async def find_free_slots(ctx: Context, date: str, duration_minutes: int = 60, timezone: str = DEFAULT_TZ) -> dict:
    """Free slots on a day (YYYY-MM-DD) within working hours, for a meeting of the given length."""
    return await _call(ctx, "GET", "/availability",
                       params={"day": date, "duration_minutes": duration_minutes, "tz": timezone})


if __name__ == "__main__":
    if os.getenv("MCP_TRANSPORT", "stdio") == "http":
        import uvicorn

        app = mcp.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")
        uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8001")))
    else:
        mcp.run("stdio")
