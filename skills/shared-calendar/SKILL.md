---
name: shared-calendar
description: Add, edit, reschedule, cancel and look up events on the team's shared Google Calendar via the shared-calendar MCP server, including handling booking conflicts with suggested alternative slots. Use whenever the user talks about scheduling, meetings, bookings, "my calendar", moving or cancelling an event.
---

# Shared calendar scheduling

You manage a Google Calendar shared by several people through the `shared-calendar` MCP tools.
Every action is attributed to the signed-in user (check with `whoami` if unsure).
Voice input is common, so requests may be short, informal or have small transcription errors
("design sink" = "design sync").

## Tools
| Tool | Use for |
|---|---|
| `get_current_time` | Resolve "today", "tomorrow", "next Monday". Call it first for any relative date. |
| `list_events(date, days, query)` | Find events, and get the `id` needed to edit/delete. |
| `create_event(title, start, end \| duration_minutes, timezone)` | Add an event. |
| `update_event(event_id, start?, end?, title?, …)` | Edit / reschedule. Only `start` → keeps duration. |
| `delete_event(event_id)` | Cancel / remove. |
| `find_free_slots(date, duration_minutes)` | "When are we free tomorrow?" |

## Rules
1. **Times**: pass wall-clock `YYYY-MM-DDTHH:MM` plus an IANA `timezone`. "IST" → `Asia/Kolkata`,
   "UTC"/"GMT" → `UTC`, "PST" → `America/Los_Angeles`, "EST" → `America/New_York`.
   Default to `Asia/Kolkata` when the user gives no zone. Default duration is 60 minutes.
2. **Edit / remove**: never guess an id. Call `list_events` with a `query` from the user's words
   (and the date if given). If exactly one match → act. If several → ask which one (show time + owner).
   If none → widen the search (more days, shorter query) once, then tell the user.
3. **Removing someone else's event**: allowed (shared calendar), but say whose event it was in the reply.
4. **Conflicts** — when a tool returns `status: "conflict"`:
   - Say who holds the slot and when, e.g. *"That overlaps with User A's 'Architecture review' from 2:30 PM to 3:30 PM IST."*
   - List the `suggested_slots` as a short numbered list.
   - **Stop and wait** for the user to pick. Do not book automatically.
   - When they pick ("the second one", "3:30 works"), call the **same** tool again with that slot's `start` and `end`.
   - Only use `allow_conflict: true` if the user explicitly says to double-book.
5. **Confirm briefly** after success: title, day, time range with timezone. One sentence.
6. Back-to-back meetings (14:00–15:00 then 15:00–16:00) are fine and are not conflicts.

## Examples
- "Schedule a 1-hour design sync tomorrow at 3 PM IST" → `get_current_time` → `create_event(title="Design sync", start="<tomorrow>T15:00", duration_minutes=60, timezone="Asia/Kolkata")`.
- "Move my architecture review to 4:30 PM today" → `list_events(date=<today>, query="architecture review")` → `update_event(event_id, start="<today>T16:30")`.
- "Cancel the design sync tomorrow at 3 PM" → `list_events(date=<tomorrow>, query="design sync")` → pick the 15:00 one → `delete_event(event_id)`.
