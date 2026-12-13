"""Canonical evidence-backed rollout inputs. No prose extraction or case branches."""
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from .constraints import validate_reviewed_facts
from .exact_json import cents
from .loaders import check_delivery_ownership
from .metrics import ContributionTerms, cpa, net_value, net_value_per_media_usd, secondary_percentage
from .models import DataError, Status, source_date
from .snapshots import MeasurementSelector, select_limit, select_snapshot


@dataclass(frozen=True)
class Gate:
    passed: bool | None
    reason: str
    evidence_ids: tuple[str, ...]
    code: str = ''


@dataclass(frozen=True)
class Resource:
    resource_id: str
    cap_cents: int
    members: frozenset[str]
    reason: str
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class Candidate:
    key: str
    scope_id: str
    ad_id: str
    delivery_id: str
    maximum_cents: int
    reward_per_cent: Fraction
    gates: tuple[Gate, ...]
    evidence_ids: tuple[str, ...]
    operands: dict
    objective: str
    conditional_checks: tuple[str, ...] = ()
    conditional_evidence_ids: tuple[str, ...] = ()

    @property
    def fundable(self):
        return all(g.passed is True for g in self.gates)

    @property
    def conditionally_fundable(self):
        return bool(self.conditional_checks) and all(g.passed is True or (g.passed is None and g.code in self.conditional_checks) for g in self.gates)


@dataclass(frozen=True)
class Component:
    candidate_key: str
    amount_cents: int
    outcomes: Fraction
    secondary_numerator: int | None = None
    secondary_denominator: int | None = None


@dataclass(frozen=True)
class FixedOption:
    option_id: str
    components: tuple[Component, ...]
    reward: Fraction
    exclusive_tags: frozenset[str]
    evidence_ids: tuple[str, ...]

    @property
    def price_cents(self):
        return sum(c.amount_cents for c in self.components)


@dataclass(frozen=True)
class RateRule:
    operator: str
    limit: Decimal
    per_scope: bool
    evidence_ids: tuple[str, ...]

    def __post_init__(self):
        if self.operator not in {'<=', '>='} or not 0 <= self.limit <= 100 or type(self.per_scope) is not bool:
            raise DataError('Invalid aggregate/market rate rule')


@dataclass(frozen=True)
class Problem:
    case_id: str
    budget_cents: int
    objective: str
    candidates: tuple[Candidate, ...]
    resources: tuple[Resource, ...]
    fixed: tuple[FixedOption, ...] = ()
    fixed_only: bool = False
    rate_rules: tuple[RateRule, ...] = ()
    blockers: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()


def fact_value(facts, key):
    if key not in facts:
        raise DataError(f'Missing reviewed binding {key}')
    return facts[key].value


def bounded_rate(failures, unresolved, denominator, limit):
    if any(type(x) is not int or x < 0 for x in (failures, unresolved, denominator)) or denominator <= 0 or failures + unresolved > denominator:
        raise DataError('Invalid bounded-audit operands')
    best = Fraction(100 * failures, denominator)
    worst = Fraction(100 * (failures + unresolved), denominator)
    allowance = Fraction(limit) * denominator / 100
    return {'best_pct': best, 'worst_pct': worst,
            'maximum_additional_failures': max(0, allowance.numerator // allowance.denominator - failures),
            'passes_worst_case': worst <= Fraction(limit)}


def audited_booking_basis(design, comparison, bundle, request, scope):
    """An arm may remain descriptive when a separate single placement is bookable."""
    choices=design.value.get('booking_basis')
    if choices is None:return None
    records=[r for r in bundle['ab_tests'] if r.comparison_id==comparison.comparison_id and r.reported_on<=request.as_of]
    if not isinstance(choices,dict) or set(choices)!={r.delivery_id for r in records}:
        raise DataError('Booking-basis review must cover every assigned delivery')
    if set(choices.values())-{'standalone_incumbent','selected_subpopulation','ineligible_scope'}:
        raise DataError('Unknown booking-basis judgment')
    fields={(s.source_id,s.field) for s in design.sources}
    if (request.case_id,'question') not in fields or any((r.source.source_id,f) not in fields for r in records
                for f in ('assignment_method','changed_element')):
        raise DataError('Booking basis requires the request and assignment and edit evidence for every batch')
    role=choices[comparison.delivery_id]
    if role=='ineligible_scope' and scope.eligible:raise DataError('Booking review contradicts scope eligibility')
    if role=='standalone_incumbent':
        groups={r.delivery_id for r in records if r.arm_id==comparison.arm_id}
        # Independent booking needs published standalone evidence, even when
        # comparison-wide verification closure is unknown. Never infer closure.
        standalone_reports=all(any((r.report_id,field) in fields for r in bundle[table]
                 if r.delivery_id==comparison.delivery_id and r.reported_on<=request.as_of
                 and getattr(r,field) is not None)
                 for table,field in [('outcome_reports','count'),('secondary_reports','numerator')])
        if len(groups)!=1 or not scope.eligible or design.value.get('verification_open') is True or (
                design.value.get('verification_open') is None and not standalone_reports):
            raise DataError('Standalone baseline requires a single eligible arm with independent confirmed reports and no explicit open check')
        if sum(v=='standalone_incumbent' for v in choices.values())!=1:
            raise DataError('Ambiguous standalone incumbent')
        if (scope.scope_id,'eligible') not in fields or not any((r.report_id,'count') in fields
                for r in bundle['outcome_reports'] if r.delivery_id==comparison.delivery_id and
                r.stage=='outcome' and r.event==request.success_event and r.reported_on<=request.as_of):
            raise DataError('Incumbent lacks an applicable cited standalone qualifying report or eligibility')
    return role


def build_problem(repository, request, facts, registry=None):
    if registry is None:
        raise DataError('Canonical candidates require validated original source fields')
    validate_reviewed_facts(facts, registry, request.as_of)
    review = fact_value(facts, 'review')
    if review.get('binding_rules_complete') is not True or review.get('fill_policy') != 'historical_efficiency':
        raise DataError('Binding rules or historical-efficiency authorization unresolved')
    if review.get('secondary_level') not in {'placement', 'fixed_projection'}:
        raise DataError('Secondary aggregation level unresolved')
    bundle = repository.case_records(request)
    scope_map = {s.scope_id: s for s in bundle['scopes']}
    ad_map = {a.ad_id: a for a in bundle['ads']}
    candidates, resources, blockers = [], [], []
    fixed_only = review.get('fixed_only', False)
    for delivery in sorted(bundle['deliveries'], key=lambda d: d.delivery_id):
        scope, ad = scope_map[delivery.scope_id], ad_map[delivery.ad_id]
        check_delivery_ownership(request, scope, ad, delivery)
        key = scope.scope_id + '/' + ad.ad_id
        gates = [Gate(scope.eligible == 1, 'Scope eligibility', (scope.scope_id,)),
                 Gate(delivery.delivery_date <= request.as_of, 'Historical delivery cutoff', (delivery.delivery_id,))]
        booking_basis=None
        for comparison in bundle.get('ab_tests', ()):
            if comparison.delivery_id != delivery.delivery_id or comparison.reported_on > request.as_of:
                continue
            design = facts.get('comparison:' + comparison.comparison_id)
            if design and design.value.get('overlap') is True:
                booking_basis=audited_booking_basis(design,comparison,bundle,request,scope)
                decision=None if booking_basis is None else booking_basis=='standalone_incumbent'
                explanation={None:'Contaminated assignment lacks authorized rollout transport',
                             'standalone_incumbent':'Descriptive incumbent booking on its own eligible delivery; no transferable challenger gain',
                             'selected_subpopulation':'Selected treatment population cannot establish rollout efficiency',
                             'ineligible_scope':'Refill delivered outside eligible rollout population'}[booking_basis]
                gates.append(Gate(decision,explanation,design.evidence_ids,'comparison_transport'))
        operands = {'spend_usd': delivery.spend_usd}
        if booking_basis:operands['booking_basis']=booking_basis
        ids = [request.case_id, delivery.delivery_id, scope.scope_id, ad.ad_id]
        reward = Fraction(0)
        maximum = cents(request.budget_usd)
        resolved = facts.get('delivery:' + delivery.delivery_id)
        if resolved is None:
            gates.append(Gate(None, 'Qualifying/approval semantic resolution absent', (delivery.delivery_id,)))
        else:
            rule = resolved.value
            operands['semantic_rule'] = rule
            try:
                if rule['cohort_scope_id'] != scope.scope_id or type(rule['compatible_audience']) is not bool:
                    raise DataError('Reviewed cohort/audience incompatible')
                if rule['event'] != request.success_event or rule['stage'] != 'outcome':
                    raise DataError('Qualifying event/stage mismatch')
                if not rule.get('outcome_window_resolution'):
                    raise DataError('Outcome window semantics unresolved')
                if rule['approved'] is not None and type(rule['approved']) is not bool:
                    raise DataError('Creative approval must be Boolean or unresolved')
                if type(rule['secondary_window_days']) is not int or rule['secondary_window_days'] < 0:
                    raise DataError('Explicit integer secondary window required')
                # Only an explicit Boolean approval is a creative-permission gate.
                # Ad copy and a pending secondary result do not establish disapproval.
                if resolved.reason=='Withhold pending separate placement evidence':
                    if rule['approved'] is not None:raise DataError('Contradictory placement evidence')
                    gates.append(Gate(False,'No verified permission to book this placement',resolved.evidence_ids,'placement_withheld'))
                if type(rule['approved']) is bool:
                    gates.append(Gate(rule['approved'], 'Reviewed creative approval', resolved.evidence_ids))
                creative = facts.get('creative:' + ad.ad_id)
                if creative:
                    from .synthesis import creative_permissions
                    from .source_packs import SourcePackBuilder
                    permission = creative_permissions(SourcePackBuilder(repository).build(request), ad.ad_id, creative.value)
                    operands['creative_permission'] = permission
                    if permission['mode'] == 'crop_only':
                        gates.append(Gate(bool(permission['crop_observation_ids']), 'Specified crop viewed at authorized bounds',
                                          creative.evidence_ids + tuple(permission['crop_observation_ids'])))
                    elif permission['mode'] == 'full_image_locked':
                        gates.append(Gate(creative.value.get('original_conforms'), 'Original render must satisfy locked placement',
                                          creative.evidence_ids,'locked_render'))
                    else:
                        gates.append(Gate(None, 'Creative render restriction unresolved', creative.evidence_ids))
                rows = [r for r in bundle['outcome_reports'] if r.delivery_id == delivery.delivery_id and r.event == request.success_event]
                selector = MeasurementSelector(delivery.delivery_id, request.success_event, scope.scope_id,
                    tuple(rule['definitions']), None, True, resolved.reason, resolved.evidence_ids,
                    stream_type='outcome', stage=rule['stage'], semantic_sources=resolved.sources)
                selected = select_snapshot(rows, request.as_of, selector)
                count = selected.selected.count if selected.selected else None
                gates.append(Gate(selected.status == Status.CONFIRMED and count is not None and count > 0,
                                  'Confirmed positive qualifying outcomes', resolved.evidence_ids, 'primary_evidence'))
                if selected.selected:
                    ids.append(selected.selected.report_id)
                primary = cpa(delivery.spend_usd, count, selected.status, tuple(ids))
                operands.update({'qualifying_outcomes': count, 'outcome_selection': selected, 'cpa': primary})
                minimum = rule.get('minimum_outcomes')
                if minimum is not None:
                    if type(minimum) is not int or minimum < 0:
                        raise DataError('Minimum evidence must be a nonnegative integer')
                    gates.append(Gate(count is not None and count >= minimum, 'Minimum confirmed evidence', resolved.evidence_ids, 'minimum_evidence'))
                secondary_rows = [r for r in bundle['secondary_reports'] if r.delivery_id == delivery.delivery_id and r.metric == request.secondary_metric]
                secondary_selector = MeasurementSelector(delivery.delivery_id, request.secondary_metric, scope.scope_id,
                    (), rule['secondary_window_days'], True, resolved.reason, resolved.evidence_ids,
                    stream_type='secondary', stage=None, semantic_sources=resolved.sources)
                quality = select_snapshot(secondary_rows, request.as_of, secondary_selector)
                sr = quality.selected
                metric = secondary_percentage(sr.numerator if sr else None, sr.denominator if sr else None,
                    request.secondary_operator, request.secondary_limit_pct, quality.status,
                    (sr.report_id,) if sr else ())
                operands['secondary'] = metric
                operands['secondary_selection'] = quality
                if sr:
                    ids.append(sr.report_id)
                bounded = facts.get('bounded:' + delivery.delivery_id)
                if bounded:
                    b = bounded.value
                    if sr is None or sr.denominator != b['denominator'] or b['robustness'] != 'worst_case':
                        raise DataError('Bounded audit must match the selected fixed denominator and worst-case instruction')
                    bound = bounded_rate(b['failures'], b['unresolved'], b['denominator'], request.secondary_limit_pct)
                    operands['bounded_gate'] = bound
                    gates.append(Gate(bound['passes_worst_case'], 'Explicit worst-case audit authorization', bounded.evidence_ids))
                elif review['secondary_level'] == 'placement':
                    gates.append(Gate(metric.meets_limit is True, 'Required settled secondary gate', metric.evidence_ids, 'secondary_gate'))
                if rule['compatible_audience'] is False:
                    # Historical reports still describe this exact cohort. A separate
                    # failed gate can rule it out without transporting results to a
                    # different audience. A potentially fundable mismatch stays blocked.
                    independent=any(g.passed is False and g.code in
                        ('secondary_gate','minimum_evidence','primary_evidence') for g in gates)
                    if not independent:
                        if fixed_only or bundle.get('ab_tests') or any(g.passed is None for g in gates):
                            raise DataError('Reviewed cohort/audience incompatible')
                        operands['withheld_cohort']=True
                        gates.append(Gate(False,'Audience fit not established for rollout',
                                          resolved.evidence_ids,'withheld_cohort'))
                    else:
                        gates.append(Gate(False,'Audience mismatch, independently excluded by measured gate',
                                          resolved.evidence_ids,'audience_exclusion'))
                if primary.exact_ratio is not None and delivery.spend_usd > 0 and selected.status == Status.CONFIRMED:
                    reward = Fraction(count) / Fraction(delivery.spend_usd) / 100
                if request.objective == 'net_value':
                    terms_fact = facts.get('contribution:' + ad.ad_id) or facts.get('contribution')
                    if terms_fact is None:
                        # An ad label cannot narrow the only structured request-wide
                        # retained unit value when no ad-specific economics exist.
                        from .source_packs import SourcePackBuilder
                        from .semantic_extraction import Compiler,construct,legal_operands
                        supplied=[fact for name,fact in facts.items() if name.startswith('contribution:')]
                        if len(supplied)==1 and request.incentive_cost_usd is None:
                            fact=supplied[0]
                            pack=SourcePackBuilder(repository).build(request)
                            evidence=construct(pack)
                            choices=legal_operands(evidence,'unit_contribution')
                            if (len(choices)==1 and Compiler(pack,evidence).retained_net_basis(choices[0])
                                    and fact.value['unit_contribution']==request.outcome_value_usd
                                    and fact.value['incentive'] is None and fact.value['incentive_already_included'] is True
                                    and any(s.source_id==request.case_id and s.field=='outcome_value_usd'
                                            for s in fact.sources)):
                                terms_fact=fact
                        if terms_fact is None:raise DataError('Effective contribution/incentive terms unresolved')
                    terms = ContributionTerms.from_fact(terms_fact, registry)
                    operands['net_value'] = net_value(delivery.spend_usd, count, terms, selected.status, tuple(ids))
                    metric = net_value_per_media_usd(delivery.spend_usd, count, terms, selected.status, tuple(ids))
                    operands['net_value_per_media_usd'] = metric
                    reward = metric.exact_ratio / 100 if metric.exact_ratio is not None and selected.status==Status.CONFIRMED else Fraction(0)
            except (DataError, KeyError) as error:
                gates.append(Gate(None, str(error), resolved.evidence_ids))
        limits = [l for l in bundle['ad_limits'] if l.scope_id == scope.scope_id and l.ad_id == ad.ad_id]
        chosen_limit = select_limit(limits, request.as_of, scope.scope_id, ad.ad_id)
        operands['limit_selection'] = chosen_limit
        limit = chosen_limit.selected
        if limit:
            ids.append(limit.limit_id)
            if limit.max_spend_usd is not None:
                maximum = min(maximum, cents(limit.max_spend_usd))
            if limit.remaining_capacity == 0:
                gates.append(Gate(False, 'Zero remaining capacity', (limit.limit_id,)))
            elif limit.remaining_capacity is not None:
                gates.append(Gate(None, 'Positive capacity units/enforcement unresolved', (limit.limit_id,), 'capacity_units'))
        conditional = facts.get('conditional:' + key)
        allowed_checks, conditional_ids = (), ()
        if conditional:
            raw = conditional.value
            if limit is None or raw.get('limit_id') != limit.limit_id or raw.get('scope_id') != scope.scope_id or raw.get('ad_id') != ad.ad_id or raw.get('assumption') != 'explicit_caps_only' or raw.get('checks') != ['capacity_units']:
                raise DataError('Conditional capacity exception does not match the affected option/record')
            allowed_checks = tuple(raw['checks'])
            conditional_ids = conditional.evidence_ids
        candidates.append(Candidate(key, scope.scope_id, ad.ad_id, delivery.delivery_id, maximum,
                                    reward, tuple(gates), tuple(ids), operands, request.objective, allowed_checks, conditional_ids))
    from .pooling import pool_candidates
    candidates, pooling_blockers = pool_candidates(candidates, facts, registry, request)
    blockers.extend(pooling_blockers)
    if any(c.operands.get('withheld_cohort') for c in candidates):
        if not any(c.fundable and c.maximum_cents>0 and c.reward_per_cent>0 for c in candidates):
            blockers.extend(c.key+': Reviewed cohort/audience incompatible' for c in candidates
                            if c.operands.get('withheld_cohort'))
    for scope in bundle['scopes']:
        if scope.max_spend_usd is not None:
            members = frozenset(c.key for c in candidates if c.scope_id == scope.scope_id)
            resources.append(Resource('scope:' + scope.scope_id, cents(scope.max_spend_usd), members,
                                      'Structured scope spend cap', (scope.scope_id,)))
    groups = {}
    for name, fact in facts.items():
        if not name.startswith('shared:'):
            continue
        raw = fact.value
        if source_date(raw['effective_on']) > request.as_of or source_date(raw['reported_on']) > request.as_of:
            continue
        groups.setdefault(raw['group_id'], []).append(fact)
    for group, versions in groups.items():
        latest = max((v.value['effective_on'], v.value['reported_on']) for v in versions)
        selected = [v for v in versions if (v.value['effective_on'], v.value['reported_on']) == latest]
        if any(v.value != selected[0].value for v in selected[1:]):
            raise DataError('Conflicting current shared-cap records')
        chosen = selected[0]
        members = frozenset(c.key for c in candidates if c.ad_id in chosen.value['ad_ids'])
        resources.append(Resource('shared:' + group, cents(chosen.value['cap_usd']), members,
                                  chosen.reason, chosen.evidence_ids))
    for candidate in candidates:
        if not candidate.conditionally_fundable and not any(g.passed is False for g in candidate.gates) and any(g.passed is None for g in candidate.gates):
            # Missing interpretation can affect the optimum, including a better unfunded option.
            blockers.extend(f'{candidate.key}: {g.reason}' for g in candidate.gates if g.passed is None)
    fixed = build_fixed_options(candidates, facts, request)
    rate_rules = []
    if (fixed_only and review['secondary_level']=='fixed_projection'
            and 'combined projected uninstall and install counts' in request.question):
        rate_rules.append(RateRule(request.secondary_operator,request.secondary_limit_pct,False,
                                   facts['review'].evidence_ids))
    for key, fact in facts.items():
        if key.startswith('rate_rule:'):
            raw = fact.value
            rate_rules.append(RateRule(raw['operator'], Decimal(str(raw['limit_pct'])), raw['per_scope'], fact.evidence_ids))
    return Problem(request.case_id, cents(request.budget_usd), request.objective, tuple(candidates), tuple(resources),
                   fixed, fixed_only, tuple(rate_rules), tuple(sorted(set(blockers))),
                   tuple(f.reason for _, f in sorted(facts.items())))


def build_fixed_options(candidates, facts, request):
    by_key = {c.key: c for c in candidates}
    options = []
    for name, fact in sorted(facts.items()):
        if not name.startswith('reservation:'):
            continue
        raw = fact.value
        parts, reward = [], Fraction(0)
        for part in raw['components']:
            key = part['scope_id'] + '/' + part['ad_id']
            candidate = by_key[key]
            price = cents(part['price_usd'])
            if raw['projection'] == 'historical_floor':
                spend = candidate.operands['spend_usd']
                count = candidate.operands.get('qualifying_outcomes')
                if spend <= 0 or count is None:
                    raise DataError('Floor projection requires positive historical spend and qualifying count')
                projected = Fraction(price, 100) * count / Fraction(spend)
                outcomes = Fraction(projected.numerator // projected.denominator)
            elif raw['projection'] == 'signed_fixed_counts':
                outcomes = Fraction(part['outcomes'])
            else:
                raise DataError('Unsupported fixed projection rule')
            component_reward = outcomes
            if request.objective == 'net_value':
                metric = candidate.operands.get('net_value_per_media_usd')
                if metric is None:
                    raise DataError('Reservation net contribution not resolved for '+key)
                contribution = metric.operands['effective_unit_contribution_exact']
                component_reward = outcomes * contribution - Fraction(price, 100)
            reward += component_reward
            parts.append(Component(key, price, outcomes, part.get('secondary_numerator'), part.get('secondary_denominator')))
        if 'package_price_usd' in raw and cents(raw['package_price_usd']) != sum(p.amount_cents for p in parts):
            raise DataError('Package price must reconcile to payable component amounts')
        options.append(FixedOption(raw['option_id'], tuple(parts), reward,
                                   frozenset(raw['exclusive_tags']), fact.evidence_ids))
    return tuple(options)
