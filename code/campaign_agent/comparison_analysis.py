"""Descriptive comparison results and bounded design interpretation.

Design facts must be normalized source-backed ledger inputs. No text classifier
or significance assumption is used here; the model never calculates arm metrics.
"""
from dataclasses import dataclass
from .models import DataError,Status


@dataclass(frozen=True)
class DesignFacts:
    comparison_id:str
    assignment:str
    varied:tuple[str,...]
    held_fixed:tuple[str,...]
    population_comparable:bool|None
    window_comparable:bool|None
    metric_comparable:bool|None
    overlap:bool|None
    verification_open:bool|None
    evidence_ids:tuple[str,...]

    @classmethod
    def from_fact(cls,fact,registry):
        raw=fact.validate(registry)
        expected={'comparison_id','assignment','varied','held_fixed','population_comparable',
                  'window_comparable','metric_comparable','overlap','verification_open'}
        if set(raw)-{'booking_basis'}!=expected:raise DataError('Incomplete or extra comparison-design facts')
        if raw['assignment'] not in {'randomized','observational','unresolved'}:raise DataError('Invalid assignment method')
        for k in ('population_comparable','window_comparable','metric_comparable','overlap','verification_open'):
            if raw[k] is not None and type(raw[k]) is not bool:raise DataError('Comparison condition must be Boolean or unresolved')
        for k in ('varied','held_fixed'):
            if not isinstance(raw[k],(list,tuple)) or any(not isinstance(x,str) or not x for x in raw[k]):raise DataError('Design elements must be explicit strings')
            if len(raw[k])!=len(set(raw[k])):raise DataError('Repeated design element')
        if set(raw['varied'])&set(raw['held_fixed']):raise DataError('An element cannot be varied and held fixed')
        return cls(raw['comparison_id'],raw['assignment'],tuple(raw['varied']),tuple(raw['held_fixed']),
                   *(raw[k] for k in ('population_comparable','window_comparable','metric_comparable','overlap','verification_open')),fact.evidence_ids)


def analyze_comparison(records,design,candidates,cutoff):
    relevant=[r for r in records if r.comparison_id==design.comparison_id and r.reported_on<=cutoff]
    if not relevant:raise DataError('Comparison is absent or published after cutoff')
    arms={};delivery_arm={}
    for r in relevant:
        previous=delivery_arm.setdefault(r.delivery_id,r.arm_id)
        if previous!=r.arm_id:raise DataError('Shared delivery assigned to multiple arms')
        arms.setdefault(r.arm_id,set()).add(r.delivery_id)
    arm_results=[];all_confirmed=True
    for arm,delivery_ids in sorted(arms.items()):
        matches=[];used=set()
        for c in candidates:
            member_ids=set(c.operands.get('delivery_ids',(c.delivery_id,)))
            if not member_ids&delivery_ids:continue
            if not member_ids<=delivery_ids:raise DataError('Pooled candidate crosses comparison-arm boundary')
            if member_ids&used:raise DataError('Comparison repeats a delivery through multiple candidates')
            used.update(member_ids);matches.append(c)
        if used!=delivery_ids:raise DataError('Arm metrics omit assigned deliveries')
        # Multi-delivery arms need a canonical, authorized pool. Never sum independent option summaries.
        if len(matches)!=1:
            from .metrics import cpa, secondary_percentage
            from .pooling import exact_sum
            spend=exact_sum(c.operands['spend_usd'] for c in matches)
            ids=tuple(dict.fromkeys(i for c in matches for i in c.evidence_ids))
            sec=matches[0].operands['secondary'].operands
            arm_results.append({'arm_id':arm,'delivery_ids':sorted(delivery_ids),'ad_variant_id':None,'scope_id':None,
                                'spend_usd':spend,'qualifying_outcomes':None,
                                'primary':cpa(spend,None,Status.UNAVAILABLE,ids),
                                'secondary':secondary_percentage(None,None,sec['operator'],sec['limit_pct'],Status.UNAVAILABLE,ids),
                                'contributors':[{'key':c.key,'delivery_id':c.delivery_id,'primary':c.operands.get('cpa'),'secondary':c.operands.get('secondary')} for c in matches],
                                'pooling':'Unresolved or incompatible groups across assigned arm','evidence_ids':ids})
            all_confirmed=False
            continue
        c=matches[0];primary=c.operands.get('cpa');secondary=c.operands.get('secondary')
        if primary is None or secondary is None:raise DataError('Arm lacks deterministic metric operands')
        if c.objective=='net_value':
            from .metrics import MetricResult
            primary=c.operands.get('net_value',MetricResult('net_value',None,Status.UNAVAILABLE,{},c.evidence_ids,'Contribution unresolved'))
        elif c.objective=='max_confirmed_outcomes':
            from .metrics import MetricResult
            primary=MetricResult('qualifying_outcomes',c.operands['qualifying_outcomes'],primary.status,primary.operands,c.evidence_ids,'Selected qualifying count')
        all_confirmed &= primary.status==Status.CONFIRMED and secondary.status==Status.CONFIRMED
        contributors=[{'delivery_id':part['delivery_id'],'primary':part['operands'].get('cpa'),
                       'secondary':part['operands'].get('secondary'),'evidence_ids':part['evidence_ids']}
                      for part in c.operands.get('contributors',())]
        arm_row={'contributors':contributors,'arm_id':arm,'delivery_ids':sorted(delivery_ids),'ad_variant_id':c.ad_id,'scope_id':c.scope_id,
                 'spend_usd':c.operands['spend_usd'],'qualifying_outcomes':c.operands.get('qualifying_outcomes'),
                 'primary':primary,'secondary':secondary,'evidence_ids':c.evidence_ids}
        if c.operands.get('delivery_counts'):arm_row['delivery_counts']=list(c.operands['delivery_counts'])
        arm_results.append(arm_row)
    reasons=[]
    if len(arms)<2:reasons.append('Fewer than two arms')
    if design.assignment!='randomized':reasons.append('Randomized assignment unresolved or absent')
    for label,value in [('population',design.population_comparable),('window',design.window_comparable),('metric',design.metric_comparable)]:
        if value is not True:reasons.append(label+' comparability unresolved or incompatible')
    if design.overlap is not False:reasons.append('Overlap/contamination present or unresolved')
    if design.verification_open is not False:reasons.append('Verification open or unresolved')
    if not all_confirmed:reasons.append('Pending, partial or unavailable arm evidence')
    if not design.varied:reasons.append('Changed elements unresolved')
    causal='supported' if not reasons else 'limited' if any(a['primary'].status==Status.CONFIRMED for a in arm_results) else 'unavailable'
    target='package' if len(design.varied)>1 else design.varied[0] if design.varied else None
    if len(design.varied)>1:reasons.append('Multiple elements changed; individual-element credit unavailable')
    deltas=[]
    if len(arm_results)==2:
        a,b=arm_results
        if a['primary'].status==b['primary'].status==Status.CONFIRMED:
            deltas.append({'metric':'qualifying_outcomes','arm_a':a['arm_id'],'arm_b':b['arm_id'],
                           'difference_b_minus_a':b['qualifying_outcomes']-a['qualifying_outcomes'],
                           'equal_spend':a['spend_usd']==b['spend_usd']})
    return {'status':'analyzed','comparison_id':design.comparison_id,'arms':sorted(arms),'varied':list(design.varied),
            'held_fixed':list(design.held_fixed),'arm_results':arm_results,'descriptive_differences':deltas,
            'causal_credit':causal,'causal_target':target,'individual_element_credit':causal if len(design.varied)==1 else 'unavailable',
            'limitations':reasons,'significance':'not assessed; no supported significance calculation supplied',
            'evidence_ids':tuple(dict.fromkeys(design.evidence_ids+tuple(r.source.source_id for r in relevant))),
            'design_excerpts':list(dict.fromkeys(r.assignment_method for r in relevant))}


def reference_identity(pack,delivery_id,claimed_source=None):
    records=[r for r in pack['reference_deliveries'] if r['delivery_id']==delivery_id]
    if len(records)!=1 or records[0]['status']!='visible':raise DataError('Reference delivery is missing or not cutoff-visible')
    actual=records[0]
    if claimed_source is not None and claimed_source!=actual['ad_source']:raise DataError('Reference prose contradicts actual served ad_source')
    return {**actual,'comparability':'unresolved until goal, audience and measurement-window restrictions are source-resolved'}


def reference_comparability(pack, delivery_id, fact=None):
    """A reference needs independently resolved goal, audience and window checks."""
    from .source_packs import pack_registry
    result=reference_identity(pack,delivery_id)
    if fact is None:return {**result,'can_transfer_target':None}
    portable=pack_registry(pack)
    registry=dict(portable)
    for span in fact.sources:
        for (path,identifier,field),value in portable.items():
            if (identifier,field)==(span.source_id,span.field) and (span.path==path or span.path.endswith('/'+path)):
                registry[(span.path,identifier,field)]=value
    terms=fact.validate(registry)
    if terms.get('delivery_id')!=delivery_id or terms.get('ad_source')!=result['ad_source']:
        raise DataError('Reference comparability assertion conflicts with served identity')
    checks=[terms.get(k) for k in ('goal_matches','audience_matches','window_matches')]
    if any(v is not None and type(v) is not bool for v in checks):raise DataError('Invalid reference compatibility judgment')
    return {**result,'can_transfer_target':False if False in checks else True if all(v is True for v in checks) else None,
            'checks':terms,'evidence_ids':fact.evidence_ids}
