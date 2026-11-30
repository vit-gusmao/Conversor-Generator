"""Deterministic calendar rules (T7, doc 05 §3).

Daily rules are local wall-clock times in an explicit IANA timezone; the
conversion is validated by a UTC round-trip so a nonexistent local time (DST
spring forward) resolves to the first valid instant after it, and a repeated
local time (fall back) fires only once. Interval rules are anchored in UTC and
computed as ``anchor + n * interval`` — the previous run's duration never
shifts the calendar.

Preview and the scheduler share exactly these functions.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from automation.types import (
    DailyRule,
    DailyRuleV2,
    IntervalRule,
    MonthlyRule,
    OnceRule,
    WeeklyRule,
    validate_timezone,
)

#: Safety bound for the DST gap scan (gaps are ≤ 2 hours in practice).
_MAX_GAP_MINUTES = 240


def _resolve_local(tz: ZoneInfo, naive_local: datetime) -> datetime:
    """Attach the timezone and validate the mapping by a UTC round-trip.

    ``zoneinfo`` alone does not reject nonexistent times; round-tripping does
    (``fold=0`` selects the first occurrence of a repeated time).
    """
    candidate = naive_local.replace(tzinfo=tz, fold=0)
    round_trip = candidate.astimezone(UTC).astimezone(tz)
    if round_trip.replace(tzinfo=None) == naive_local:
        return candidate
    # Nonexistent local time: step to the first valid local instant after it.
    probe = naive_local
    for _ in range(_MAX_GAP_MINUTES):
        probe = probe + timedelta(minutes=1)
        candidate = probe.replace(tzinfo=tz, fold=0)
        round_trip = candidate.astimezone(UTC).astimezone(tz)
        if round_trip.replace(tzinfo=None) == probe:
            return candidate
    raise ValueError(f"Horário local não resolve em {tz.key}: {naive_local}")


class Calendar:
    """Pure functions: rule + timezone + reference instant → next instant."""

    @staticmethod
    def next_after(rule, timezone: str, after_utc: datetime) -> datetime:
        tz = validate_timezone(timezone)
        if after_utc.tzinfo is None:
            after_utc = after_utc.replace(tzinfo=UTC)

        if isinstance(rule, (OnceRule, DailyRule, DailyRuleV2, WeeklyRule, MonthlyRule)):
            if isinstance(rule, OnceRule):
                local = datetime.fromisoformat(rule.at_local)
                if local.tzinfo is None:
                    instant = _resolve_local(tz, local).astimezone(UTC)
                else:
                    instant = local.astimezone(UTC)
                if instant <= after_utc:
                    raise ValueError("RULE_IN_PAST")
                return instant
            if isinstance(rule, DailyRule):
                times, days, month_days = [rule.local_time], None, None
            elif isinstance(rule, DailyRuleV2):
                times, days, month_days = rule.times, None, None
            elif isinstance(rule, WeeklyRule):
                times, days, month_days = rule.times, set(rule.days), None
            else:
                times, days, month_days = rule.times, None, set(rule.days_of_month)
            return Calendar._wall_clock_next(times, tz, after_utc, days=days, month_days=month_days)
        return Calendar._interval_next(rule, after_utc)

    @staticmethod
    def _wall_clock_next(times, tz, after_utc, *, days=None, month_days=None):
        local_after = after_utc.astimezone(tz)
        for day_offset in range(0, 370):
            day = (local_after + timedelta(days=day_offset)).date()
            if days is not None and ("mon", "tue", "wed", "thu", "fri", "sat", "sun")[day.weekday()] not in days:
                continue
            if month_days is not None:
                month_end = (day.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
                eligible = {min(number, month_end.day) for number in month_days}
                if day.day not in eligible:
                    continue
            for value in sorted(times):
                hour, minute = (int(part) for part in value.split(":"))
                candidate = _resolve_local(tz, datetime(day.year, day.month, day.day, hour, minute)).astimezone(UTC)
                if candidate > after_utc:
                    return candidate
        raise ValueError("Nenhuma ocorrência encontrada no horizonte de calendário.")

    @staticmethod
    def _daily_next(rule: DailyRule, tz: ZoneInfo, after_utc: datetime) -> datetime:
        hour, minute = (int(part) for part in rule.local_time.split(":"))
        local_after = after_utc.astimezone(tz)
        for day_offset in range(0, 8):
            day = (local_after + timedelta(days=day_offset)).date()
            naive = datetime(day.year, day.month, day.day, hour, minute)
            try:
                candidate = _resolve_local(tz, naive)
            except ValueError:
                continue
            instant = candidate.astimezone(UTC)
            if instant > after_utc:
                return instant
        raise ValueError("Nenhuma ocorrência diária encontrada nos próximos 8 dias.")

    @staticmethod
    def _interval_next(rule: IntervalRule, after_utc: datetime) -> datetime:
        seconds = int(rule.every_seconds) if isinstance(rule, IntervalRule) else int(rule.every * {"minutes": 60, "hours": 3600, "days": 86400}[rule.unit])
        interval = timedelta(seconds=seconds)
        anchor = (
            datetime.fromisoformat(rule.anchor_at.replace("Z", "+00:00")).astimezone(UTC)
            if rule.anchor_at
            else after_utc
        )
        if after_utc < anchor:
            return anchor
        delta = after_utc - anchor
        steps = int(delta.total_seconds() // interval.total_seconds()) + 1
        return anchor + interval * steps


def next_occurrences(
    rule: DailyRule | IntervalRule, timezone: str, after_utc: datetime, *, count: int = 5
) -> list[datetime]:
    """Preview and scheduler share this exact loop."""
    if isinstance(rule, OnceRule):
        if count <= 0:
            return []
        try:
            return [Calendar.next_after(rule, timezone, after_utc)]
        except ValueError as exc:
            if str(exc) == "RULE_IN_PAST":
                return []
            raise

    occurrences: list[datetime] = []
    cursor = after_utc
    for _ in range(max(0, count)):
        cursor = Calendar.next_after(rule, timezone, cursor)
        occurrences.append(cursor)
    return occurrences


def as_utc(value: datetime) -> datetime:
    """Aware UTC for any instant.

    SQLite returns naive datetimes for timestamps written in UTC, and calling
    ``astimezone`` on a naive value interprets it as *host-local* time. A naive
    value is therefore read as UTC by contract; aware values are converted.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def occurrence_key(schedule_id: str, revision: int, scheduled_for_utc: datetime) -> str:
    """Globally unique identity: schedule + revision + instant (always UTC)."""
    instant = as_utc(scheduled_for_utc).strftime("%Y%m%dT%H%M%S%fZ")
    return f"{schedule_id}:{revision}:{instant}"


__all__ = ["Calendar", "as_utc", "next_occurrences", "occurrence_key"]
