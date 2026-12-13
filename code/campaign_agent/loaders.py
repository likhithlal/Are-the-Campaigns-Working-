"""Typed loaders. The sample-plan regression oracle is owned by tests only."""
from collections import Counter
from dataclasses import fields, replace
from pathlib import Path
import csv
import re
from typing import get_args
from .db import Database, TABLES
from .models import (
    Ad, Brief, Comparison, DataError, Delivery, Limit, OutcomeSnapshot,
    Provenance, Request, Scope, SecondarySnapshot, VideoSegment,
    decimal_value, source_date,
)

RECORD_TYPES = {
    'case_scopes': Scope, 'ads': Ad, 'delivery_report': Delivery,
    'outcome_reports': OutcomeSnapshot, 'secondary_reports': SecondarySnapshot,
    'ad_limits': Limit, 'ab_tests': Comparison, 'video_segment_metrics': VideoSegment,
}
DATE_FIELDS = {'as_of', 'decision_deadline', 'delivery_date', 'reported_on', 'settles_on', 'effective_on'}
DECIMAL_FIELDS = {'budget_usd', 'outcome_value_usd', 'incentive_cost_usd', 'secondary_limit_pct', 'spend_usd', 'max_spend_usd'}


def typed_record(record_type, raw, provenance):
    provenance = replace(provenance, raw_fields=tuple((k, None if v is None else str(v)) for k, v in raw.items()))
    expected = {f.name for f in fields(record_type)} - {'source'}
    if set(raw) != expected:
        raise DataError(f'{provenance}: fields differ, missing={expected-set(raw)}, extra={set(raw)-expected}')
    values = {}
    try:
        for name, value in raw.items():
            if value is None or value == '':
                value = None if name in DATE_FIELDS | DECIMAL_FIELDS else value
            if value is not None and name in DATE_FIELDS:
                value = source_date(value)
            if value is not None and name in DECIMAL_FIELDS:
                value = decimal_value(value)
            annotation = record_type.__annotations__[name]
            allowed = get_args(annotation) or (annotation,)
            if type(value) not in allowed:
                raise DataError(f'{name}: expected {annotation}, received {value!r}')
            if name.endswith('_id') and value == '':
                raise DataError(f'{name}: empty identifier')
            if type(value) is int and value < 0:
                raise DataError(f'{name}: negative count')
            if name in DECIMAL_FIELDS and value is not None and value < 0:
                raise DataError(f'{name}: negative amount/rate')
            values[name] = value
        result = record_type(source=provenance, **values)
        validate_record(result)
        return result
    except (ValueError, TypeError, ArithmeticError) as error:
        raise DataError(f'{provenance.path} [{provenance.source_id}]: {error}') from error


def validate_record(record):
    if isinstance(record, Request):
        if record.objective not in {'cost_per_outcome', 'net_value', 'max_confirmed_outcomes'}:
            raise DataError('Unknown objective')
        if record.secondary_operator not in {'<=', '>='} or record.secondary_limit_pct > 100:
            raise DataError('Invalid secondary threshold')
        if record.decision_deadline < record.as_of:
            raise DataError('Deadline precedes cutoff')
    if isinstance(record, Scope):
        if record.eligible not in {0, 1, None}:
            raise DataError('Invalid eligibility')
        if record.case_id is None and (record.eligible is not None or record.max_spend_usd is not None):
            raise DataError('Peer scope must have NULL eligibility and cap')
        if record.case_id is not None and record.eligible is None:
            raise DataError('Case-owned scope needs explicit eligibility')
    if isinstance(record, Limit) and record.max_spend_usd is None and record.remaining_capacity is None:
        raise DataError('Limit needs spend or capacity')
    if isinstance(record, Ad) and record.ad_source not in {'campaign', 'peer'}:
        raise DataError('Unknown ad_source')
    if isinstance(record, OutcomeSnapshot) and record.stage not in {'funnel', 'outcome'}:
        raise DataError('Unknown outcome stage')
    if isinstance(record, SecondarySnapshot):
        if record.numerator is not None and (record.denominator is None or record.numerator > record.denominator):
            raise DataError('Invalid secondary counts')
    if isinstance(record, (OutcomeSnapshot, SecondarySnapshot)) and record.settles_on is not None:
        count = record.count if isinstance(record, OutcomeSnapshot) else record.numerator
        if count is not None or record.settles_on < record.reported_on:
            raise DataError('Invalid pending/settlement representation')
    if isinstance(record, VideoSegment):
        if record.segment_end_ms <= record.segment_start_ms or record.playbacks_at_end > record.playbacks_at_start:
            raise DataError('Invalid video bounds/counts')


def check_delivery_ownership(request, scope, ad, delivery, expected_source='campaign'):
    errors = []
    if delivery.scope_id != scope.scope_id or delivery.ad_id != ad.ad_id:
        errors.append('delivery/ad/scope key mismatch')
    if ad.campaign_id != request.campaign_id or ad.ad_source != expected_source:
        errors.append('campaign or ad_source mismatch')
    expected_case = request.case_id if expected_source == 'campaign' else None
    if scope.case_id != expected_case:
        errors.append('scope ownership mismatch')
    if errors:
        raise DataError(f'{delivery.delivery_id}: ' + ', '.join(errors))


class Repository:
    def __init__(self, root=None, dataset=None):
        self.root = Path(root or Path(__file__).resolve().parents[2]).resolve()
        self.dataset = Path(dataset).resolve() if dataset else self.root / 'dataset'
        self.db = Database(self.dataset)
        self.requests = []
        for filename in ('marketing_requests.csv', 'sample_marketing_requests.csv'):
            path = self.dataset / filename
            with path.open(encoding='utf-8', newline='') as stream:
                reader = csv.DictReader(stream)
                seen = set()
                for number, row in enumerate(reader, 2):
                    case_id = row.get('case_id')
                    if not case_id or case_id in seen:
                        raise DataError(f'{path}:{number}: missing/duplicate case_id {case_id}')
                    seen.add(case_id)
                    provenance = Provenance(str(path), case_id, filename, number)
                    self.requests.append(typed_record(Request, row, provenance))
        self.tables = {}
        for table, record_type in RECORD_TYPES.items():
            records = []
            for row in self.db.rows(table):
                key = row.get('report_id', row.get('limit_id', row.get('segment_report_id')))
                if key is None:
                    key = row.get('delivery_id', row.get('scope_id', row.get('ad_id')))
                if table == 'ab_tests':
                    key = '/'.join(row[k] for k in ('comparison_id', 'arm_id', 'delivery_id'))
                provenance = Provenance(str(self.dataset / TABLES[table]), key, table)
                records.append(typed_record(record_type, row, provenance))
            self.tables[table] = records
        self.briefs = {}
        for path in sorted((self.dataset / 'campaign_briefs').glob('*.md')):
            text = path.read_text(encoding='utf-8')
            identifiers = re.findall(r'\*\*Campaign ID\*\* `(campaign_\d+)`', text)
            if len(identifiers) != 1 or identifiers[0] in self.briefs:
                raise DataError(f'{path}: ambiguous/missing campaign ID')
            campaign_id = identifiers[0]
            self.briefs[campaign_id] = Brief(campaign_id, text, source=Provenance(str(path), campaign_id, 'brief'))
        self.validate_relationships()

    def request(self, case_id, request_file=None):
        matches = [r for r in self.requests if r.case_id == case_id and (request_file is None or r.source.table == request_file)]
        if len(matches) != 1:
            raise DataError(f'{case_id}: expected one request, found {len(matches)}. Supply --request-file for overlapping namespaces.')
        return matches[0]

    def validate_relationships(self):
        scope_map = {s.scope_id: s for s in self.tables['case_scopes']}
        ad_map = {a.ad_id: a for a in self.tables['ads']}
        delivery_map = {d.delivery_id: d for d in self.tables['delivery_report']}
        for table, attribute in [('case_scopes', 'scope_id'), ('ads', 'ad_id'), ('delivery_report', 'delivery_id')]:
            counts = Counter(getattr(r, attribute) for r in self.tables[table])
            if any(n != 1 for n in counts.values()):
                raise DataError(f'{table}: duplicate primary keys')
        for request in self.requests:
            if request.campaign_id not in self.briefs:
                raise DataError(f'{request.case_id}: missing brief {request.campaign_id}')
        for scope in scope_map.values():
            if scope.case_id is not None and not any(r.case_id == scope.case_id for r in self.requests):
                raise DataError(f'{scope.scope_id}: unknown case {scope.case_id}')
        for delivery in delivery_map.values():
            if delivery.scope_id not in scope_map or delivery.ad_id not in ad_map:
                raise DataError(f'{delivery.delivery_id}: orphan scope/ad')
            scope, ad = scope_map[delivery.scope_id], ad_map[delivery.ad_id]
            if scope.case_id is not None:
                owners = [r for r in self.requests if r.case_id == scope.case_id]
                if len({r.campaign_id for r in owners}) != 1:
                    raise DataError(f'{scope.scope_id}: request namespaces disagree on campaign ownership')
                check_delivery_ownership(owners[0], scope, ad, delivery)
            elif ad.ad_source != 'peer':
                raise DataError(f'{delivery.delivery_id}: NULL-case scope has campaign-source ad')
        for table in ('outcome_reports', 'secondary_reports', 'ab_tests', 'video_segment_metrics'):
            for record in self.tables[table]:
                if record.delivery_id not in delivery_map:
                    raise DataError(f'{record.source.source_id}: orphan delivery')
        for limit in self.tables['ad_limits']:
            if limit.scope_id not in scope_map or limit.ad_id not in ad_map:
                raise DataError(f'{limit.limit_id}: orphan scope/ad')

    def case_records(self, request):
        scopes = [s for s in self.tables['case_scopes'] if s.case_id == request.case_id]
        scope_ids = {s.scope_id for s in scopes}
        deliveries = [d for d in self.tables['delivery_report'] if d.scope_id in scope_ids]
        delivery_ids = {d.delivery_id for d in deliveries}
        ads = [a for a in self.tables['ads'] if a.campaign_id == request.campaign_id]
        peer_ids = {a.ad_id for a in ads if a.ad_source == 'peer'}
        peer_deliveries = [d for d in self.tables['delivery_report'] if d.ad_id in peer_ids]
        related_ids = delivery_ids | {d.delivery_id for d in peer_deliveries}
        peer_scope_ids = {d.scope_id for d in peer_deliveries}
        peer_scopes = [s for s in self.tables['case_scopes'] if s.scope_id in peer_scope_ids]
        result = {'peer_scopes': peer_scopes, 'request': request, 'brief': self.briefs[request.campaign_id], 'scopes': scopes,
                  'ads': ads, 'deliveries': deliveries, 'peer_deliveries': peer_deliveries}
        for table in ('outcome_reports', 'secondary_reports', 'ab_tests', 'video_segment_metrics'):
            result[table] = [r for r in self.tables[table] if r.delivery_id in related_ids]
        result['ad_limits'] = [l for l in self.tables['ad_limits'] if l.scope_id in scope_ids]
        return result
