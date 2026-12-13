"""Typed source records and lossless, finite JSON presentation helpers."""
from dataclasses import dataclass, fields, is_dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from fractions import Fraction
from pathlib import Path
import json
import re


class DataError(ValueError):
    """Invalid or ambiguous evidence, with a source identifier in the message."""


class Status(StrEnum):
    CONFIRMED = 'confirmed'
    PENDING = 'pending'
    UNAVAILABLE = 'unavailable'
    PARTIAL_WINDOW = 'partial_window'
    PROJECTED = 'projected'


def decimal_value(value):
    # SQLite REAL is converted through its shortest round-trip decimal string.
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as error:
        raise DataError(f'Invalid decimal {value!r}') from error
    if not result.is_finite():
        raise DataError(f'Non-finite decimal {value!r}')
    return result


def source_date(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise DataError(f'Date-only semantics required, received {value!r}. Timestamp timezone/cutoff unresolved.')
    return date.fromisoformat(value)


@dataclass(frozen=True)
class Provenance:
    path: str
    source_id: str
    table: str
    row_number: int | None = None
    raw_fields: tuple[tuple[str, str | None], ...] = ()


@dataclass(frozen=True, kw_only=True)
class Record:
    source: Provenance


@dataclass(frozen=True)
class Request(Record):
    case_id: str
    campaign_id: str
    question: str
    as_of: date
    decision_deadline: date
    budget_usd: Decimal
    objective: str
    success_event: str
    outcome_value_usd: Decimal | None
    incentive_cost_usd: Decimal | None
    secondary_metric: str
    secondary_operator: str
    secondary_limit_pct: Decimal


@dataclass(frozen=True)
class Scope(Record):
    scope_id: str
    case_id: str | None
    country: str
    region: str | None
    audience: str
    platform: str
    channel: str
    device: str | None
    os: str | None
    language: str | None
    age_band: str | None
    eligible: int | None
    max_spend_usd: Decimal | None


@dataclass(frozen=True)
class Ad(Record):
    ad_id: str
    campaign_id: str
    ad_copy: str | None
    cta: str | None
    media_path: str
    ad_source: str
    brand: str


@dataclass(frozen=True)
class Delivery(Record):
    delivery_id: str
    scope_id: str
    delivery_date: date
    impressions: int
    clicks: int
    interactions: int | None
    video_starts: int | None
    spend_usd: Decimal
    ad_id: str


@dataclass(frozen=True)
class OutcomeSnapshot(Record):
    report_id: str
    delivery_id: str
    event: str
    stage: str
    count: int | None
    reported_on: date
    settles_on: date | None
    measurement_definition: str | None


@dataclass(frozen=True)
class SecondarySnapshot(Record):
    report_id: str
    delivery_id: str
    metric: str
    numerator: int | None
    denominator: int | None
    window_days: int
    reported_on: date
    settles_on: date | None


@dataclass(frozen=True)
class Limit(Record):
    limit_id: str
    scope_id: str
    ad_id: str
    max_spend_usd: Decimal | None
    remaining_capacity: int | None
    effective_on: date
    reported_on: date
    reason: str


@dataclass(frozen=True)
class Comparison(Record):
    comparison_id: str
    arm_id: str
    delivery_id: str
    assignment_method: str
    changed_element: str
    held_fixed: str
    reported_on: date


@dataclass(frozen=True)
class VideoSegment(Record):
    segment_report_id: str
    delivery_id: str
    segment_start_ms: int
    segment_end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: int | None
    reported_on: date


@dataclass(frozen=True)
class Brief(Record):
    campaign_id: str
    text: str


def jsonable(value):
    if is_dataclass(value):
        return {f.name: jsonable(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise DataError('Cannot serialize non-finite Decimal')
        return str(value)
    if isinstance(value, Fraction):
        return {'numerator': value.numerator, 'denominator': value.denominator}
    if isinstance(value, (date, Path)):
        return str(value)
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    return value


def json_text(value):
    return json.dumps(jsonable(value), ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + '\n'
