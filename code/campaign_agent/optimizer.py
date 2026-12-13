"""Exact enumeration of fixed choices plus laminar integer-cent greedy residuals."""
from dataclasses import dataclass
from fractions import Fraction
from itertools import combinations
from .models import DataError


@dataclass(frozen=True)
class Solution:
    status: str
    allocations: tuple[tuple[str, int], ...]
    fixed_option_ids: tuple[str, ...]
    unallocated_cents: int
    objective_value: Fraction
    method: str
    issues: tuple[str, ...] = ()


def laminar(resources):
    groups = [r.members for r in resources if r.members]
    return all(not (a & b) or a <= b or b <= a for a, b in combinations(groups, 2))


def resource_usage(amounts, resource):
    return sum(amounts.get(key, 0) for key in resource.members)


def fixed_feasible(problem, chosen):
    by_key = {c.key: c for c in problem.candidates}
    amounts, tags = {}, set()
    for option in chosen:
        if tags & option.exclusive_tags:
            return None
        tags.update(option.exclusive_tags)
        for part in option.components:
            candidate = by_key.get(part.candidate_key)
            if candidate is None or not (candidate.fundable or candidate.conditionally_fundable):
                return None
            amounts[part.candidate_key] = amounts.get(part.candidate_key, 0) + part.amount_cents
    if sum(amounts.values()) > problem.budget_cents:
        return None
    if any(amounts.get(c.key, 0) > c.maximum_cents for c in problem.candidates):
        return None
    if any(resource_usage(amounts, r) > r.cap_cents for r in problem.resources):
        return None
    for rule in problem.rate_rules:
        groups = {}
        for option in chosen:
            for part in option.components:
                scope = by_key[part.candidate_key].scope_id if rule.per_scope else 'aggregate'
                if part.secondary_numerator is None or part.secondary_denominator is None:
                    return None
                if not 0 <= part.secondary_numerator <= part.secondary_denominator:
                    return None
                n, d = groups.get(scope, (0, 0))
                groups[scope] = (n + part.secondary_numerator, d + part.secondary_denominator)
        for numerator, denominator in groups.values():
            if denominator <= 0:
                return None
            rate = Fraction(100 * numerator, denominator)
            passes = rate <= Fraction(rule.limit) if rule.operator == '<=' else rate >= Fraction(rule.limit)
            if not passes:
                return None
    return amounts


def greedy_residual(problem, initial):
    amounts = dict(initial)
    reward = Fraction(0)
    if problem.fixed_only:
        return amounts, reward
    for candidate in sorted(problem.candidates, key=lambda c: (-c.reward_per_cent, c.key)):
        if not (candidate.fundable or candidate.conditionally_fundable) or candidate.reward_per_cent <= 0:
            continue
        room = [problem.budget_cents - sum(amounts.values()),
                candidate.maximum_cents - amounts.get(candidate.key, 0)]
        room.extend(r.cap_cents - resource_usage(amounts, r) for r in problem.resources if candidate.key in r.members)
        take = min(room)
        if take > 0:
            amounts[candidate.key] = amounts.get(candidate.key, 0) + take
            reward += candidate.reward_per_cent * take
    return amounts, reward


def optimize(problem):
    method = 'exhaustive fixed subsets + exact laminar cent-greedy residual'
    if problem.blockers:
        return Solution('blocked', (), (), problem.budget_cents, Fraction(0), method, problem.blockers)
    if not problem.fixed_only and not laminar(problem.resources):
        return Solution('blocked', (), (), problem.budget_cents, Fraction(0), method,
                        ('Unsupported overlapping non-laminar resource topology; no optimum claimed.',))
    if problem.rate_rules and not problem.fixed_only:
        return Solution('blocked', (), (), problem.budget_cents, Fraction(0), method,
                        ('Rate-constrained divisible residual is unsupported.',))
    if len(problem.fixed) > 18:
        return Solution('blocked', (), (), problem.budget_cents, Fraction(0), method,
                        ('More than 18 fixed options exceeds the supported enumeration bound.',))
    keys = sorted(c.key for c in problem.candidates)
    best, best_order = None, None
    for mask in range(1 << len(problem.fixed)):
        chosen = tuple(o for i, o in enumerate(problem.fixed) if mask & (1 << i))
        initial = fixed_feasible(problem, chosen)
        if initial is None:
            continue
        amounts, residual_reward = greedy_residual(problem, initial)
        reward = sum((o.reward for o in chosen), Fraction(0)) + residual_reward
        total = sum(amounts.values())
        order = (reward, -total, tuple(amounts.get(key, 0) for key in keys))
        signature = tuple(sorted(o.option_id for o in chosen))
        if best_order is None or order > best_order or (order == best_order and signature < best.fixed_option_ids):
            best_order = order
            conditional = any(amounts.get(c.key, 0) and c.conditionally_fundable and not c.fundable for c in problem.candidates)
            best = Solution('conditional' if conditional else 'optimal', tuple(sorted((k, v) for k, v in amounts.items() if v)),
                            signature, problem.budget_cents - total, reward, method)
    if best is None:
        raise DataError('No feasible empty plan: invalid canonical problem')
    return best
