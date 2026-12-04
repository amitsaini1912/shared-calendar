# AI Code Evaluation & Testing Report

## 1. AI coding assistants used
| Tool | Used for |
|---|---|
| Claude (claude.ai, Claude Opus) | Architecture, first drafts of backend, conflict engine, MCP server, frontend, tests, README |
| _(add any others you used, e.g. Claude Code / Cursor)_ | |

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
| _(add)_ | _Issues found during live deployment (OAuth redirect URI mismatch, calendar not shared with service account → 404, etc.)_ | | |

## 3. Automated test results
Command: `cd backend && pytest -v` — unit tests for the conflict engine and integration tests through the FastAPI routes with an in-memory Google Calendar fake.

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
============================== 36 passed in 0.29s ==============================
```

Also verified manually: an MCP client called the running MCP server over Streamable HTTP with two different user keys — User A booked "Architecture review" 14:30–15:30 IST, User B's 14:00–15:00 request returned `status: "conflict"` naming User A with alternative slots, and `list_events(query="architecture")` returned the event attributed to User A. Frontend: `next build` passes type-checking.
