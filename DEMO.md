# Demo script (3–5 min, split screen)

**Layout:** Left half: Claude Desktop (voice). Top-right: calendar.google.com (User A, "Team Shared" only). Bottom-right: https://shared-calendar-frontend.vercel.app.
**Prep (off camera):** pick a clean day (below: **Tue 8 Dec**); Claude Desktop starts as **User A**; web app signed in as **User B** (incognito); delete leftovers; zoom both calendars to that week.

| Time | Screen | Say / do | Viewer sees |
|---|---|---|---|
| 0:00–0:20 | All | "Shared Google Calendar for two users: web app, Google Calendar and Claude through MCP all use one FastAPI backend that detects conflicts." | Three panes |
| 0:20–0:50 | Left (A) | 🎤 "Schedule a one-hour architecture review on Tuesday at 2:30 PM." | Claude calls `get_current_time` → `create_event` → "Booked". Event appears top-right, then bottom-right within ~5 s with owner A's colour |
| 0:50–1:15 | Left (A) | 🎤 "Rename it to Architecture review with the platform team." | `list_events` → `update_event`; title changes in both calendars |
| 1:15–1:30 | — | Swap config to User B (`cp …userB.json …`, ⌘Q, reopen). Or cut. | — |
| 1:30–2:20 | Left (B) | 🎤 "Book a design sync Tuesday from 2 to 3 PM." | Claude: *overlaps with User A's booking "Architecture review" 2:30–3:30 PM IST*; offers 1:00, 1:30, 3:30 PM. 🎤 "Take the first one." → booked 1–2 PM; appears in both calendars as User B |
| 2:20–2:45 | Left (B) | 🎤 "Move my design sync to 4:30." | Moves to 4:30–5:30 (duration kept) everywhere |
| 2:45–3:30 | Bottom-right (B) | Click Tue 3:00 PM, create "1:1 prep" 3:00–3:30 | Yellow conflict banner: owner = User A, clickable suggestions → click one → created |
| 3:30–3:50 | Bottom-right (B) | Drag "1:1 prep" onto A's review | Rejected, reverts, banner with suggestions |
| 3:50–4:15 | Left (B) | 🎤 "Cancel the design sync on Tuesday." | Disappears in both calendars |
| 4:15–4:35 | Top-right (A) | Drag A's review 30 min later directly in Google Calendar | Web app updates on its own within 5 s |
| 4:35–4:50 | All | "Owner attribution, cross-timezone conflict checks, suggested slots, audit logs in MongoDB, 48 automated tests." | — |

**Fallbacks:** if voice transcription garbles something, type it; if Claude asks to confirm, answer "yes". If the web app shows an error, it now prints the HTTP status — retry once.
