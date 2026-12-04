from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.conflicts import BusyInterval, ensure_aware, find_conflicts, overlaps, suggest_slots

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")
NY = ZoneInfo("America/New_York")


def ist(h, m=0, d=5):
    return datetime(2026, 12, d, h, m, tzinfo=IST)


def busy(h1, m1, h2, m2, owner="a@x.com", eid=None, d=5):
    return BusyInterval(ist(h1, m1, d), ist(h2, m2, d), eid or f"{h1}{m1}", "Meeting", owner, owner.split("@")[0])


# ---------- overlap semantics
def test_back_to_back_is_not_conflict():
    assert not overlaps(ist(14), ist(15), ist(15), ist(16))
    assert not overlaps(ist(15), ist(16), ist(14), ist(15))


def test_partial_overlap_is_conflict():
    assert overlaps(ist(14), ist(15), ist(14, 30), ist(15, 30))


def test_containment_is_conflict():
    assert overlaps(ist(9), ist(18), ist(12), ist(13))
    assert overlaps(ist(12), ist(13), ist(9), ist(18))


def test_identical_is_conflict():
    assert overlaps(ist(10), ist(11), ist(10), ist(11))


def test_one_minute_overlap():
    assert overlaps(ist(14), ist(15, 1), ist(15), ist(16))


# ---------- timezone handling
def test_cross_timezone_same_instant_conflicts():
    # 14:30 IST == 09:00 UTC
    a = BusyInterval(datetime(2026, 12, 5, 9, 0, tzinfo=UTC), datetime(2026, 12, 5, 10, 0, tzinfo=UTC), "u")
    assert find_conflicts(ist(14), ist(15), [a]) == [a]


def test_cross_timezone_back_to_back_ok():
    # 15:00 IST == 09:30 UTC; existing 09:30-10:30 UTC starts exactly when request ends
    a = BusyInterval(datetime(2026, 12, 5, 9, 30, tzinfo=UTC), datetime(2026, 12, 5, 10, 30, tzinfo=UTC), "u")
    assert find_conflicts(ist(14), ist(15), [a]) == []


def test_dst_zone_conflict():
    # New York on 2026-03-08 springs forward; 10:00 EDT == 14:00 UTC
    a = BusyInterval(datetime(2026, 3, 8, 14, 0, tzinfo=UTC), datetime(2026, 3, 8, 15, 0, tzinfo=UTC), "x")
    req_s = datetime(2026, 3, 8, 10, 0, tzinfo=NY)
    assert find_conflicts(req_s, req_s + timedelta(hours=1), [a]) == [a]


def test_ensure_aware_localizes_naive():
    dt = ensure_aware(datetime(2026, 12, 5, 15, 0), "Asia/Kolkata")
    assert dt.utcoffset() == timedelta(hours=5, minutes=30)
    aware = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
    assert ensure_aware(aware, "Asia/Kolkata") is aware


def test_naive_input_rejected():
    with pytest.raises(ValueError):
        find_conflicts(datetime(2026, 12, 5, 14), datetime(2026, 12, 5, 15), [])


def test_invalid_range_rejected():
    with pytest.raises(ValueError):
        find_conflicts(ist(15), ist(14), [])


# ---------- find_conflicts
def test_spec_example_user_b_vs_user_a():
    a = busy(14, 30, 15, 30, owner="usera@gmail.com", eid="A1")
    out = find_conflicts(ist(14), ist(15), [a])
    assert len(out) == 1 and out[0].owner_email == "usera@gmail.com"


def test_excluding_self_when_editing():
    me = busy(14, 0, 15, 0, eid="me")
    assert find_conflicts(ist(14, 30), ist(15, 30), [me], exclude_event_id="me") == []


def test_multiple_conflicts_sorted():
    b1, b2 = busy(15, 0, 16, 0, eid="2"), busy(13, 0, 14, 30, eid="1")
    out = find_conflicts(ist(14), ist(15, 30), [b1, b2])
    assert [c.event_id for c in out] == ["1", "2"]


# ---------- suggest_slots
def test_suggests_at_least_two_alternatives_same_day():
    b = [busy(14, 30, 15, 30)]
    slots = suggest_slots(ist(14), ist(15), b, "Asia/Kolkata")
    assert len(slots) >= 2
    for s, e in slots:
        assert e - s == timedelta(hours=1)
        assert s.astimezone(IST).date() == date(2026, 12, 5)
        assert time(9) <= s.astimezone(IST).time() and e.astimezone(IST).time() <= time(18)
        assert not any(overlaps(s, e, x.start, x.end) for x in b)


def test_suggestions_nearest_first_then_chronological():
    b = [busy(14, 30, 15, 30)]
    slots = suggest_slots(ist(14), ist(15), b, "Asia/Kolkata", count=2)
    # 13:30-14:30 is back-to-back with 14:30 (free, 30 min away), then 13:00 (60 min away);
    # 15:30 is 90 min away so it is ranked third.
    assert slots == [(ist(13), ist(14)), (ist(13, 30), ist(14, 30))]
    three = suggest_slots(ist(14), ist(15), b, "Asia/Kolkata", count=3)
    assert (ist(15, 30), ist(16, 30)) in three


def test_respects_working_hours_bounds():
    slots = suggest_slots(ist(17), ist(18), [busy(9, 0, 17, 0)], "Asia/Kolkata", count=5)
    assert slots == [(ist(17), ist(18))]


def test_fully_booked_day_returns_empty():
    assert suggest_slots(ist(10), ist(11), [busy(9, 0, 18, 0)], "Asia/Kolkata") == []


def test_not_before_skips_past_slots():
    slots = suggest_slots(ist(10), ist(11), [], "Asia/Kolkata", count=10, not_before=ist(16))
    assert all(s >= ist(16) for s, _ in slots)
    assert slots[0] == (ist(16), ist(17))


def test_custom_working_hours():
    slots = suggest_slots(ist(10), ist(11), [], "Asia/Kolkata", count=100, work_start=time(10), work_end=time(12))
    assert slots == [(ist(10), ist(11)), (ist(10, 30), ist(11, 30)), (ist(11), ist(12))]


def test_slots_in_requester_timezone_day():
    # Request at 10:00 New York; busy times in IST must still be honoured
    req = datetime(2026, 12, 5, 10, 0, tzinfo=NY)  # 20:30 IST
    b = [BusyInterval(datetime(2026, 12, 5, 10, 30, tzinfo=NY), datetime(2026, 12, 5, 11, 30, tzinfo=NY), "x")]
    slots = suggest_slots(req, req + timedelta(hours=1), b, "America/New_York")
    for s, e in slots:
        assert s.astimezone(NY).date() == date(2026, 12, 5)
        assert not overlaps(s, e, b[0].start, b[0].end)


def test_specific_day_parameter():
    slots = suggest_slots(ist(10), ist(11), [], "Asia/Kolkata", count=1, day=date(2026, 12, 6))
    assert slots[0][0].astimezone(IST).date() == date(2026, 12, 6)
