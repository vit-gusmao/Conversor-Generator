"""DTOs and validation for the automation domain (T1, docs 02/05).

Mirrors ``packages/contracts/src/schedules.ts``. Owner identity comes from
the session, never from the payload. Rules are deterministic: daily uses a
local wall-clock time in an explicit IANA timezone; interval uses an integer
second count between 60 and 365 days anchored in UTC.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from api.deps import ApiError

MISFIRE_POLICIES = ("run_once_latest", "skip")
OVERLAP_POLICIES = ("skip", "queue_one")
INTERVAL_MIN_SECONDS = 60
INTERVAL_MAX_SECONDS = 31_536_000  # 365 days

RUN_STATES = (
    "queued",
    "running",
    "waiting_children",
    "cancelling",
    "succeeded",
    "partial",
    "no_changes",
    "failed",
    "cancelled",
    "skipped",
)
RUN_TERMINAL_STATES = ("succeeded", "partial", "no_changes", "failed", "cancelled", "skipped")
RUN_PHASES = ("scan", "snapshot", "submit", "convert", "collect", "finalize")
RUN_TRIGGERS = ("schedule", "manual", "recovery")

EVENT_NAMES = (
    "SCHEDULE_CREATED",
    "SCHEDULE_PAUSED",
    "OCCURRENCE_DUE",
    "MISFIRE_COALESCED",
    "RUN_CLAIMED",
    "SOURCE_SCAN_COMPLETED",
    "IMPORT_STARTED",
    "CONVERSIONS_COMPLETED",
    "COLLECT_COMPLETED",
    "RUN_FINISHED",
    "RUN_CANCEL_REQUESTED",
    "LEASE_RECOVERED",
)


class DailyRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["daily"]
    local_time: str


class IntervalRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["interval"]
    every_seconds: int
    anchor_at: str | None = None


class OnceRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["once"]
    at_local: str


class DailyRuleV2(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["daily"]
    times: list[str]


class WeeklyRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["weekly"]
    days: list[Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]]
    times: list[str]


class MonthlyRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["monthly"]
    days_of_month: list[int]
    times: list[str]


class IntervalRuleV2(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["interval"]
    every: int
    unit: Literal["minutes", "hours", "days"]
    anchor_at: str


ScheduleRule = DailyRule | IntervalRule | OnceRule | DailyRuleV2 | WeeklyRule | MonthlyRule | IntervalRuleV2
ScheduleRuleUnion = Annotated[OnceRule | DailyRule | DailyRuleV2 | WeeklyRule | MonthlyRule | IntervalRule | IntervalRuleV2, Field(discriminator="kind")]


class ScheduleCreate(BaseModel):
    """Body of ``POST /schedules`` (strict; owner is injected server-side)."""

    model_config = ConfigDict(extra="forbid")

    name: str
    source_id: str
    rule: Any
    timezone: str
    misfire_policy: Literal["run_once_latest", "skip"] = "run_once_latest"
    overlap_policy: Literal["skip", "queue_one"] = "skip"
    index_collection_id: str | None = None
    options: dict[str, Any] | None = None
    outputs: dict[str, Any] = Field(default_factory=dict)


def _map_rule_error(exc: ValidationError) -> ApiError:
    for issue in exc.errors():
        if issue.get("type") == "extra_forbidden":
            return ApiError(
                400,
                "UNKNOWN_FIELD",
                "Campo desconhecido; agendamentos não executam comandos arbitrários.",
                details={"fields": [str(part) for part in issue.get("loc", ())]},
            )
    return ApiError(
        400,
        "INVALID_SCHEDULE_RULE",
        "Regra de agendamento inválida.",
        details={"issues": [{"path": ".".join(str(p) for p in i.get("loc", ())), "message": i.get("msg", "")} for i in exc.errors()]},
    )


def validate_schedule_rule(raw: Any) -> ScheduleRule:
    """Parse and validate a schedule rule; every rejection is deterministic."""
    try:
        if not isinstance(raw, dict):
            raise ValueError("rule must be an object")
        kind = raw.get("kind")
        model = {
            "once": OnceRule,
            "daily": DailyRuleV2 if "times" in raw else DailyRule,
            "weekly": WeeklyRule,
            "monthly": MonthlyRule,
            "interval": IntervalRuleV2 if "every" in raw else IntervalRule,
        }.get(kind)
        if model is None:
            raise ValueError("unknown rule kind")
        rule = model.model_validate(raw)
    except KeyError as exc:
        raise ApiError(400, "INVALID_SCHEDULE_RULE", "kind de regra desconhecido.") from exc
    except ValueError as exc:
        raise ApiError(400, "INVALID_SCHEDULE_RULE", "Regra de calendário inválida.") from exc
    except ValidationError as exc:
        raise _map_rule_error(exc) from exc
    _validate_rule_values(rule)
    return rule


def _validate_schedule_time(value: str) -> None:
    parts = value.split(":")
    try:
        hour, minute = (int(part) for part in parts)
    except (ValueError, TypeError) as exc:
        raise ApiError(400, "INVALID_SCHEDULE_RULE", "Hora local deve usar HH:mm.", details={"time": value}) from exc
    if len(parts) != 2 or len(parts[0]) != 2 or len(parts[1]) != 2 or not (0 <= hour <= 23) or not (0 <= minute <= 59):
        raise ApiError(400, "INVALID_SCHEDULE_RULE", "Hora local deve usar HH:mm válido.", details={"time": value})


def _validate_rule_values(rule: ScheduleRule) -> None:
    if isinstance(rule, OnceRule):
        try:
            datetime.fromisoformat(rule.at_local)
        except ValueError as exc:
            raise ApiError(400, "INVALID_SCHEDULE_RULE", "at_local deve ser ISO-8601 local.") from exc
        return
    if isinstance(rule, (WeeklyRule, MonthlyRule)):
        if isinstance(rule, WeeklyRule) and (not rule.days or len(set(rule.days)) != len(rule.days)):
            raise ApiError(400, "INVALID_SCHEDULE_RULE", "days deve ser uma lista não vazia de dias distintos.")
        if isinstance(rule, MonthlyRule) and (not rule.days_of_month or any(isinstance(d, bool) or not 1 <= d <= 31 for d in rule.days_of_month)):
            raise ApiError(400, "INVALID_SCHEDULE_RULE", "days_of_month deve conter dias entre 1 e 31.")
    times = [rule.local_time] if isinstance(rule, DailyRule) else list(getattr(rule, "times", []))
    if times:
        if len(times) > 24 or len(set(times)) != len(times):
            raise ApiError(400, "INVALID_SCHEDULE_RULE", "times deve conter horários distintos (máximo 24).")
        for value in times:
            _validate_schedule_time(value)
        return

    if isinstance(rule, IntervalRuleV2):
        seconds = rule.every * {"minutes": 60, "hours": 3600, "days": 86400}[rule.unit]
        if isinstance(rule.every, bool) or rule.every <= 0 or seconds > INTERVAL_MAX_SECONDS:
            raise ApiError(400, "INVALID_SCHEDULE_RULE", "every deve ser positivo e não exceder 365 dias.")
        try:
            parsed = datetime.fromisoformat(rule.anchor_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ApiError(400, "INVALID_SCHEDULE_RULE", "anchor_at deve ser ISO-8601.") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        rule.anchor_at = parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")
        return

    seconds = rule.every_seconds
    # bool is an int subclass in Python; `every_seconds: true` is not a duration.
    if isinstance(seconds, bool) or not isinstance(seconds, int):
        raise ApiError(
            400,
            "INVALID_SCHEDULE_RULE",
            "every_seconds deve ser um número inteiro de segundos.",
            details={"every_seconds": seconds},
        )
    if rule.anchor_at is not None:
        from datetime import datetime as _datetime

        raw = str(rule.anchor_at)
        try:
            parsed = _datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ApiError(
                400,
                "INVALID_SCHEDULE_RULE",
                "anchor_at deve ser uma data/hora ISO-8601.",
                details={"anchor_at": raw},
            ) from exc
        if parsed.tzinfo is None:
            # A naive anchor means UTC by contract, never server local time.
            parsed = parsed.replace(tzinfo=ZoneInfo("UTC"))
        rule.anchor_at = parsed.astimezone(ZoneInfo("UTC")).isoformat().replace("+00:00", "Z")

    if seconds < INTERVAL_MIN_SECONDS or seconds > INTERVAL_MAX_SECONDS:
        raise ApiError(
            400,
            "INVALID_SCHEDULE_RULE",
            f"every_seconds deve estar entre {INTERVAL_MIN_SECONDS} e {INTERVAL_MAX_SECONDS} "
            "(60 segundos a 365 dias).",
            details={"every_seconds": seconds, "min": INTERVAL_MIN_SECONDS, "max": INTERVAL_MAX_SECONDS},
        )



def validate_timezone(name: str) -> ZoneInfo:
    """Resolve an IANA timezone name; Windows needs the bundled ``tzdata``."""
    if not isinstance(name, str) or not name or len(name) > 100:
        raise ApiError(400, "INVALID_TIMEZONE", "timezone deve ser um nome IANA (ex.: America/Sao_Paulo).")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ApiError(
            400,
            "INVALID_TIMEZONE",
            f"Fuso horário desconhecido: {name}.",
            details={"timezone": name},
        ) from exc


def validate_schedule_create(raw: dict[str, Any]) -> ScheduleCreate:
    """Parse ``POST /schedules`` bodies, mapping errors to the HTTP envelope."""
    if not isinstance(raw, dict):
        raise ApiError(400, "INVALID_PAYLOAD", "O corpo deve ser um objeto JSON.")
    try:
        parsed = ScheduleCreate.model_validate(raw)
    except ValidationError as exc:
        raise _map_rule_error(exc) from exc
    parsed.rule = validate_schedule_rule(raw.get("rule"))
    zone = validate_timezone(parsed.timezone)
    if isinstance(parsed.rule, OnceRule):
        at_local = datetime.fromisoformat(parsed.rule.at_local)
        instant = at_local.replace(tzinfo=zone) if at_local.tzinfo is None else at_local
        if instant <= datetime.now(zone):
            raise ApiError(400, "RULE_IN_PAST", "Uma ocorrência única não pode estar no passado.")
    if not parsed.name or len(parsed.name) > 200:
        raise ApiError(400, "INVALID_SCHEDULE_RULE", "name deve ter entre 1 e 200 caracteres.")
    return parsed


class FeatureDisabled(Exception):
    """A feature flag is off, so the requested work cannot start (maps to 409).

    ``code`` is the stable machine-readable identifier the API returns.
    """

    code = "FEATURE_DISABLED"

    def __init__(self, message: str = "Executor de automação desativado.", *, feature: str = "automation_executor") -> None:
        super().__init__(message)
        self.message = message
        self.feature = feature


@dataclass(slots=True, frozen=True)
class RunLease:
    """Fenced lease over one occurrence claim (doc 05, §6)."""

    run_id: str
    fence: int
    lease_until: datetime


@dataclass(slots=True, frozen=True)
class RunProgress:
    """Outcome of one executor advance step."""

    run_id: str
    state: str
    phase: str
    done: bool
    detail: dict[str, Any] | None = None


@dataclass(slots=True)
class ScheduleRecord:
    id: str
    owner_id: str
    name: str
    source_id: str
    enabled: bool
    archived: bool
    revision: int
    rule: dict[str, Any]
    timezone: str
    next_run_at: datetime | None
    misfire_policy: str
    overlap_policy: str
    options: dict[str, Any] | None
    index_collection_id: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(slots=True)
class AutomationRunRecord:
    id: str
    owner_id: str
    schedule_id: str
    schedule_revision: int
    scheduled_for: datetime
    trigger: str
    occurrence_key: str
    state: str
    phase: str | None
    import_id: str | None
    attempt: int
    error_code: str | None
    error_message: str | None
    created_at: datetime
    updated_at: datetime
