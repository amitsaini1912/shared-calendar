# AI Code Evaluation & Testing Report

## 1. AI coding assistants used
| Tool | Used for |
|---|---|
| Claude (claude.ai, Claude Opus) | Architecture, first drafts of backend, conflict engine, MCP server, frontend, tests, README |
| Claude Code (CLI, Claude Opus) | Live debugging (OAuth, Mongo, Vercel), error handling + tests, deployment, MCP end-to-end testing, docs |

**How I prompted**
- Gave the full assessment spec, then asked for the architecture first (service account vs. per-user OAuth tokens, where identity comes from, how the MCP authenticates).
- Asked for the conflict logic as a **pure module with no I/O**, so it could be unit-tested before any Google API code existed.
- Asked for tests **from the spec's own examples** (14:00–15:00 vs 15:00–16:00, User B 2–3 PM vs User A 2:30–3:30 PM) and for timezone/DST edge cases.
- Every generated piece was run (pytest, `next build`, a real MCP client against the running server) rather than trusted.

## 2. Bugs / edge cases from AI-generated code and the fixes

| # | Issue | How it showed up | Fix |
|---|---|---|---|
| 1 | **Wrong MCP SDK API** — code used `from mcp.server.fastmcp import FastMCP` (v1). Installed SDK is `mcp` 2.x where it is `mcp.server.mcpserver.MCPServer`, and the client helper is `streamable_http_client`, not `streamablehttp_client`. | `ModuleNotFoundError` / `ImportError` on first run. | Ported to the v2 API and pinned `mcp>=2.3`. |
| 2 | **Suggestion engine skipped a valid slot** — an early draft excluded "the exact requested slot" from suggestions. For `/availability` the "requested" slot is the first slot of the day, so 09:00 was silently never offered. | Found while reusing `suggest_slots` for the availability endpoint. | Removed the special case; a conflicting requested slot is already excluded by the overlap check. |
| 3 | **Unbalanced suggestions** — sorting only by distance put two *earlier* slots first (13:00, 13:30) and ties resolved to the earlier time (12:30 beat 15:30). | `test_suggestions_nearest_first_then_chronological` failed. | Tie-break now prefers the later slot; returned slots are re-sorted chronologically. |
| 4 | **Naive vs aware datetimes** — mixing naive `datetime-local` values from the form with offset-aware values from Google raises `TypeError` or silently compares wrong wall-clock times. | Unit test `test_naive_input_rejected`; cross-timezone tests. | Every input is localised with `ensure_aware(dt, timezone)` at the API boundary; the engine refuses naive datetimes. |
| 5 | **Back-to-back treated as conflict** — `<=` instead of `<` in the overlap test. | `test_back_to_back_is_not_conflict`. | Half-open interval check `a.start < b.end and b.start < a.end`. |
| 6 | **Editing an event conflicted with itself** — moving 14:00→14:30 overlapped its own old slot. | `test_edit_moves_event_keeping_duration_and_ignores_self`. | `exclude_event_id` passed through conflict check and suggestions. |
| 7 | **Owner lost on edit** — patching `extendedProperties.private` with only `last_modified_by` would replace the owner fields. | `test_other_user_can_edit_but_owner_kept`. | Merge existing private properties before PATCH. |
| 8 | **All-day / "Free" events blocked every slot** of the day. | Reasoning about Google event shapes (`start.date` vs `start.dateTime`, `transparency`). | Only timed, opaque, non-cancelled events count as busy. |
| 9 | **Timezone database missing on serverless** — `zoneinfo` needs system tzdata, which minimal Lambda-style images may not ship. | Risk identified before deploy. | Added `tzdata` to requirements. |
| 10 | **Token expiry in the web app** — first design forwarded the Google ID token to the backend; it expires after 1 h, which would break a long demo. | Design review. | Next.js server routes call the backend with a server-only service key + the verified session email. |
| 11 | **Service-account design blocked in practice** — the AI-proposed architecture used a service-account JSON key, but creating the key failed with Google's default org policy `iam.disableServiceAccountKeyCreation`. | Real error in GCP console during setup. | Switched calendar access to OAuth 2.0 as the calendar owner (User A) with a refresh token; no key files exist anymore. Tests unchanged (they use the in-memory fake). |
| 12 | **Access token pasted as refresh token** — `GOOGLE_REFRESH_TOKEN` held a `ya29.…` *access* token (expires in 1 h) instead of a `1//…` refresh token, minted against the Playground's built-in client. | Every Google call failed; probing the token endpoint returned `unauthorized_client`. | Wrote `scripts/check_google.py` (prints only shapes/prefix checks + calendar names). Regenerated the token in OAuth Playground with *Use your own OAuth credentials*. |
| 13 | **`invalid_client: The OAuth client was not found`** | Earlier `RefreshError` in logs; `POST/GET /events` returned 500. | Diagnosed by sending a deliberately fake refresh token: `invalid_grant` ⇒ client ID/secret now valid (old value had been a wrong client). Re-copied client credentials. |
| 14 | **Google failures surfaced as 500** — `list()` (used by `GET /events` and every conflict check) bypassed the error wrapper, and `RefreshError` wasn't caught at all. | The 500s above. | All Google calls go through one proxy that maps `RefreshError`/`TransportError`/`HttpError` → 502 (404/410 → 404) with no secrets. 7 tests; 6 fail on the old code. |
| 15 | **Event created in Google but API returned 500** — MongoDB write after a successful insert raised (bad URI), so the client saw a failure and retrying produced a conflict with its own event. | Live end-to-end test. | Mongo is best-effort for writes (`SafeStore`: log and continue), reads → 503. Test added. |
| 16 | **Atlas TLS failure on macOS** — `CERTIFICATE_VERIFY_FAILED` (python.org Python has no system CA bundle). Also a `.env` typo `MONGODB_URI=MONGODB_URI=…`. | Mongo ping. | `MongoClient(..., tlsCAFile=certifi.where())`; fixed the line. |
| 17 | **Every route 404 on Vercel** — the AI-written `vercel.json` rewrote `/(.*)` → `/api/index`; Vercel now auto-detects FastAPI and routes by the *rewritten* path. | `/health` 404 after deploy (build log warning). | Removed the rewrite; pinned `regions: ["bom1"]`. |
| 18 | **Conflict modal showed `{}`** — the web app parsed error bodies as JSON only; a non-JSON platform error became `JSON.stringify({})`. Browser also reported `Asia/Calcutta`. | User B test on the live app. | Frontend shows `Error <status>: <text>`; proxy has a 25 s timeout and returns JSON 502/504; `browserTz()` normalises legacy zone names. Backend 409 path covered by new tests (`Asia/Calcutta`, DB down). |
| 19 | **Deployment hygiene** — `vercel link` writes a `VERCEL_OIDC_TOKEN` into `.env.local`; a bulk env-upload script copied it to the project. | Noticed in `vercel env ls`. | Removed it; uploads now skip it. Test API keys that were shared in chat were rotated before submission. |
| 20 | **Unpinned dependencies broke a redeploy** — `fastapi>=0.115` pulled a release whose built-in OpenTelemetry instrumentation called `get_logger()` with a signature the installed `opentelemetry` didn't accept → `/health` 500 on Vercel. | Redeploy after a one-line env change. | Rolled back (`vercel promote` of last good deployment), pinned `fastapi`, `starlette`, `opentelemetry-api`; verified on a preview deployment before promoting. |
| 21 | **`ssl.SSLError: record layer failure` on create** — the Google client shared one `httplib2` connection across FastAPI's worker threads and across frozen/thawed serverless instances; httplib2 isn't thread-safe. The insert succeeded but the response read failed → 500 with the event already created. | Live check after redeploy. | Each Google call gets its own `AuthorizedHttp(httplib2.Http())` with `num_retries=2`; `OSError`/SSL errors → 502. Verified with 30 parallel requests (all 200). |
| 22 | **Inconsistent names** — web users were named after their Google profile ("Amit Saini"), MCP users after `API_KEYS`, and old events kept whatever was stored. | Demo prep. | Names configured in `API_KEYS` win everywhere (web, MCP, existing events). Test added. |

## 3. Automated test results
Command: `cd backend && pytest -v` (run 4 Dec 2026) — unit tests for the conflict engine and integration tests through the FastAPI routes with an in-memory Google Calendar fake.

```
tests/test_api.py::test_auth_required PASSED
tests/test_api.py::test_web_user_must_be_allowed PASSED
tests/test_api.py::test_create_and_attribution PASSED
tests/test_api.py::test_cross_user_conflict_returns_owner_and_suggestions PASSED
tests/test_api.py::test_back_to_back_allowed PASSED
tests/test_api.py::test_conflict_across_timezones PASSED
tests/test_api.py::test_edit_moves_event_keeping_duration_and_ignores_self PASSED
tests/test_api.py::test_edit_into_conflict_rejected PASSED
tests/test_api.py::test_other_user_can_edit_but_owner_kept PASSED
tests/test_api.py::test_delete PASSED
tests/test_api.py::test_search_and_list PASSED
tests/test_api.py::test_availability PASSED
tests/test_api.py::test_validation PASSED
tests/test_api.py::test_allow_conflict_flag PASSED
tests/test_api.py::test_refresh_error_becomes_502_without_secrets[get-/events-None] PASSED
tests/test_api.py::test_refresh_error_becomes_502_without_secrets[post-/events-body1] PASSED
tests/test_api.py::test_refresh_error_becomes_502_without_secrets[patch-/events/ev1-body2] PASSED
tests/test_api.py::test_refresh_error_becomes_502_without_secrets[delete-/events/ev1-None] PASSED
tests/test_api.py::test_refresh_error_becomes_502_without_secrets[get-/availability?day=2026-12-06-None] PASSED
tests/test_api.py::test_google_http_error_becomes_502 PASSED
tests/test_api.py::test_google_404_maps_to_404 PASSED
tests/test_api.py::test_db_write_failure_does_not_fail_calendar_change PASSED
tests/test_api.py::test_conflict_with_legacy_calcutta_tz_names_owner PASSED
tests/test_api.py::test_conflict_still_409_when_db_is_down PASSED
tests/test_api.py::test_configured_display_name_wins_for_web_users_and_old_events PASSED
tests/test_api.py::test_network_error_becomes_502 PASSED
tests/test_conflicts.py::test_back_to_back_is_not_conflict PASSED
tests/test_conflicts.py::test_partial_overlap_is_conflict PASSED
tests/test_conflicts.py::test_containment_is_conflict PASSED
tests/test_conflicts.py::test_identical_is_conflict PASSED
tests/test_conflicts.py::test_one_minute_overlap PASSED
tests/test_conflicts.py::test_cross_timezone_same_instant_conflicts PASSED
tests/test_conflicts.py::test_cross_timezone_back_to_back_ok PASSED
tests/test_conflicts.py::test_dst_zone_conflict PASSED
tests/test_conflicts.py::test_ensure_aware_localizes_naive PASSED
tests/test_conflicts.py::test_naive_input_rejected PASSED
tests/test_conflicts.py::test_invalid_range_rejected PASSED
tests/test_conflicts.py::test_spec_example_user_b_vs_user_a PASSED
tests/test_conflicts.py::test_excluding_self_when_editing PASSED
tests/test_conflicts.py::test_multiple_conflicts_sorted PASSED
tests/test_conflicts.py::test_suggests_at_least_two_alternatives_same_day PASSED
tests/test_conflicts.py::test_suggestions_nearest_first_then_chronological PASSED
tests/test_conflicts.py::test_respects_working_hours_bounds PASSED
tests/test_conflicts.py::test_fully_booked_day_returns_empty PASSED
tests/test_conflicts.py::test_not_before_skips_past_slots PASSED
tests/test_conflicts.py::test_custom_working_hours PASSED
tests/test_conflicts.py::test_slots_in_requester_timezone_day PASSED
tests/test_conflicts.py::test_specific_day_parameter PASSED
============================== 48 passed in 0.31s ==============================
```

### Live end-to-end checks (real Google Calendar + Atlas + Vercel)
- `scripts/check_google.py` → token refreshes, "Team Shared [owner]" visible.
- Backend (local and https://shared-calendar-backend-jet.vercel.app): User A creates 2:30–3:30 PM → 201; same request → 409 "overlaps with your own booking" + 3 suggestions; User B 2–3 PM → 409 naming User A + 3 suggestions; documents written to `event_meta`, `conflict_logs`, `audit_log`; delete → `deleted: true` + audit entry; old (pre-rotation) key → 401.
- MCP over stdio against the deployed backend: all 7 tools; User B's conflict names User A, B books suggested slot, moves it (duration kept), lists, deletes.
- Web app (https://shared-calendar-frontend.vercel.app): both users sign in; create/edit/drag/delete; cross-user conflict banner with clickable suggestions; 5 s auto-refresh.

Earlier (development): an MCP client called the running MCP server over Streamable HTTP with two different user keys — User A booked "Architecture review" 14:30–15:30 IST, User B's 14:00–15:00 request returned `status: "conflict"` naming User A with alternative slots, and `list_events(query="architecture")` returned the event attributed to User A. Frontend: `next build` passes type-checking.
