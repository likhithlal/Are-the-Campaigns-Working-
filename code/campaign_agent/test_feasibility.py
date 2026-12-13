"""Proposed experiment arithmetic with explicit unknowns and independent approval."""
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from .exact_json import cents, usd
from .models import DataError


@dataclass(frozen=True)
class TestArm:
    arm_id: str
    required_sample: int | None
    sample_unit: str | None
    available_sample: int | None
    media_price: Decimal | None
    pricing_basis: str | None  # flat or per_recipient
    daily_throughput: int | None


@dataclass(frozen=True)
class TestFee:
    fee_id: str
    amount_usd: Decimal
    applies_to: tuple[str, ...]  # comparison or explicit arm IDs
    charge_basis: str = 'once'  # once or per_applicable_arm


@dataclass(frozen=True)
class TestTerms:
    arms: tuple[TestArm, ...]
    fees: tuple[TestFee, ...] | None
    price_schedule_complete: bool
    throughput_mode: str | None  # independent_parallel or shared_total
    shared_daily_throughput: int | None
    start_date: date | None
    review_days: int | None
    result_deadline: date | None
    creative_approved: bool | None
    causal_design_valid: bool | None
    evidence_ids: tuple[str, ...]


def ceiling_ratio(numerator, denominator):
    return (numerator + denominator - 1) // denominator


def test_feasibility(terms, budget_cents, rollout_cents):
    if not terms.evidence_ids or len(terms.arms) < 2:
        raise DataError('A proposed comparison requires source-backed terms for at least two arms')
    if not 0 <= rollout_cents <= budget_cents:
        raise DataError('Rollout/budget mismatch')
    if terms.review_days is not None and (type(terms.review_days) is not int or terms.review_days < 0):
        raise DataError('Invalid review delay')
    if terms.shared_daily_throughput is not None and (type(terms.shared_daily_throughput) is not int or terms.shared_daily_throughput <= 0):
        raise DataError('Shared throughput must be a positive integer')
    for arm in terms.arms:
        if arm.daily_throughput is not None and (type(arm.daily_throughput) is not int or arm.daily_throughput <= 0):
            raise DataError('Arm throughput must be a positive integer')
    issues, costs, sample_checks = [], [], []
    for arm in terms.arms:
        for value in (arm.required_sample, arm.available_sample, arm.daily_throughput):
            if value is not None and (type(value) is not int or value < 0):
                raise DataError('Invalid sample/throughput value')
        if arm.media_price is None or arm.pricing_basis not in {'flat', 'per_recipient'}:
            costs.append(None)
            issues.append(arm.arm_id + ': pricing unresolved')
        elif arm.pricing_basis == 'per_recipient' and arm.required_sample is None:
            costs.append(None)
            issues.append(arm.arm_id + ': priced sample quantity unresolved')
        else:
            unit_price = cents(arm.media_price)
            costs.append(unit_price * arm.required_sample if arm.pricing_basis == 'per_recipient' else unit_price)
        sample_checks.append(None if arm.required_sample is None or arm.available_sample is None or not arm.sample_unit
                             else arm.required_sample <= arm.available_sample)
    known_fee_cents = 0
    if terms.fees is not None:
        if len({fee.fee_id for fee in terms.fees}) != len(terms.fees):
            raise DataError('Duplicate fee identifiers')
        arm_ids = {arm.arm_id for arm in terms.arms}
        for fee in terms.fees:
            if not fee.applies_to or not set(fee.applies_to) <= arm_ids | {'comparison'}:
                raise DataError('Fee applicability unresolved or references an unknown arm')
            if fee.charge_basis == 'once':
                multiplier = 1
            elif fee.charge_basis == 'per_applicable_arm' and 'comparison' not in fee.applies_to:
                multiplier = len(set(fee.applies_to))
            else:
                raise DataError('Fee charging basis unresolved')
            known_fee_cents += cents(fee.amount_usd) * multiplier
    fees_cents = known_fee_cents if terms.fees is not None and terms.price_schedule_complete else None
    if fees_cents is None:
        issues.append('Complete fee schedule unresolved')
    media = sum(costs) if all(c is not None for c in costs) else None
    total = media + fees_cents if media is not None and fees_cents is not None else None
    lower_bound = sum(c for c in costs if c is not None) + known_fee_cents
    available = budget_cents - rollout_cents
    fits_budget = total <= available if total is not None else False if lower_bound > available else None
    sufficient = all(sample_checks) if all(v is not None for v in sample_checks) else False if False in sample_checks else None
    days = None
    if all(a.required_sample is not None and a.daily_throughput is not None and a.daily_throughput > 0 for a in terms.arms) and terms.throughput_mode == 'independent_parallel':
        days = max(ceiling_ratio(a.required_sample, a.daily_throughput) for a in terms.arms)
    elif terms.throughput_mode == 'shared_total' and terms.shared_daily_throughput and all(a.required_sample is not None for a in terms.arms):
        days = ceiling_ratio(sum(a.required_sample for a in terms.arms), terms.shared_daily_throughput)
    result_date = None
    if days is not None and terms.start_date is not None and terms.review_days is not None:
        if type(terms.review_days) is not int or terms.review_days < 0:
            raise DataError('Invalid review delay')
        result_date = terms.start_date + timedelta(days=days + terms.review_days)
    if days is None:
        issues.append('Delivery schedule unresolved')
    if result_date is None:
        issues.append('Result timing unresolved')
    result = {
        'arm_media_costs_usd': [usd(c) if c is not None else None for c in costs],
        'estimated_media_cost_usd': usd(media) if media is not None else None,
        'one_time_fees_usd': usd(fees_cents) if fees_cents is not None else None,
        'estimated_cost_usd': usd(total) if total is not None else None,
        'minimum_known_fee_usd': usd(known_fee_cents),
        'minimum_known_cost_usd': usd(lower_bound), 'available_for_test_usd': usd(available),
        'fits_budget': fits_budget, 'sample_sufficient': sufficient,
        'delivery_days': days, 'result_date': result_date,
        'creative_approved': terms.creative_approved, 'causal_design_valid': terms.causal_design_valid,
        'evidence_ids': terms.evidence_ids, 'issues': issues,
    }
    if sufficient is None:
        issues.append('Sample availability/requirement unresolved')
    if terms.result_deadline is not None:
        result['fits_deadline'] = result_date <= terms.result_deadline if result_date else None
        result['result_deadline'] = terms.result_deadline
        if result_date is None:
            issues.append('Result deadline supplied but scheduling unresolved')
    result['status'] = 'infeasible' if fits_budget is False or sufficient is False or result.get('fits_deadline') is False else 'unresolved' if issues or terms.creative_approved is not True or terms.causal_design_valid is not True else 'feasible'
    return result
