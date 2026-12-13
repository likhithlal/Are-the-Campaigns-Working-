"""Source-authorized pooling after independent per-delivery snapshot selection.

Reporting disjointness is an interpretation with original source spans, never a
consequence of different delivery IDs. Every contributor remains in diagnostics.
"""
from dataclasses import replace
from collections import defaultdict
from decimal import Decimal, localcontext
from fractions import Fraction
from .models import DataError, Status
from .metrics import cpa, secondary_percentage, ContributionTerms, net_value, net_value_per_media_usd


def exact_sum(values):
    values=tuple(values)
    with localcontext() as ctx:
        ctx.prec=20+sum(len(v.as_tuple().digits)+abs(v.as_tuple().exponent) for v in values)
        return sum(values,Decimal(0))


def pool_compatibility(members,fact,registry):
    if fact is None:raise DataError('Source-backed pooling compatibility/disjointness unresolved')
    rule=fact.validate(registry)
    required={'delivery_ids','disjoint','compatible_audience','scope_id','event','stage',
              'outcome_window_resolution','attribution_rule','cohort_rule','secondary_window_days',
              'secondary_aggregation','definitions_equivalent','minimum_outcomes'}
    if set(rule)!=required:raise DataError('Incomplete or extra pooling semantics')
    ids=[m.delivery_id for m in members]
    if len(ids)!=len(set(ids)) or len(rule['delivery_ids'])!=len(set(rule['delivery_ids'])):
        raise DataError('Repeated delivery in pool')
    if set(ids)!=set(rule['delivery_ids']):raise DataError('Pooling proof does not cover every contributor')
    if any(rule[k] is not True for k in ('disjoint','compatible_audience','definitions_equivalent')):
        raise DataError('Overlapping, incompatible or unresolved pooled populations')
    if rule['secondary_aggregation'] not in {'pooled','each_delivery'}:
        raise DataError('Secondary aggregation unresolved')
    if not all(rule[k] for k in ('outcome_window_resolution','attribution_rule','cohort_rule')):
        raise DataError('Cohort/attribution semantics unresolved')
    if rule['minimum_outcomes'] is not None and (type(rule['minimum_outcomes']) is not int or rule['minimum_outcomes']<0):
        raise DataError('Invalid pooled minimum evidence')
    for m in members:
        resolved=m.operands.get('semantic_rule')
        if resolved is None:raise DataError('A contributor lacks a resolved measurement selector')
        if m.scope_id!=rule['scope_id'] or any(resolved[k]!=rule[k] for k in
                ('event','stage','outcome_window_resolution','secondary_window_days')):
            raise DataError('Incompatible event/stage/window/scope in pool')
        if resolved.get('minimum_outcomes')!=rule['minimum_outcomes']:
            raise DataError('Minimum-evidence aggregation differs from the delivery rules')
        if resolved['compatible_audience'] is not True:raise DataError('Incompatible audience')
    return rule


def individual_only(members,fact,registry,request):
    if fact is None or fact.value.get('reporting')!='individual_only':return False
    rule=fact.validate(registry)
    ids={m.delivery_id for m in members}
    if set(rule)!={'delivery_ids','reporting'} or sorted(ids)!=sorted(rule['delivery_ids']):
        raise DataError('Individual-only assessment must cover the exact delivery group')
    spans=fact.sources
    contract=any(s.source_id=='problem_statement.md' and 'Leave unsupported spending unallocated' in s.quote for s in spans)
    question=any(s.source_id==request.case_id and s.field=='question' for s in spans)
    designs={s.source_id.rsplit('/',1)[-1] for s in spans if s.field=='assignment_method'}
    if not contract or not question or not ids<=designs:
        raise DataError('Individual-only reporting requires the funding policy, case counting rule and every assigned batch')
    return True


def stream_status(metrics):
    statuses=[m.status for m in metrics]
    if Status.PENDING in statuses:return Status.PENDING
    if Status.UNAVAILABLE in statuses:return Status.UNAVAILABLE
    if Status.PARTIAL_WINDOW in statuses:return Status.PARTIAL_WINDOW
    if Status.PROJECTED in statuses:return Status.PROJECTED
    return Status.CONFIRMED


def pool_candidates(candidates,facts,registry,request):
    from .candidates import Gate
    groups=defaultdict(list)
    for c in candidates:groups[c.key].append(c)
    result=[];blockers=[]
    for key,members in sorted(groups.items()):
        if len(members)==1:result.extend(members);continue
        members=sorted(members,key=lambda m:m.delivery_id);first=members[0]
        fact=facts.get('pool:'+key);rule=None;error=None
        individual=individual_only(members,fact,registry,request)
        try:rule=pool_compatibility(members,fact,registry)
        except DataError as exc:
            error=fact.reason if individual else str(exc)
            # Disjointness affects a funded comparison. It cannot turn every
            # pending publication into a verified outcome, or unlock a placement.
            all_pending=all(m.operands.get('outcome_selection') is not None and
                m.operands['outcome_selection'].status==Status.PENDING for m in members)
            all_locked=all(any(g.code=='locked_render' and g.passed is False for g in m.gates) for m in members)
            if not individual and not all_pending and not all_locked:
                blockers.append(key+': '+error)
        ids=tuple(dict.fromkeys(i for m in members for i in m.evidence_ids))
        if fact:ids=tuple(dict.fromkeys(ids+fact.evidence_ids))
        # Retain every raw delivery selection, even when the pool is unusable.
        spend=exact_sum(m.operands['spend_usd'] for m in members)
        primary_metrics=[m.operands.get('cpa',cpa(m.operands['spend_usd'],None,Status.UNAVAILABLE)) for m in members]
        status=stream_status(primary_metrics)
        if not rule and status!=Status.PENDING:status=Status.UNAVAILABLE
        count=sum(m.operands['qualifying_outcomes'] for m in members) if rule and status==Status.CONFIRMED else None
        primary=cpa(spend,count,status,ids)
        secondary_metrics=[m.operands.get('secondary',secondary_percentage(None,None,request.secondary_operator,request.secondary_limit_pct,Status.UNAVAILABLE)) for m in members]
        secondary_status=stream_status(secondary_metrics) if rule else Status.UNAVAILABLE
        usable=rule is not None and secondary_status==Status.CONFIRMED and all(m.operands['denominator'] is not None and m.operands['numerator'] is not None for m in secondary_metrics)
        numerator=sum(m.operands['numerator'] for m in secondary_metrics) if usable else None
        denominator=sum(m.operands['denominator'] for m in secondary_metrics) if usable else None
        secondary=secondary_percentage(numerator,denominator,request.secondary_operator,request.secondary_limit_pct,secondary_status,tuple(dict.fromkeys(i for m in secondary_metrics for i in m.evidence_ids)))
        if rule and secondary_status==Status.PENDING:
            secondary=replace(secondary,status=Status.PENDING,explanation='At least one required contributor is pending.')
        replace_codes={'primary_evidence','minimum_evidence','secondary_gate'}
        gates=[g for m in members for g in m.gates if g.code not in replace_codes]
        gates.append(Gate(True if rule else None,error or 'Source-backed disjoint reporting and compatibility',fact.evidence_ids if fact else ids,'pooling'))
        gates.append(Gate(status==Status.CONFIRMED and count is not None and count>0,'Confirmed pooled qualifying evidence',ids,'primary_evidence'))
        if rule and rule['minimum_outcomes'] is not None:
            gates.append(Gate(count is not None and count>=rule['minimum_outcomes'],'Minimum pooled evidence',fact.evidence_ids,'minimum_evidence'))
        per_delivery=rule and rule['secondary_aggregation']=='each_delivery'
        passes=all(m.meets_limit is True for m in secondary_metrics) if per_delivery else secondary.meets_limit is True
        gates.append(Gate(passes,'Required secondary gate at resolved aggregation level',secondary.evidence_ids,'secondary_gate'))
        operands={'spend_usd':spend,'qualifying_outcomes':count,'cpa':primary,'secondary':secondary,
                  'delivery_ids':tuple(m.delivery_id for m in members),'contributors':tuple({'delivery_id':m.delivery_id,'operands':m.operands,'evidence_ids':m.evidence_ids} for m in members),
                  'pooling_rule':rule,'individual_only':individual,'pooling_explanation':error or fact.reason,'secondary_aggregation':rule['secondary_aggregation'] if rule else None,
                  'limit_selection':first.operands.get('limit_selection')}
        if individual:
            # Keep each delivery's own count. Do not invent a combined count.
            operands['delivery_counts']=tuple({'delivery_id':m.delivery_id,'qualifying_outcomes':m.operands.get('qualifying_outcomes')} for m in members)
        reward=Fraction(count)/Fraction(spend)/100 if count is not None and spend>0 else Fraction(0)
        if request.objective=='net_value' and count is not None and spend>0:
            terms_fact=facts.get('contribution:'+first.ad_id) or facts.get('contribution')
            if terms_fact is None:gates.append(Gate(None,'Contribution terms unresolved',ids))
            else:
                operands['net_value']=net_value(spend,count,ContributionTerms.from_fact(terms_fact,registry),status,ids)
                metric=net_value_per_media_usd(spend,count,ContributionTerms.from_fact(terms_fact,registry),status,ids)
                operands['net_value_per_media_usd']=metric;reward=metric.exact_ratio/100
        result.append(replace(first,delivery_id='|'.join(m.delivery_id for m in members),maximum_cents=min(m.maximum_cents for m in members),reward_per_cent=reward,
                              gates=tuple(gates),evidence_ids=ids,operands=operands))
    return result,blockers
