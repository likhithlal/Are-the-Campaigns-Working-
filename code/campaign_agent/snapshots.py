"""Explicit semantic selection first, then inclusive latest-publication selection."""
from dataclasses import dataclass, fields
from datetime import date
from .models import DataError, Limit, OutcomeSnapshot, SecondarySnapshot, Status


@dataclass(frozen=True)
class MeasurementSelector:
    delivery_id: str
    stream: str
    cohort_id: str
    definitions: tuple[str | None, ...]
    window_days: int | None
    resolved: bool
    explanation: str
    evidence_ids: tuple[str, ...]
    status: Status = Status.CONFIRMED
    stream_type: str = 'outcome'
    stage: str | None = 'outcome'
    semantic_sources: tuple = ()

    def validate(self, secondary):
        if self.stream_type not in {'outcome', 'secondary'}:
            raise DataError('Explicit outcome/secondary stream type required')
        if self.stream_type == 'outcome' and self.stage not in {'funnel', 'outcome'}:
            raise DataError('Explicit outcome stage required')
        if not self.resolved or not self.cohort_id or not self.explanation or not self.evidence_ids:
            raise DataError(f'{self.delivery_id}/{self.stream}: unresolved definition/cohort selector')
        if secondary and self.window_days is None:
            raise DataError(f'{self.delivery_id}: secondary window must be explicitly resolved')
        if not secondary and not self.definitions:
            raise DataError(f'{self.delivery_id}: explicit outcome definition set required')


@dataclass(frozen=True)
class ExcludedRecord:
    source_id: str
    reason: str


@dataclass(frozen=True)
class Selection:
    selected: OutcomeSnapshot | SecondarySnapshot | Limit | None
    status: Status
    explanation: str
    excluded: tuple[ExcludedRecord, ...]
    selector: MeasurementSelector | None = None


def payload(record, identity):
    return tuple(getattr(record, f.name) for f in fields(record) if f.name not in {identity, 'source'})


def latest_visible(records, cutoff, identity):
    if type(cutoff) is not date:
        raise DataError('Cutoff must be a date with resolved date-only semantics')
    future = [r for r in records if r.reported_on > cutoff]
    visible = [r for r in records if r.reported_on <= cutoff]
    excluded = [ExcludedRecord(getattr(r, identity), 'publication after cutoff') for r in future]
    if not visible:
        return None, excluded
    latest_date = max(r.reported_on for r in visible)
    tied = [r for r in visible if r.reported_on == latest_date]
    if len({payload(r, identity) for r in tied}) > 1:
        raise DataError(f'Conflicting same-publication records: {[getattr(r, identity) for r in tied]}')
    # Source-ID ordering is only a stable representative for identical payloads.
    selected = min(tied, key=lambda r: getattr(r, identity))
    excluded.extend(ExcludedRecord(getattr(r, identity), 'superseded or identical duplicate') for r in visible if r is not selected)
    return selected, excluded


def select_snapshot(records, cutoff, selector):
    secondary = selector.stream_type == 'secondary'
    selector.validate(secondary)
    matching, excluded = [], []
    for record in records:
        if not isinstance(record, (OutcomeSnapshot, SecondarySnapshot)):
            raise DataError('Expected typed outcome or secondary snapshot')
        is_secondary = isinstance(record, SecondarySnapshot)
        stream = record.metric if is_secondary else record.event
        if record.delivery_id != selector.delivery_id or stream != selector.stream or is_secondary != secondary:
            raise DataError(f'{record.report_id}: wrong delivery/stream/type supplied to selector')
        if record.reported_on > cutoff:
            excluded.append(ExcludedRecord(record.report_id, 'publication after cutoff'))
            continue
        compatible = record.window_days == selector.window_days if secondary else record.stage == selector.stage and record.measurement_definition in selector.definitions
        if compatible:
            matching.append(record)
        else:
            excluded.append(ExcludedRecord(record.report_id, 'different measurement definition/window'))
    selected, time_exclusions = latest_visible(matching, cutoff, 'report_id')
    excluded.extend(time_exclusions)
    if selected is None:
        return Selection(None, Status.UNAVAILABLE, 'No matching published evidence by cutoff.', tuple(excluded), selector)
    count = selected.numerator if secondary else selected.count
    status = Status.PENDING if count is None else selector.status
    explanation = 'Latest publication within the explicitly resolved stream. NULL supersedes prior numeric snapshots. ' + selector.explanation
    return Selection(selected, status, explanation, tuple(excluded), selector)


def resolve_unambiguous_stream(records, delivery_id, stream, cutoff, evidence_ids, secondary=False):
    """Resolve only a single visible definition/window; competing semantics block."""
    visible = [r for r in records if r.reported_on <= cutoff]
    definitions = {r.measurement_definition for r in visible} if not secondary else set()
    windows = {r.window_days for r in visible} if secondary else set()
    if len(definitions) > 1 or len(windows) > 1:
        raise DataError(f'{delivery_id}/{stream}: ambiguous visible definitions/windows; explicit semantic resolution required')
    if not visible:
        raise DataError(f'{delivery_id}/{stream}: absent visible evidence cannot resolve a measurement selector')
    return MeasurementSelector(
        delivery_id, stream, f'delivery:{delivery_id}', tuple(definitions),
        next(iter(windows)) if secondary else None, True,
        'Structurally unique definition/window only; semantic funding approval is unresolved. The delivery ID identifies the cohort; '
        'outcome meaning follows the cited request and brief when measurement_definition is NULL.',
        tuple(evidence_ids) + tuple(r.report_id for r in visible),
        stream_type='secondary' if secondary else 'outcome',
        stage=None if secondary else 'outcome',
    )


def select_limit(records, cutoff, scope_id, ad_id):
    if type(cutoff) is not date:
        raise DataError('Limit cutoff requires date-only semantics')
    if any(r.scope_id != scope_id or r.ad_id != ad_id for r in records):
        raise DataError(f'{scope_id}/{ad_id}: mixed limit streams')
    eligible = [r for r in records if r.reported_on <= cutoff and r.effective_on <= cutoff]
    excluded = [ExcludedRecord(r.limit_id, 'future publication or effective date') for r in records if r not in eligible]
    if not eligible:
        return Selection(None, Status.UNAVAILABLE, 'No published and effective limit by cutoff.', tuple(excluded))
    effective = max(r.effective_on for r in eligible)
    current = [r for r in eligible if r.effective_on == effective]
    selected, other = latest_visible(current, cutoff, 'limit_id')
    excluded.extend(other)
    excluded.extend(ExcludedRecord(r.limit_id, 'superseded effective date') for r in eligible if r.effective_on != effective)
    return Selection(selected, Status.CONFIRMED, 'Latest effective date, then latest publication. Conflicting ties fail.', tuple(excluded))
