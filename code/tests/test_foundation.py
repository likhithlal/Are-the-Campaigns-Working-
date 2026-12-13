import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dataclasses import replace
from datetime import date
from decimal import Decimal
from fractions import Fraction
import json
import sqlite3
import tempfile
import unittest

from campaign_agent.constraints import ReviewedFact, Applicability, ConstraintEntry, ConstraintKind, Resolution, SourceSpan, TypedValue
from campaign_agent.db import Database, connect_readonly
from campaign_agent.loaders import Repository, check_delivery_ownership
from campaign_agent.metrics import ContributionTerms, PoolingAssertion, PoolMember, cpa, net_value, pooled_cpa, secondary_percentage
from campaign_agent.models import Ad, DataError, Delivery, Limit, OutcomeSnapshot, Provenance, Scope, SecondarySnapshot, Status, json_text, source_date
from campaign_agent.snapshots import MeasurementSelector, resolve_unambiguous_stream, select_limit, select_snapshot
from tests.calibration import run_calibration

D = Decimal
CUTOFF = date(2026, 6, 5)
SOURCE = Provenance('/fixture/input', 'fixture', 'fixture')


def outcome(report_id='r1', count=10, reported_on=date(2026, 6, 1), definition=None):
    return OutcomeSnapshot(report_id, 'd1', 'success', 'outcome', count, reported_on, None, definition, source=SOURCE)


def secondary(report_id='s1', numerator=1, denominator=20, window=7, reported_on=date(2026, 6, 1)):
    return SecondarySnapshot(report_id, 'd1', 'quality', numerator, denominator, window, reported_on, None, source=SOURCE)


def selector(definitions=(None,), window=None, resolved=True, status=Status.CONFIRMED):
    return MeasurementSelector('d1', 'quality' if window is not None else 'success', 'assigned cohort',
                               definitions, window, resolved, 'Explicit fixture definition and cohort.', ('brief',), status,
                               stream_type='secondary' if window is not None else 'outcome',
                               stage=None if window is not None else 'outcome')


def proof_for(members, compatibility='matched'):
    text = 'Signed disjoint assignment roster for these delivery IDs.'
    span = SourceSpan('/fixture', 'roster', 'text', text, 0, len(text))
    fact = ReviewedFact({'disjoint': True, 'delivery_ids': [m.delivery_id for m in members],
                         'compatibility_key': compatibility}, (span,), 'Reviewed mutually exclusive subjects.')
    return PoolingAssertion(fact, (((span.path, span.source_id, span.field), text),))


def contribution_for(unit, incentive, included):
    text = 'Signed unit contributions 30 and 26, incentive 4. Inclusion reviewed.'
    span = SourceSpan('/fixture', 'terms', 'text', text, 0, len(text))
    fact = ReviewedFact({'unit_contribution': unit, 'incentive': incentive,
                         'incentive_already_included': included}, (span,), 'Reviewed incentive treatment.')
    return ContributionTerms.from_fact(fact, {(span.path, span.source_id, span.field): text})


class SnapshotTests(unittest.TestCase):
    def test_latest_pending_supersedes_numeric(self):
        rows = [outcome(), outcome('r2', None, CUTOFF)]
        selected = select_snapshot(rows, CUTOFF, selector())
        self.assertEqual(selected.selected.report_id, 'r2')
        self.assertEqual(selected.status, Status.PENDING)

    def test_secondary_pending_supersedes_numeric(self):
        rows = [secondary(), secondary('s2', None, reported_on=CUTOFF)]
        selected = select_snapshot(rows, CUTOFF, selector(window=7))
        self.assertEqual(selected.selected.report_id, 's2')
        self.assertEqual(selected.status, Status.PENDING)

    def test_downward_restatement(self):
        selected = select_snapshot([outcome(), outcome('r2', 3, CUTOFF)], CUTOFF, selector())
        self.assertEqual(selected.selected.count, 3)

    def test_future_excluded_and_cutoff_inclusive(self):
        rows = [outcome('r0', 5, CUTOFF), outcome('future', 100, date(2026, 6, 6))]
        selected = select_snapshot(rows, CUTOFF, selector())
        self.assertEqual(selected.selected.count, 5)
        self.assertEqual(selected.excluded[0].source_id, 'future')

    def test_explicit_definition(self):
        rows = [outcome(definition='signed seven-day'), outcome('rolling', 100, CUTOFF, 'rolling fourteen-day')]
        selected = select_snapshot(rows, CUTOFF, selector(('signed seven-day',)))
        self.assertEqual(selected.selected.report_id, 'r1')
        self.assertIn('definition', selected.excluded[0].reason)

    def test_explicit_secondary_window(self):
        rows = [secondary(window=7), secondary('short', 0, window=3, reported_on=CUTOFF)]
        self.assertEqual(select_snapshot(rows, CUTOFF, selector(window=7)).selected.report_id, 's1')

    def test_ambiguous_definitions_fail(self):
        with self.assertRaisesRegex(DataError, 'ambiguous'):
            resolve_unambiguous_stream([outcome(), outcome('r2', definition='other')], 'd1', 'success', CUTOFF, ('brief',))

    def test_ambiguous_windows_fail(self):
        with self.assertRaisesRegex(DataError, 'ambiguous'):
            resolve_unambiguous_stream([secondary(), secondary('s2', window=3)], 'd1', 'quality', CUTOFF, ('brief',), True)

    def test_unresolved_selector_fails(self):
        with self.assertRaisesRegex(DataError, 'unresolved'):
            select_snapshot([outcome()], CUTOFF, selector(resolved=False))

    def test_pending_zero_and_absence_distinct(self):
        pending = select_snapshot([outcome(count=None)], CUTOFF, selector())
        zero = select_snapshot([outcome(count=0)], CUTOFF, selector())
        absent = select_snapshot([], CUTOFF, selector())
        self.assertEqual((pending.status, zero.status, absent.status), (Status.PENDING, Status.CONFIRMED, Status.UNAVAILABLE))
        self.assertEqual(zero.selected.count, 0)
        self.assertIsNone(absent.selected)

    def test_settlement_forecast_does_not_confirm(self):
        row = replace(outcome(count=None), settles_on=date(2026, 6, 2))
        self.assertEqual(select_snapshot([row], CUTOFF, selector()).status, Status.PENDING)

    def test_conflicting_tie_fails(self):
        with self.assertRaisesRegex(DataError, 'Conflicting'):
            select_snapshot([outcome(), outcome('r2', 11)], CUTOFF, selector())

    def test_identical_tie_stable(self):
        rows = [outcome('z'), outcome('a')]
        self.assertEqual(select_snapshot(rows, CUTOFF, selector()).selected.report_id, 'a')
        self.assertEqual(select_snapshot(list(reversed(rows)), CUTOFF, selector()).selected.report_id, 'a')

    def test_partial_status_preserved(self):
        self.assertEqual(select_snapshot([outcome()], CUTOFF, selector(status=Status.PARTIAL_WINDOW)).status, Status.PARTIAL_WINDOW)

    def test_mixed_stream_rejected(self):
        with self.assertRaisesRegex(DataError, 'wrong delivery'):
            select_snapshot([replace(outcome(), delivery_id='other')], CUTOFF, selector())

    def test_latest_secondary_can_move_to_a_worse_rate(self):
        rows = [secondary(numerator=0), secondary('s2', 5, reported_on=CUTOFF)]
        selection = select_snapshot(rows, CUTOFF, selector(window=7))
        metric = secondary_percentage(selection.selected.numerator, selection.selected.denominator,
                                      '<=', 10, selection.status)
        self.assertFalse(metric.meets_limit)

    def test_timestamp_rejected_without_timezone_policy(self):
        with self.assertRaisesRegex(DataError, 'Timestamp'):
            source_date('2026-06-05T12:00:00Z')


class MetricTests(unittest.TestCase):
    def test_cpa_operands_and_exact_ratio(self):
        result = cpa(D('80'), 19, Status.CONFIRMED, ('d', 'r'))
        self.assertEqual(result.exact_ratio, Fraction(80, 19))
        self.assertEqual(result.evidence_ids, ('d', 'r'))

    def test_zero_outcomes_retain_spend(self):
        result = cpa(D(10), 0, Status.CONFIRMED)
        self.assertIsNone(result.value)
        self.assertEqual(result.status, Status.CONFIRMED)
        self.assertEqual(result.operands, {'spend_usd': D(10), 'qualifying_outcomes': 0})

    def test_unknown_and_pending_cpa_distinct(self):
        self.assertEqual(cpa(10, None, Status.PENDING).status, Status.PENDING)
        self.assertEqual(cpa(10, None, Status.UNAVAILABLE).status, Status.UNAVAILABLE)

    def test_pooled_cpa_sums_operands(self):
        members = [PoolMember('d1', cpa(100, 10, Status.CONFIRMED), 'matched'),
                   PoolMember('d2', cpa(10, 10, Status.CONFIRMED), 'matched')]
        self.assertEqual(pooled_cpa(members, 'matched', proof_for(members)).exact_ratio, Fraction(11, 2))

    def test_pooling_rejects_incompatible(self):
        member = PoolMember('d1', cpa(100, 10, Status.CONFIRMED), 'different')
        with self.assertRaisesRegex(DataError, 'Incompatible'):
            pooled_cpa([member], 'matched', ('roster',))

    def test_pooling_rejects_pending_and_duplicates(self):
        member = PoolMember('d1', cpa(100, None, Status.PENDING), 'matched')
        with self.assertRaises(DataError):
            pooled_cpa([member], 'matched', ('roster',))
        with self.assertRaises(DataError):
            pooled_cpa([member, member], 'matched', ('roster',))

    def test_both_threshold_equalities_pass(self):
        for operator in ('<=', '>='):
            with self.subTest(operator=operator):
                self.assertTrue(secondary_percentage(1, 8, operator, D('12.5'), Status.CONFIRMED).meets_limit)

    def test_unrounded_threshold(self):
        result = secondary_percentage(1, 3, '<=', D('33.333333333333333333333333333333333333333333333333'), Status.CONFIRMED)
        self.assertFalse(result.meets_limit)

    def test_zero_denominator_unavailable(self):
        result = secondary_percentage(0, 0, '<=', 10, Status.CONFIRMED)
        self.assertIsNone(result.value)
        self.assertIsNone(result.meets_limit)
        self.assertEqual(result.status, Status.UNAVAILABLE)

    def test_unknown_denominator_unavailable(self):
        self.assertEqual(secondary_percentage(None, None, '<=', 10, Status.PENDING).status, Status.UNAVAILABLE)

    def test_partial_and_projected_do_not_authorize(self):
        for status in (Status.PARTIAL_WINDOW, Status.PROJECTED):
            result = secondary_percentage(1, 100, '<=', 10, status)
            self.assertEqual(result.status, status)
            self.assertIsNone(result.meets_limit)

    def test_net_value_incentive_once(self):
        separate = contribution_for(D(30), D(4), False)
        included = contribution_for(D(26), D(4), True)
        self.assertEqual(net_value(61, 15, separate, Status.CONFIRMED).exact_ratio, 329)
        self.assertEqual(net_value(61, 15, included, Status.CONFIRMED).exact_ratio, 329)

    def test_unknown_incentive_not_zero(self):
        with self.assertRaisesRegex(DataError, 'unknown'):
            net_value(10, 2, ContributionTerms(D(26), None, False, True, ('terms',)), Status.CONFIRMED)

    def test_pooling_preserves_large_decimal_operands(self):
        amounts = [D('123456789012345678901234567890.01'), D('.02')]
        members = [PoolMember(str(i), cpa(value, 1, Status.CONFIRMED), 'same') for i, value in enumerate(amounts)]
        result = pooled_cpa(members, 'same', proof_for(members, 'same'))
        self.assertEqual(result.operands['spend_usd'], D('123456789012345678901234567890.03'))
        self.assertEqual(result.exact_ratio, sum(map(Fraction, amounts)) / 2)

    def test_json_decimal_is_lossless_and_null_valid(self):
        encoded = json_text(cpa(10, None, Status.PENDING))
        self.assertIsNone(json.loads(encoded)['value'])
        self.assertEqual(json.loads(encoded)['operands']['spend_usd'], '10')


class DatabaseAndRelationshipTests(unittest.TestCase):
    def test_readonly_rejects_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'test.sqlite'
            connection = sqlite3.connect(path)
            connection.execute('create table example(id integer)')
            connection.commit()
            connection.close()
            connection = connect_readonly(path)
            self.addCleanup(connection.close)
            self.assertEqual(connection.execute('pragma query_only').fetchone()[0], 1)
            with self.assertRaises(sqlite3.OperationalError):
                connection.execute('insert into example values (1)')

    def test_missing_database_not_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'missing.sqlite'
            with self.assertRaisesRegex(DataError, 'Missing'):
                connect_readonly(path)
            self.assertFalse(path.exists())

    def test_identifier_allowlist(self):
        with self.assertRaisesRegex(DataError, 'Unknown table'):
            Database('/unused').rows('ads; drop table ads')

    def test_filter_values_are_bound_and_columns_allowlisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ads.sqlite'
            connection = sqlite3.connect(path)
            connection.execute('create table ads(ad_id text)')
            connection.execute('insert into ads values (?)', ('safe',))
            connection.commit()
            connection.close()
            database = Database(tmp)
            self.assertEqual(database.rows('ads', ad_id="safe' OR 1=1 --"), [])
            self.assertEqual(database.rows('ads', ad_id='safe'), [{'ad_id': 'safe'}])
            with self.assertRaisesRegex(DataError, 'unknown filter'):
                database.rows('ads', **{'unknown_column': 'safe'})

    def test_limits_exclude_future_dates(self):
        current = Limit('l1', 's1', 'a1', D(55), None, date(2026, 6, 1), date(2026, 6, 1), 'signed', source=SOURCE)
        future_effective = replace(current, limit_id='l2', effective_on=date(2026, 6, 6))
        future_published = replace(current, limit_id='l3', reported_on=date(2026, 6, 6))
        result = select_limit([current, future_effective, future_published], CUTOFF, 's1', 'a1')
        self.assertEqual(result.selected.limit_id, 'l1')
        self.assertEqual(len(result.excluded), 2)

    def test_conflicting_limit_tie(self):
        row = Limit('l1', 's1', 'a1', D(55), None, CUTOFF, CUTOFF, 'signed', source=SOURCE)
        with self.assertRaisesRegex(DataError, 'Conflicting'):
            select_limit([row, replace(row, limit_id='l2', max_spend_usd=D(65))], CUTOFF, 's1', 'a1')

    def test_wrong_case_and_peer_confusion(self):
        request = type('RequestFixture', (), {'case_id': 'c1', 'campaign_id': 'campaign'})()
        scope = Scope('s1', 'other', 'US', 'city', 'audience', 'Facebook', 'feed', None, None, None, None, 1, None, source=SOURCE)
        ad = Ad('a1', 'campaign', None, None, '', 'campaign', 'brand', source=SOURCE)
        delivery = Delivery('d1', 's1', CUTOFF, 100, 10, None, None, D(10), 'a1', source=SOURCE)
        with self.assertRaisesRegex(DataError, 'ownership'):
            check_delivery_ownership(request, scope, ad, delivery)
        with self.assertRaisesRegex(DataError, 'ad_source'):
            check_delivery_ownership(request, replace(scope, case_id='c1'), replace(ad, ad_source='peer'), delivery)

    def test_repeated_batches_preserve_ids(self):
        first = Delivery('d1', 's1', CUTOFF, 100, 10, None, None, D(10), 'a1', source=SOURCE)
        second = replace(first, delivery_id='d2')
        self.assertEqual(len({d.delivery_id: d for d in [first, second]}), 2)


class LedgerTests(unittest.TestCase):
    def entry(self, quote='Cap $55', value=D(55)):
        span = SourceSpan('/fixture', 'limit', 'reason', quote, 0, len(quote))
        return ConstraintEntry('entry', ConstraintKind.AD_CAP, TypedValue('decimal', value, 'USD'),
                               Applicability('case'), span, Resolution.RESOLVED, 'Signed cap.')

    def test_valid_span_and_numeric_value(self):
        self.entry().validate({('/fixture', 'limit', 'reason'): 'Cap $55'})

    def test_original_numeric_spelling_is_preserved(self):
        from campaign_agent.constraints import field_entry
        from campaign_agent.cli import source_registry
        provenance = Provenance('/fixture', 'limit', 'ad_limits', raw_fields=(('max_spend_usd', '0055.00'),))
        record = Limit('limit', 'scope', 'ad', D('55.00'), None, CUTOFF, CUTOFF, 'signed', source=provenance)
        entry = field_entry(record, 'max_spend_usd', ConstraintKind.AD_CAP, 'decimal', 'USD', Applicability('case'))
        self.assertEqual(entry.source.quote, '0055.00')
        entry.validate(source_registry([record]))

    def test_span_mismatch_caught(self):
        with self.assertRaisesRegex(DataError, 'span mismatch'):
            self.entry().validate({('/fixture', 'limit', 'reason'): 'Cap $65'})

    def test_numeric_mismatch_caught(self):
        with self.assertRaisesRegex(DataError, 'numeric value'):
            self.entry(value=D(65)).validate({('/fixture', 'limit', 'reason'): 'Cap $55'})

    def test_numeric_span_with_comma_decimal_and_sentence_period(self):
        entry = self.entry(quote='Cap $1,200.50.', value=D('1200.50'))
        entry.validate({('/fixture', 'limit', 'reason'): 'Cap $1,200.50.'})

    def test_unicode_span_offsets(self):
        text = '🏠 Approved cap $55 today'
        start = text.index('$55')
        entry = replace(self.entry(), source=SourceSpan('/fixture', 'limit', 'reason', '$55', start, start + 3))
        entry.validate({('/fixture', 'limit', 'reason'): text})

    def test_publication_metadata_mismatch(self):
        entry = replace(self.entry(), published_on=CUTOFF)
        with self.assertRaisesRegex(DataError, 'reported_on differs'):
            entry.validate({('/fixture', 'limit', 'reason'): 'Cap $55',
                            ('/fixture', 'limit', 'reported_on'): '2026-06-01'})

    def test_unresolved_entry_is_serializable(self):
        entry = replace(self.entry(), value=None, resolution=Resolution.UNRESOLVED)
        entry.validate({('/fixture', 'limit', 'reason'): 'Cap $55'})
        self.assertEqual(json.loads(json_text(entry))['resolution'], 'unresolved')

    def test_typed_value_rejects_fake_decimal(self):
        with self.assertRaisesRegex(DataError, 'type mismatch'):
            self.entry(value='55').validate({('/fixture', 'limit', 'reason'): 'Cap $55'})


class RealDataCalibrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repository = Repository(Path(__file__).resolve().parents[2])
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.report = run_calibration(cls.repository, ['case_01', 'case_12', 'case_32', 'case_34', 'case_637'], Path(cls.temporary.name) / 'first')
        cls.cases = {c['case_id']: c for c in cls.report['cases']}

    def item(self, case_id, scope, ad):
        return next(i for i in self.cases[case_id]['independently_computed'] if i['delivery'].scope_id == scope and i['delivery'].ad_id == ad)

    def test_all_cases_pass_without_skips(self):
        self.assertEqual(self.report['status'], 'passed')
        self.assertEqual(self.report['case_counts'], {'passed': 5, 'failed': 0, 'blocked': 0})
        self.assertEqual(self.report['check_counts']['passed'], 154)
        self.assertTrue(all(c['checks'] for c in self.report['cases']))

    def test_handoff_sample_plan_accounting(self):
        expected = {
            'case_01': (180, 15, [('scope_110', 'ad_12', 55), ('scope_29', 'ad_13', 110)]),
            'case_12': (125, 0, [('scope_101', 'ad_53', 75), ('scope_46', 'ad_53', 50)]),
            'case_32': (40, 0, [('scope_123', 'ad_102', 40)]),
            'case_34': (0, 0, []),
            'case_637': (150, 30, [('scope_328', 'ad_139', 120)]),
        }
        for case_id, (budget, unallocated, allocations) in expected.items():
            with self.subTest(case_id=case_id):
                case = self.cases[case_id]
                self.assertEqual(case['budget_usd'], D(budget))
                self.assertEqual(case['sample_plan_check']['unallocated_budget_usd'], D(unallocated))
                observed = [(a['scope']['scope_id'], a['ad_variant_id'], a['allocation_usd']) for a in case['sample_plan_check']['allocations']]
                self.assertEqual(observed, allocations)

    def test_case_01_secondary_and_pending(self):
        boston = self.item('case_01', 'scope_110', 'ad_13')['metrics']['secondary']
        self.assertEqual((boston.operands['numerator'], boston.operands['denominator']), (3, 25))
        self.assertEqual(boston.value, D(12))
        self.assertFalse(boston.meets_limit)
        seattle = self.item('case_01', 'scope_29', 'ad_12')
        self.assertEqual(seattle['selections']['secondary'].selected.report_id, 'secondary-report_04')
        self.assertEqual(seattle['metrics']['secondary'].status, Status.PENDING)

    def test_case_12_contribution_and_ordering(self):
        midwest = self.item('case_12', 'scope_101', 'ad_53')['metrics']['net_value']
        northeast = self.item('case_12', 'scope_46', 'ad_53')['metrics']['net_value']
        self.assertEqual(midwest.operands['effective_unit_contribution'], D(26))
        self.assertEqual((midwest.exact_ratio, northeast.exact_ratio), (329, 343))
        self.assertGreater(midwest.exact_ratio / 61, northeast.exact_ratio / 73)
        self.assertLess(abs(midwest.exact_ratio / 61 - Fraction(D('5.39'))), Fraction(D('.005')))
        self.assertLess(abs(northeast.exact_ratio / 73 - Fraction(D('4.70'))), Fraction(D('.005')))
        self.assertEqual(self.item('case_12', 'scope_101', 'ad_53')['metrics']['secondary'].operands['limit_pct'], D(13))

    def test_case_32_costs_and_rate(self):
        self.assertEqual(self.item('case_32', 'scope_123', 'ad_102')['metrics']['cost_per_outcome'].exact_ratio, 2)
        self.assertEqual(self.item('case_32', 'scope_123', 'ad_101')['metrics']['cost_per_outcome'].exact_ratio, 3)
        self.assertEqual(self.item('case_32', 'scope_123', 'ad_102')['metrics']['secondary'].exact_ratio, 2)

    def test_case_34_segment_metrics_without_proposing_a_test(self):
        metrics = {r['segment_report_id']: r for r in self.cases['case_34']['additional_metrics']}
        self.assertEqual(metrics['video-segment_443']['exact_ratio'], Fraction(700, 980))
        self.assertEqual(metrics['video-segment_473']['exact_ratio'], Fraction(2900, 549))
        self.assertNotIn('comparisons_json', self.cases['case_34'])

    def test_case_637_current_cap_and_exact_rate(self):
        current = self.item('case_637', 'scope_328', 'ad_139')['limit'].selected
        self.assertEqual((current.limit_id, current.max_spend_usd), ('ad-limit_70', D(120)))
        alternative = self.item('case_637', 'scope_328', 'ad_142')['metrics']['secondary']
        self.assertEqual(alternative.exact_ratio, Fraction(25, 3))
        self.assertEqual(alternative.operands['limit_pct'], D(6))
        self.assertFalse(alternative.meets_limit)

    def test_real_data_repeated_batches_and_empty_scopes_preserved(self):
        deliveries = self.repository.tables['delivery_report']
        first = next(d for d in deliveries if d.delivery_id == 'delivery_574')
        second = next(d for d in deliveries if d.delivery_id == 'delivery_575')
        self.assertEqual((first.scope_id, first.ad_id, first.delivery_date), (second.scope_id, second.ad_id, second.delivery_date))
        self.assertNotEqual(first.delivery_id, second.delivery_id)
        request = self.repository.request('case_161')
        self.assertIn('scope_210', {s.scope_id for s in self.repository.case_records(request)['scopes']})

    def test_calibration_is_deterministic(self):
        again = run_calibration(self.repository, list(reversed(list(self.cases))), Path(self.temporary.name) / 'second')
        self.assertEqual(json_text(self.report), json_text(again))

    def test_repository_does_not_read_oracle(self):
        from unittest.mock import patch
        original = Path.open
        def guarded_open(path, *args, **kwargs):
            if path.name == 'sample_output.csv':
                raise AssertionError('Production attempted to read regression oracle')
            return original(path, *args, **kwargs)
        with patch.object(Path, 'open', guarded_open):
            repository = Repository(Path(__file__).resolve().parents[2])
            from campaign_agent.cli import inspect_case
            inspect_case(repository, repository.request('case_01'))


if __name__ == '__main__':
    unittest.main()
