"""Sample-plan oracle access and reporting, used only by the calibration command/tests."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
import csv
import json
from campaign_agent.cli import inspect_case, source_registry
from campaign_agent.constraints import ReviewedFact, SourceSpan
from campaign_agent.metrics import ContributionTerms, ratio_value
from campaign_agent.models import DataError, json_text


def sample_plans(dataset):
    path = dataset / 'sample_output.csv'
    result = {}
    with path.open(encoding='utf-8', newline='') as stream:
        for number, row in enumerate(csv.DictReader(stream), 2):
            case_id = row['case_id']
            if case_id in result:
                raise DataError(f'{path}:{number}: duplicate sample plan {case_id}')
            row = dict(row)
            for field in row:
                if field.endswith('_json'):
                    row[field] = json.loads(row[field], parse_float=Decimal)
            row['unallocated_budget_usd'] = Decimal(row['unallocated_budget_usd'])
            result[case_id] = row
    return result


def numeric_check(label, actual, expected, tolerance=Decimal(0)):
    if actual is None or expected is None:
        passed = actual is None and expected is None
    else:
        # Fraction conversion ensures recurring Decimals are never used to decide equality.
        passed = abs(Fraction(actual) - Fraction(expected)) <= Fraction(tolerance)
    return {'label': label, 'actual': actual, 'sample': expected, 'tolerance': tolerance,
            'status': 'passed' if passed else 'failed'}


def metric_checks(label, metric, expected):
    tolerance = Decimal(0)
    if metric.name != 'net_value' and metric.exact_ratio is not None and metric.exact_ratio.denominator != 1:
        tolerance = Decimal('0.005')  # supplied sample ratios displayed to at most two decimals
    actual = metric.exact_ratio if metric.exact_ratio is not None else metric.value
    checks = [numeric_check(label + '.value', actual, expected['value'], tolerance)]
    checks.append({'label': label + '.status', 'actual': metric.status, 'sample': expected['status'],
                   'status': 'passed' if metric.status == expected['status'] else 'failed'})
    if 'meets_limit' in expected:
        checks.append({'label': label + '.meets_limit', 'actual': metric.meets_limit,
                       'sample': expected['meets_limit'],
                       'status': 'passed' if metric.meets_limit == expected['meets_limit'] else 'failed'})
        checks.append(numeric_check(label + '.limit', metric.operands['limit_pct'], expected['limit']))
        checks.append({'label': label + '.operator', 'actual': metric.operands['operator'],
                       'sample': expected['operator'],
                       'status': 'passed' if metric.operands['operator'] == expected['operator'] else 'failed'})
        for field in ('numerator', 'denominator'):
            if field in expected:
                checks.append(numeric_check(label + '.' + field, metric.operands[field], expected[field]))
    return checks


def calibration_case(repository, request, plan):
    terms = None
    resolutions = []
    if request.objective == 'net_value':
        if request.outcome_value_usd is None:
            raise DataError(f'{request.case_id}: no resolved structured contribution for this calibration')
        # Explicit calibration interpretation of the stated retained-order value.
        # This is never a production default and is independent of sample metric values.
        registry = source_registry([request, repository.briefs[request.campaign_id]])
        span_sources = []
        for record, field in [(request, 'outcome_value_usd'), (request, 'question'), (repository.briefs[request.campaign_id], 'text')]:
            key = (record.source.path, record.source.source_id, field)
            quote = registry[key]
            span_sources.append(SourceSpan(*key, quote, 0, len(quote)))
        fact = ReviewedFact({'unit_contribution': request.outcome_value_usd,
                             'incentive': request.incentive_cost_usd,
                             'incentive_already_included': request.incentive_cost_usd is None},
                            tuple(span_sources), 'Reviewed effective retained-order value for sample calibration.')
        terms = ContributionTerms.from_fact(fact, registry)
        resolutions.append({
            'kind': 'contribution_terms', 'terms': terms,
            'source_path': request.source.path, 'source_field': 'outcome_value_usd',
            'source_quote': str(request.outcome_value_usd),
            'interpretation': 'For this sample calibration, the stated retained-order value is effective '
                              'unit contribution under the brief net-contribution objective. No additional '
                              'incentive deduction is introduced for the blank field. Blank remains None. '
                              'Production inspection requires explicit contribution/incentive resolution.',
        })
    inspection = inspect_case(repository, request, terms)
    checks = []
    if inspection['issues']:
        return {'case_id': request.case_id, 'status': 'blocked', 'issues': inspection['issues'],
                'checks': [], 'inspection': inspection}
    by_pair = {}
    for item in inspection['deliveries']:
        delivery = item['delivery']
        by_pair.setdefault((delivery.scope_id, delivery.ad_id), []).append(item)
    normalized = sorted(plan['decision_metrics_json'], key=lambda x: (x['scope']['scope_id'], x['ad_variant_id']))
    for sample in normalized:
        key = (sample['scope']['scope_id'], sample['ad_variant_id'])
        items = by_pair.get(key, [])
        if len(items) != 1:
            raise DataError(f'{request.case_id} {key}: sample metric needs explicit pooling resolution, deliveries={len(items)}')
        item = items[0]
        primary = sample['primary']['name']
        if primary not in item['metrics']:
            raise DataError(f'{request.case_id} {key}: unavailable primary {primary}')
        label = '/'.join(key)
        checks.extend(metric_checks(label + '.primary', item['metrics'][primary], sample['primary']))
        checks.extend(metric_checks(label + '.secondary', item['metrics']['secondary'], sample['secondary']))
        for field, operand in [('spend_usd', 'spend_usd'), ('qualifying_outcomes', 'qualifying_outcomes')]:
            if field in sample:
                checks.append(numeric_check(label + '.' + field, item['metrics']['cost_per_outcome'].operands[operand], sample[field]))
    allocations = sorted(plan['allocations_json'], key=lambda a: (a['scope']['scope_id'], a['ad_variant_id']))
    total = sum((Decimal(str(a['allocation_usd'])) for a in allocations), Decimal(0))
    checks.append(numeric_check('sample-plan budget accounting', total + plan['unallocated_budget_usd'], request.budget_usd))
    derived = []
    for item in inspection['deliveries']:
        delivery = item['delivery']
        metric = item['metrics'].get('net_value')
        if metric and metric.exact_ratio is not None and delivery.spend_usd:
            exact = metric.exact_ratio / Fraction(delivery.spend_usd)
            derived.append({'delivery_id': delivery.delivery_id, 'name': 'historical_net_contribution_per_ad_dollar',
                            'exact_ratio': exact, 'value': ratio_value(exact.numerator, exact.denominator),
                            'evidence_ids': metric.evidence_ids, 'sample_assertion': 'omitted unless numerically structured in sample'})
    for segment in inspection['records']['video_segment_metrics']:
        if segment.reported_on <= request.as_of and segment.cta_clicks is not None and segment.playbacks_at_start:
            exact = Fraction(100 * segment.cta_clicks, segment.playbacks_at_start)
            derived.append({'delivery_id': segment.delivery_id, 'name': 'segment_cta_clicks_per_100_start_playbacks',
                            'segment_report_id': segment.segment_report_id, 'start_ms': segment.segment_start_ms,
                            'end_ms': segment.segment_end_ms, 'exact_ratio': exact,
                            'value': ratio_value(exact.numerator, exact.denominator),
                            'sample_assertion': 'sample narrative is not a structured numeric metric'})
    return {'case_id': request.case_id, 'status': 'failed' if any(c['status'] == 'failed' for c in checks) else 'passed',
            'request_source': request.source, 'budget_usd': request.budget_usd,
            'sample_plan_check': {'label': 'Supplied sample plan, optimizer not implemented',
                                  'allocations': allocations, 'allocation_total_usd': total,
                                  'unallocated_budget_usd': plan['unallocated_budget_usd']},
            'explicit_calibration_resolutions': resolutions, 'checks': checks,
            'independently_computed': inspection['deliveries'], 'additional_metrics': derived,
            'unresolved_constraints': [e for e in inspection['constraint_ledger'] if e.resolution != 'resolved']}


def run_calibration(repository, case_ids, report_dir):
    report_dir = Path(report_dir).resolve()
    if report_dir == repository.dataset or repository.dataset in report_dir.parents:
        raise DataError('Calibration reports must be outside dataset/')
    if len(case_ids) != len(set(case_ids)):
        raise DataError('Duplicate calibration case IDs')
    plans = sample_plans(repository.dataset)
    cases = []
    for case_id in sorted(case_ids):
        try:
            request = repository.request(case_id, 'sample_marketing_requests.csv')
            if case_id not in plans:
                raise DataError(f'{case_id}: missing sample plan')
            cases.append(calibration_case(repository, request, plans[case_id]))
        except DataError as error:
            cases.append({'case_id': case_id, 'status': 'blocked', 'issues': [str(error)], 'checks': []})
    statuses = [c['status'] for c in cases]
    status = 'failed' if 'failed' in statuses else 'blocked' if 'blocked' in statuses else 'passed'
    report = {'status': status, 'scope': 'M1 independent sample metrics and supplied-plan budget checks',
              'rounding_rule': 'Exact operands and Fraction comparisons. Nonintegral sample ratios allow absolute '
                               'display tolerance 0.005 (two decimal places). Integral ratios and net values use exact comparison.',
              'cases': cases,
              'check_counts': {s: sum(c['status'] == s for case in cases for c in case['checks']) for s in ('passed', 'failed', 'blocked')},
              'case_counts': {s: statuses.count(s) for s in ('passed', 'failed', 'blocked')}}
    report_dir.mkdir(parents=True, exist_ok=True)
    (report_dir / 'calibration.json').write_text(json_text(report), encoding='utf-8', newline='\n')
    lines = ['# M1 calibration', '', report['scope'], '', 'Status ' + status, '', report['rounding_rule'], '',
             '| Case | Budget | Sample allocation total | Sample unallocated | Result |', '| --- | --- | --- | --- | --- |']
    for case in cases:
        plan = case.get('sample_plan_check', {})
        lines.append(f"| {case['case_id']} | {case.get('budget_usd')} | {plan.get('allocation_total_usd')} | {plan.get('unallocated_budget_usd')} | {case['status']} |")
    lines.extend(['', 'The optimizer is a later milestone. These allocations are supplied sample plans.', ''])
    for case in cases:
        lines.extend(['## ' + case['case_id'], '', '```json', json_text(case).rstrip(), '```', ''])
    (report_dir / 'calibration.md').write_text('\n'.join(lines), encoding='utf-8', newline='\n')
    return report


if __name__ == '__main__':
    import argparse
    from campaign_agent.loaders import Repository
    parser = argparse.ArgumentParser(description='Test-only M1 sample calibration')
    parser.add_argument('--case-ids', nargs='+', required=True)
    parser.add_argument('--report-dir', type=Path, required=True)
    args = parser.parse_args()
    report = run_calibration(Repository(), args.case_ids, args.report_dir)
    print(json_text(report))
    raise SystemExit(0 if report['status'] == 'passed' else 1)
