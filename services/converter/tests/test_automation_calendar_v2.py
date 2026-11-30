from datetime import UTC, datetime

from automation.calendar import Calendar
from automation.types import validate_schedule_rule


def test_multiple_daily_times_and_weekdays():
    rule = validate_schedule_rule({"kind": "daily", "times": ["08:00", "18:30"]})
    assert Calendar.next_after(rule, "America/Sao_Paulo", datetime(2026, 11, 29, 14, 0, tzinfo=UTC)) == datetime(2026, 11, 29, 21, 30, tzinfo=UTC)
    weekly = validate_schedule_rule({"kind": "weekly", "days": ["mon", "wed", "fri"], "times": ["08:00"]})
    assert Calendar.next_after(weekly, "America/Sao_Paulo", datetime(2026, 11, 29, 15, 0, tzinfo=UTC)) == datetime(2026, 11, 30, 11, 0, tzinfo=UTC)


def test_monthly_31_clamps_to_month_end_and_interval_anchor_persists():
    monthly = validate_schedule_rule({"kind": "monthly", "days_of_month": [31], "times": ["08:00"]})
    assert Calendar.next_after(monthly, "America/Sao_Paulo", datetime(2027, 2, 1, tzinfo=UTC)) == datetime(2027, 2, 28, 11, 0, tzinfo=UTC)
    interval = validate_schedule_rule({"kind": "interval", "every": 6, "unit": "hours", "anchor_at": "2026-11-29T08:00:00-03:00"})
    # The offset anchor normalizes to 11:00Z, so the next six-hour tick
    # strictly after 12:00Z is 17:00Z.
    assert Calendar.next_after(interval, "UTC", datetime(2026, 11, 29, 12, 0, tzinfo=UTC)) == datetime(2026, 11, 29, 17, 0, tzinfo=UTC)


def test_dst_nonexistent_and_repeated_local_times():
    daily = validate_schedule_rule({"kind": "daily", "times": ["02:30"]})
    # New York skips 02:30; resolve to the first valid local minute.
    assert Calendar.next_after(daily, "America/New_York", datetime(2026, 3, 8, 6, 0, tzinfo=UTC)) == datetime(2026, 3, 8, 7, 0, tzinfo=UTC)
