"""Generic ledger-driven preview pipeline."""
from datetime import date
from pathlib import Path
from decimal import Decimal
from .candidates import build_problem
from .constraints import read_reviewed_ledger
from .exact_json import usd
from .optimizer import optimize
from .metrics import ratio_value
from .plan_validation import validate_plan
from .test_feasibility import TestArm, TestFee, TestTerms, test_feasibility


def experiment_terms(facts):
    fact = facts.get('test')
    if fact is None:
        return None
    raw = fact.value
    arms = tuple(TestArm(a['arm_id'], a.get('required_sample'), a.get('sample_unit'), a.get('available_sample'),
                         None if a.get('media_price_usd') is None else Decimal(str(a['media_price_usd'])),
                         a.get('pricing_basis'), a.get('daily_throughput')) for a in raw['arms'])
    fees = None if raw.get('fees') is None else tuple(TestFee(f['fee_id'], Decimal(str(f['amount_usd'])), tuple(f['applies_to']), f['charge_basis']) for f in raw['fees'])
    return TestTerms(arms, fees, raw['price_schedule_complete'], raw.get('throughput_mode'),
                     raw.get('shared_daily_throughput'), date.fromisoformat(raw['start_date']) if raw.get('start_date') else None,
                     raw.get('review_days'), date.fromisoformat(raw['result_deadline']) if raw.get('result_deadline') else None,
                     raw.get('creative_approved'), raw.get('causal_design_valid'), fact.evidence_ids)


def plan_case(repository, request, ledger_path, conditional_authorization_path=None):
    ledger_path = Path(ledger_path).resolve()
    selected={};authority_registry={}
    if conditional_authorization_path is not None:
        authority,authority_registry=read_reviewed_ledger(conditional_authorization_path,repository,request)
        # Only separately supplied conditional bindings can enter this channel.
        selected={k:v for k,v in authority.items() if k.startswith('conditional:')}
        if not selected:
            from .models import DataError
            raise DataError('Separate conditional authority contains no conditional bindings')
    facts, registry = read_reviewed_ledger(ledger_path, repository, request,selected)
    facts.update(selected);registry.update(authority_registry)
    problem = build_problem(repository, request, facts, registry)
    solution = optimize(problem)
    terms = experiment_terms(facts)
    test = test_feasibility(terms, problem.budget_cents, sum(v for _, v in solution.allocations)) if terms else None
    validation = validate_plan(problem, solution, terms, test)
    by_key = {c.key: c for c in problem.candidates}
    allocations = [{'scope_id': by_key[k].scope_id, 'ad_variant_id': by_key[k].ad_id, 'allocation_usd': usd(v)}
                   for k, v in solution.allocations]
    return {
        'status': 'blocked' if solution.status == 'blocked' else 'failed' if validation['status'] == 'failed' else 'conditional' if validation['status'] == 'conditional' else 'qualified' if any(c.operands.get('individual_only') or c.operands.get('booking_basis') or c.operands.get('withheld_cohort') for c in problem.candidates) else 'optimal',
        'artifact': 'M2 plan preview', 'case_id': request.case_id, 'budget_usd': request.budget_usd,
        'objective': request.objective,
        'objective_value': ratio_value(solution.objective_value.numerator, solution.objective_value.denominator),
        'objective_value_exact': solution.objective_value,
        'forecast_status': 'projected', 'method': solution.method, 'assumptions': problem.assumptions,
        'allocations': allocations, 'unallocated_budget_usd': usd(solution.unallocated_cents),
        'fixed_option_ids': solution.fixed_option_ids, 'issues': solution.issues,
        'exclusions': [{'key': c.key, 'gates': c.gates} for c in problem.candidates if not c.fundable and not c.conditionally_fundable],
        'candidates': problem.candidates, 'resources': problem.resources, 'fixed_options': problem.fixed,
        'ledger': {'path': str(ledger_path), 'facts': facts}, 'validation': validation, 'test_feasibility': test,
    }
