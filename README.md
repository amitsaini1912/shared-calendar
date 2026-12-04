# Shared Team Calendar — Multi-user Google Calendar with Conflict Detection + Claude MCP

Three connected parts:

| Part | Stack | Path |
|---|---|---|
| Backend API + conflict engine | FastAPI, Google Calendar API v3, MongoDB Atlas | `backend/` |
| Web app (no AI chatbot) | Next.js 14, NextAuth (Google Sign-In), FullCalendar, Vercel | `frontend/` |
| AI integration | MCP server (Python `mcp` SDK, stdio + Streamable HTTP) + `SKILL.md` for Claude Desktop / claude.ai | `mcp_server/`, `skills/shared-calendar/` |

```
 Claude Desktop / claude.ai (voice)          Browser (User A / User B)
        │  MCP tools                                │ Google Sign-In (NextAuth)
        ▼                                           ▼
 mcp_server  ──Bearer <user API key>──►  FastAPI backend  ◄──Bearer <service key> + X-User-Email── Next.js API routes (Vercel)
                                            │      │
                          Google Calendar API      MongoDB Atlas
                          (shared calendar)        (event metadata, conflict logs, audit log)
```

## Live URLs
- Frontend: `https://<your-frontend>.vercel.app`
- Backend: `https://<your-backend>.vercel.app` (health: `/health`, docs: `/docs`)
- MCP (remote, optional): `https://<your-mcp-host>/mcp?key=<user key>`

## Design decisions
- **Calendar access**: the backend writes to the shared calendar as **User A (calendar owner) via OAuth 2.0** — the project's OAuth client + User A's refresh token (env var). Access tokens refresh automatically. (A service account was the first plan, but Google's default org policy `iam.disableServiceAccountKeyCreation` blocks key downloads, so OAuth is used instead — no key files at all.)
- **Identity / attribution**: web users sign in with Google OAuth (NextAuth); AI users use a **user-scoped API key** (one per Google account). The owner is stored on the Google event (`extendedProperties.private.owner_email`) and in MongoDB. Events created directly in calendar.google.com are attributed to their Google `creator`.
- **Conflict rule**: half-open intervals `[start, end)` compared as UTC instants → `14:00–15:00` and `15:00–16:00` do **not** conflict; `10:00 IST` vs `04:30 UTC` **do**. Cancelled, all-day and "Free" (transparent) events don't block time.
- **Suggestions**: same local day (requester's timezone), working hours `WORK_START–WORK_END` (default 09:00–18:00), 30-minute grid, never in the past, nearest to the requested time first (ties → later slot). If fewer than 2 fit, the next day is added.
- **Live sync**: frontend polls every 5 s (only while the tab is visible) + refetch on focus + manual Refresh button.
- **No AI in the frontend.** All natural-language/voice actions happen in Claude via MCP.

## API
| Method | Path | Notes |
|---|---|---|
| GET | `/events?start&end&q&tz` | list (recurring events expanded) |
| POST | `/events` | `{title,start,end,timezone,description}`; naive times are read in `timezone`. **409** on conflict |
| PATCH | `/events/{id}` | partial; only `start` → keeps duration. **409** on conflict |
| DELETE | `/events/{id}` | |
| GET | `/availability?day&duration_minutes&tz` | free slots |
| GET | `/me`, `/health`, `/conflicts/logs` | |

409 body:
```json
{"error":"conflict","message":"That time slot overlaps with User A's booking \"Architecture review\" (Mon 7 Dec, 2:30 PM – 3:30 PM IST).",
 "conflicts":[{"owner_name":"User A","owner_email":"a@gmail.com","title":"Architecture review","start":"…","end":"…","label":"…"}],
 "suggestions":[{"start":"2026-12-07T13:00:00+05:30","end":"2026-12-07T14:00:00+05:30","label":"Mon 7 Dec, 1:00 PM – 2:00 PM IST"}, …]}
```

---

## Setup (≈ 30 min)

### 1. Google Cloud (free, no billing)
1. console.cloud.google.com → **New project**.
2. **APIs & Services → Library** → enable **Google Calendar API**.
3. **OAuth consent screen** → External → app name, support email → scopes `openid`, `email`, `profile`, `.../auth/calendar.events`, `.../auth/calendar.readonly` → **Test users: add User A and User B**.
4. **Credentials → Create credentials → OAuth client ID → Web application**
   - Authorized JavaScript origins: `http://localhost:3000`, `https://<your-frontend>.vercel.app`
   - Redirect URIs: `http://localhost:3000/api/auth/callback/google`, `https://<your-frontend>.vercel.app/api/auth/callback/google`
   - Copy **Client ID / Secret** → frontend env.
5. Add `https://developers.google.com/oauthplayground` as an extra redirect URI on the same client.
6. **Refresh token**: open developers.google.com/oauthplayground → ⚙️ → *Use your own OAuth credentials* (paste Client ID/Secret) → scopes `https://www.googleapis.com/auth/calendar.events https://www.googleapis.com/auth/calendar.readonly` → **Authorize APIs** as User A → **Exchange authorization code for tokens** → copy the refresh token → `GOOGLE_REFRESH_TOKEN`.

### 2. Shared calendar (2 Google accounts)
1. As **User A** on calendar.google.com → *Other calendars → + → Create new calendar* ("Team Shared").
2. Settings of that calendar → **Share with specific people**:
   - User B → *Make changes and see all event details*
3. Same page → **Integrate calendar → Calendar ID** → backend `GOOGLE_CALENDAR_ID`.
4. As **User B**: open the share email/link so the calendar appears in their list.

### 3. MongoDB Atlas (free M0)
Create cluster → Database user → Network access `0.0.0.0/0` → copy the `mongodb+srv://…` URI.

### 4. Backend
```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env        # fill in GOOGLE_CLIENT_ID / SECRET / REFRESH_TOKEN, keys, emails
pytest -v                   # 36 tests
uvicorn app.main:app --reload   # http://localhost:8000/docs
```
Offline dev without Google: `USE_FAKE_CALENDAR=1 uvicorn app.main:app`.

Generate secrets: `python -c "import secrets;print(secrets.token_urlsafe(32))"` (for `FRONTEND_SERVICE_KEY` and each API key).

**Deploy (Vercel, always-HTTPS, ~no cold-start issues):**
```bash
cd backend && npx vercel --prod      # set the same env vars in Vercel → Settings → Environment Variables
```
(Alternative: Railway / Cloud Run with the included `Dockerfile` / `Procfile`.)

### 5. Frontend
```bash
cd frontend
npm install
cp .env.example .env.local   # GOOGLE_CLIENT_ID/SECRET, NEXTAUTH_SECRET, BACKEND_URL, FRONTEND_SERVICE_KEY, ALLOWED_EMAILS
npm run dev                  # http://localhost:3000
npx vercel --prod            # add the same env vars on Vercel; set NEXTAUTH_URL to the Vercel URL
```

### 6. Connect Claude (MCP + Skill)
**Option 1 — Claude Desktop (local stdio, recommended for the demo)**
```bash
cd mcp_server && python -m venv .venv && .venv/bin/pip install -r requirements.txt
```
Edit Claude Desktop config (`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS, `%APPDATA%\Claude\claude_desktop_config.json` on Windows) using `mcp_server/claude_desktop_config.example.json`. Use **User A's API key** on User A's machine/profile and **User B's key** for User B. Restart Claude Desktop → the 🔨 tools icon shows `shared-calendar`.

**Option 2 — claude.ai remote connector**
Deploy `mcp_server/` (Dockerfile; Railway/Cloud Run/Render paid) with `BACKEND_URL` set, then in claude.ai → Settings → Connectors → *Add custom connector* → URL `https://<mcp-host>/mcp?key=<that user's API key>`.

**Skill**: zip `skills/shared-calendar/` and upload in Claude → Settings → Capabilities → Skills (or paste `SKILL.md` into a Project's instructions).

**Voice**: macOS Dictation (press 🎤 / Fn Fn) or Windows Voice Typing (Win + H) inside the Claude chat box, or Claude's own voice input.

### Reviewer access
- Add the reviewer's Gmail to `ALLOWED_EMAILS` **and** as an OAuth test user → they can sign in to the Vercel app.
- Or view the calendar read-only: calendar settings → *Make available to public* (see only free/busy or all details) and share the embed link.
- No passwords are shared; multi-user behaviour is shown in the video.

## Security
- No secrets in Git (`.env*` ignored; all keys via env vars).
- The service key is used only server-side by Next.js API routes; the browser never sees it.
- API keys are user-scoped and compared in constant time; web users are limited to `ALLOWED_EMAILS` both at sign-in and in the backend.
- Every create/update/delete is written to the `audit_log` collection; every rejected booking to `conflict_logs`.

## Tests
```bash
cd backend && pytest -v
```
36 tests: overlap semantics (back-to-back, containment, 1-minute overlap), cross-timezone and DST, slot suggestion (working hours, past slots, nearest-first, full day), and API-level flows with an in-memory Google Calendar fake (attribution, cross-user 409, booking a suggestion, edit keeps duration, edit excludes itself, delete, search, availability, validation, auth).

## Demo script (3–5 min, split screen)
1. Left: Claude Desktop as **User A** → 🎤 "Schedule a 1-hour architecture review tomorrow at 2:30 PM IST." → appears top-right (Google Calendar) and bottom-right (Vercel) within ~5 s.
2. Switch to **User B** (second Claude profile / browser) → 🎤 "Book a design sync tomorrow from 2 to 3 PM IST." → Claude: overlaps User A's review, lists alternatives → "the first one" → booked.
3. 🎤 "Move my design sync to 4:30 PM." → updates everywhere.
4. Vercel UI as User B: create an event over User A's slot → yellow conflict banner with owner + one-click suggestions → click one.
5. 🎤 "Cancel the design sync tomorrow." → disappears everywhere.
6. Edit an event directly in calendar.google.com → Vercel reflects it automatically.
