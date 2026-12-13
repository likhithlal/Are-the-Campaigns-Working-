"""Feasibility checks recomputed from canonical inputs, independent of optimizer totals."""
from fractions import Fraction
from .test_feasibility import test_feasibility


def validate_plan(problem, solution, test_terms=None, claimed_test=None):
    violations, unresolved = [], []
    def fail(code, reason, evidence_ids=()):
        violations.append({'code': code, 'reason': reason, 'evidence_ids': evidence_ids})
    candidates = {c.key: c for c in problem.candidates}
    amounts = {}
    for key, amount in solution.allocations:
        if key in amounts:
            fail('duplicate_key', key)
        if type(amount) is not int or amount < 0:
            fail('money', 'Allocation must be nonnegative integer cents')
            continue
        amounts[key] = amounts.get(key, 0) + amount
        candidate = candidates.get(key)
        if candidate is None:
            fail('ownership', 'Unknown canonical scope/ad allocation ' + key)
            continue
        if candidate.key != candidate.scope_id + '/' + candidate.ad_id:
            fail('ownership', 'Canonical allocation key mismatch', candidate.evidence_ids)
        if not candidate.fundable and amount:
            if candidate.conditionally_fundable:
                unresolved.extend({'code': g.code, 'candidate_key': key, 'reason': g.reason,
                                   'evidence_ids': g.evidence_ids, 'conditional_authorization': candidate.conditional_evidence_ids,
                                   'status': 'unresolved'} for g in candidate.gates if g.passed is None)
            else:
                fail('eligibility', 'Failed or unresolved canonical gate', candidate.evidence_ids)
        if amount > candidate.maximum_cents:
            fail('pair_cap', 'Scope/ad or capacity ceiling exceeded', candidate.evidence_ids)
    total = sum(amounts.values())
    if type(solution.unallocated_cents) is not int or solution.unallocated_cents < 0 or total + solution.unallocated_cents != problem.budget_cents:
        fail('budget', 'Rollout plus unallocated must equal request budget')
    for resource in problem.resources:
        consumed = sum(amounts.get(key, 0) for key in resource.members)
        if consumed > resource.cap_cents:
            fail('resource', resource.resource_id + ' exceeded', resource.evidence_ids)
    fixed = {o.option_id: o for o in problem.fixed}
    if len(set(solution.fixed_option_ids)) != len(solution.fixed_option_ids):
        fail('reservation', 'Fixed option purchased repeatedly')
    components, tags = {}, set()
    chosen = []
    for identifier in solution.fixed_option_ids:
        option = fixed.get(identifier)
        if option is None:
            fail('reservation', 'Unknown fixed option ' + identifier)
            continue
        chosen.append(option)
        if tags & option.exclusive_tags:
            fail('exclusivity', 'Overlapping reservation/bundle', option.evidence_ids)
        tags.update(option.exclusive_tags)
        for part in option.components:
            components[part.candidate_key] = components.get(part.candidate_key, 0) + part.amount_cents
    for key, amount in components.items():
        if amounts.get(key, 0) < amount:
            fail('bundle', 'Missing or partial fixed component ' + key)
    if problem.fixed_only and amounts != components:
        fail('integrality', 'Fixed-only plan contains partial or extra allocation')
    for rule in problem.rate_rules:
        groups = {}
        for option in chosen:
            for part in option.components:
                group = candidates[part.candidate_key].scope_id if rule.per_scope else 'aggregate'
                if part.secondary_numerator is None or not part.secondary_denominator:
                    fail('secondary', 'Missing projected gate operands', rule.evidence_ids)
                    continue
                n, d = groups.get(group, (0, 0))
                groups[group] = n + part.secondary_numerator, d + part.secondary_denominator
        for n, d in groups.values():
            if not 0 <= n <= d:
                fail('secondary', 'Invalid projected counts', rule.evidence_ids)
            elif (Fraction(100*n, d) <= Fraction(rule.limit) if rule.operator == '<=' else Fraction(100*n, d) >= Fraction(rule.limit)) is False:
                fail('secondary', 'Aggregate or market secondary gate failed', rule.evidence_ids)
    expected_reward = sum((o.reward for o in chosen), Fraction(0))
    for key, amount in amounts.items():
        if key in candidates:
            expected_reward += (amount - components.get(key, 0)) * candidates[key].reward_per_cent
    if expected_reward != solution.objective_value:
        fail('objective_arithmetic', 'Reported reward differs from canonical operands')
    if problem.blockers:
        fail('unresolved', '; '.join(problem.blockers))
    recomputed_test = None
    if test_terms is not None:
        recomputed_test = test_feasibility(test_terms, problem.budget_cents, total)
        if claimed_test is not None and claimed_test != recomputed_test:
            fail('test_arithmetic', 'Proposed-test fields differ from canonical recomputation', test_terms.evidence_ids)
    return {'status': 'failed' if violations else 'conditional' if unresolved else 'passed',
            'unresolved_checks': unresolved, 'violations': violations,
            'rollout_cents': total, 'unallocated_cents': problem.budget_cents-total,
            'test_feasibility': recomputed_test, 'optimality': 'separate from feasibility validation'}
