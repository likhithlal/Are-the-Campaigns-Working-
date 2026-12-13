"""Exact operands and fractions; Decimal values are presentation approximations."""
from dataclasses import dataclass
from decimal import Decimal, localcontext
from fractions import Fraction
from .models import DataError, Status, decimal_value
from .constraints import ReviewedFact


@dataclass(frozen=True)
class MetricResult:
    name: str
    value: Decimal | None
    status: Status
    operands: dict
    evidence_ids: tuple[str, ...]
    explanation: str
    exact_ratio: Fraction | None = None
    meets_limit: bool | None = None


def ratio_value(numerator, denominator):
    with localcontext() as context:
        context.prec = 50
        return Decimal(numerator) / Decimal(denominator)


def cpa(spend, outcomes, status, evidence_ids=()):
    spend = decimal_value(spend)
    if spend < 0 or (outcomes is not None and (type(outcomes) is not int or outcomes < 0)):
        raise DataError(f'{evidence_ids}: invalid CPA operands')
    if status == Status.CONFIRMED and outcomes is None:
        raise DataError('Confirmed CPA requires a measured count')
    operands = {'spend_usd': spend, 'qualifying_outcomes': outcomes}
    if status in {Status.PENDING, Status.UNAVAILABLE} or outcomes is None:
        actual = Status.PENDING if status == Status.PENDING else Status.UNAVAILABLE
        return MetricResult('cost_per_outcome', None, actual, operands, tuple(evidence_ids), 'Pending or absent qualifying count.')
    if outcomes == 0:
        return MetricResult('cost_per_outcome', None, status, operands, tuple(evidence_ids), 'Measured zero outcomes; observed spend retained.')
    exact = Fraction(spend) / outcomes
    return MetricResult('cost_per_outcome', ratio_value(exact.numerator, exact.denominator), status, operands,
                        tuple(evidence_ids), 'Historical spend divided by qualifying count.', exact)


@dataclass(frozen=True)
class PoolMember:
    delivery_id: str
    metric: MetricResult
    compatibility_key: str


@dataclass(frozen=True)
class PoolingAssertion:
    assertion: ReviewedFact
    source_fields: tuple


def pooled_cpa(members, compatibility_key, disjoint_evidence_ids):
    if not members or not compatibility_key or not disjoint_evidence_ids:
        raise DataError('Pooling needs members, resolved compatibility and disjointness evidence')
    if len({m.delivery_id for m in members}) != len(members):
        raise DataError('A delivery cannot be counted twice in a pool')
    if any(m.compatibility_key != compatibility_key or m.metric.name != 'cost_per_outcome' for m in members):
        raise DataError('Incompatible pooled evidence')
    if any(m.metric.status != Status.CONFIRMED or m.metric.operands['qualifying_outcomes'] is None for m in members):
        raise DataError('Pooling unresolved, partial or projected contributors is blocked')
    if not isinstance(disjoint_evidence_ids, PoolingAssertion):
        raise DataError('Pooling requires a resolved source-backed disjointness assertion')
    proof = disjoint_evidence_ids
    reviewed = proof.assertion.validate(dict(proof.source_fields))
    if reviewed.get('disjoint') is not True or set(reviewed.get('delivery_ids', [])) != {m.delivery_id for m in members} or reviewed.get('compatibility_key') != compatibility_key:
        raise DataError('Pooling assertion does not establish compatibility and independence')
    amounts = [m.metric.operands['spend_usd'] for m in members]
    # Increase precision for addition so even large finite input decimals stay exact.
    with localcontext() as context:
        context.prec = 10 + sum(len(a.as_tuple().digits) + abs(a.as_tuple().exponent) for a in amounts)
        spend = sum(amounts, Decimal(0))
    outcomes = sum(m.metric.operands['qualifying_outcomes'] for m in members)
    ids = proof.assertion.evidence_ids + tuple(i for m in members for i in m.metric.evidence_ids)
    return cpa(spend, outcomes, Status.CONFIRMED, ids)


def secondary_percentage(numerator, denominator, operator, limit, status, evidence_ids=()):
    if operator not in {'<=', '>='}:
        raise DataError(f'Unknown operator {operator}')
    limit = decimal_value(limit)
    if not 0 <= limit <= 100:
        raise DataError('Percentage limit outside 0..100')
    if any(v is not None and (type(v) is not int or v < 0) for v in (numerator, denominator)):
        raise DataError(f'{evidence_ids}: invalid secondary counts')
    if numerator is not None and denominator is not None and numerator > denominator:
        raise DataError(f'{evidence_ids}: numerator exceeds denominator')
    operands = {'numerator': numerator, 'denominator': denominator, 'operator': operator, 'limit_pct': limit}
    if denominator is None or denominator == 0:
        return MetricResult('secondary_percentage', None, Status.UNAVAILABLE, operands, tuple(evidence_ids), 'Unknown or zero denominator.')
    if status == Status.CONFIRMED and numerator is None:
        raise DataError('Confirmed secondary evidence requires a numerator')
    if numerator is None or status in {Status.PENDING, Status.UNAVAILABLE}:
        actual = Status.PENDING if status == Status.PENDING else Status.UNAVAILABLE
        return MetricResult('secondary_percentage', None, actual, operands, tuple(evidence_ids), 'Pending or missing numerator.')
    exact = Fraction(100 * numerator, denominator)
    # Fraction(Decimal) preserves the threshold exactly; no rounded ratio is compared.
    passes = exact <= Fraction(limit) if operator == '<=' else exact >= Fraction(limit)
    authorized = passes if status == Status.CONFIRMED else None
    return MetricResult('secondary_percentage', ratio_value(exact.numerator, exact.denominator), status,
                        operands, tuple(evidence_ids), 'Percent from supplied reviewed counts; threshold tested exactly.', exact, authorized)


@dataclass(frozen=True)
class ContributionTerms:
    unit_contribution: Decimal
    incentive: Decimal | None
    incentive_already_included: bool
    resolved: bool
    evidence_ids: tuple[str, ...]
    assertion: ReviewedFact | None = None
    source_fields: tuple = ()

    @classmethod
    def from_fact(cls, fact, registry):
        raw = fact.validate(registry)
        keys = {(s.path, s.source_id, s.field) for s in fact.sources}
        return cls(Decimal(str(raw['unit_contribution'])),
                   None if raw['incentive'] is None else Decimal(str(raw['incentive'])),
                   raw['incentive_already_included'], True, fact.evidence_ids, fact,
                   tuple((key, registry[key]) for key in sorted(keys)))


def net_value(spend, outcomes, terms, status, evidence_ids=()):
    if type(terms.incentive_already_included) is not bool or type(terms.resolved) is not bool:
        raise DataError('Contribution inclusion and resolution flags must be booleans')
    if not terms.resolved or not terms.evidence_ids:
        raise DataError('Net value requires resolved contribution/incentive terms with evidence')
    spend = decimal_value(spend)
    unit = decimal_value(terms.unit_contribution)
    if not terms.incentive_already_included and terms.incentive is None:
        raise DataError('Incentive is unknown; resolve inclusion or an explicit amount')
    if terms.assertion is None:
        raise DataError('Contribution terms require a source-backed assertion')
    resolved = terms.assertion.validate(dict(terms.source_fields))
    expected = {'unit_contribution': terms.unit_contribution, 'incentive': terms.incentive,
                'incentive_already_included': terms.incentive_already_included}
    if resolved != expected:
        raise DataError('Contribution terms differ from their source-backed assertion')
    if spend < 0 or (outcomes is not None and (type(outcomes) is not int or outcomes < 0)):
        raise DataError('Invalid net-value operands')
    effective = Fraction(unit)
    if not terms.incentive_already_included:
        incentive = decimal_value(terms.incentive)
        if incentive < 0:
            raise DataError('Negative incentive')
        effective -= Fraction(incentive)
    operands = {'spend_usd': spend, 'qualifying_outcomes': outcomes, 'unit_contribution': unit,
                'incentive': terms.incentive, 'incentive_already_included': terms.incentive_already_included,
                'effective_unit_contribution': ratio_value(effective.numerator, effective.denominator),
                'effective_unit_contribution_exact': effective}
    if status == Status.CONFIRMED and outcomes is None:
        raise DataError('Confirmed net value requires a measured count')
    ids = tuple(evidence_ids) + terms.evidence_ids
    if outcomes is None or status in {Status.PENDING, Status.UNAVAILABLE}:
        actual = Status.PENDING if status == Status.PENDING else Status.UNAVAILABLE
        return MetricResult('net_value', None, actual, operands, ids, 'Pending or absent qualifying count.')
    exact = outcomes * effective - Fraction(spend)
    return MetricResult('net_value', ratio_value(exact.numerator, exact.denominator), status, operands,
                        ids, 'Contribution less media, subtracting incentive only when required.', exact)


def net_value_per_media_usd(spend, outcomes, terms, status, evidence_ids=()):
    metric = net_value(spend, outcomes, terms, status, evidence_ids)
    if metric.exact_ratio is None or not spend:
        return MetricResult('net_value_per_media_usd', None, metric.status, metric.operands,
                            metric.evidence_ids, 'Net value or media denominator unavailable.')
    exact = metric.exact_ratio / Fraction(spend)
    return MetricResult('net_value_per_media_usd', ratio_value(exact.numerator, exact.denominator),
                        metric.status, metric.operands, metric.evidence_ids,
                        'Net contribution after media divided by media; spend deducted once.', exact)
