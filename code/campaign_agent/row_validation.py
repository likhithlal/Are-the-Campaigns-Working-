"""Reconstruct a submission preview from original evidence before accepting it."""
from decimal import Decimal
from .comparison_analysis import analyze_comparison,DesignFacts
from .constraints import read_reviewed_ledger
from .exact_json import cents,dumps
from .ledger_validation import strict_loads
from .models import DataError
from .planning import plan_case
from .output_rows import HEADER,assemble
from .source_packs import SourcePackBuilder
from .synthesis import make_catalog,synthesis_material


def row_context(repo,request,ledger,authority=None,builder=None):
    plan=plan_case(repo,request,ledger,authority)
    pack=(builder or SourcePackBuilder(repo)).build(request)
    from .relative_schedule import qualify
    qualify(plan,pack)
    records=repo.case_records(request)['ab_tests']
    visible={r.comparison_id for r in records if r.reported_on<=request.as_of}
    from .cli import source_registry
    registry=source_registry([r for rows in repo.tables.values() for r in rows]+[request]+list(repo.briefs.values()))
    from .source_packs import pack_registry
    for key,value in pack_registry(pack).items():
        registry[key]=value
        registry[(str((repo.root/key[0]).resolve()),key[1],key[2])]=value
    designs=[]
    for cid in sorted(visible):
        fact=plan['ledger']['facts'].get('comparison:'+cid)
        if fact is None:raise DataError('Unresolved design for cutoff-visible comparison '+cid)
        design=DesignFacts.from_fact(fact,registry)
        if design.comparison_id!=cid:raise DataError('Wrong comparison design identity')
        deliveries={d.delivery_id:d for d in repo.tables['delivery_report']}
        ads={a.ad_id:a for a in repo.tables['ads']}
        ctas={ads[deliveries[r.delivery_id].ad_id].cta for r in records if r.comparison_id==cid and r.reported_on<=request.as_of}
        if len(ctas)>1 and 'CTA' not in design.varied:raise DataError('Recorded CTA differences missing from varied elements')
        designs.append(analyze_comparison(records,design,plan['candidates'],request.as_of))
    return plan,pack,make_catalog(plan,pack,request,designs)


def validate_row(row,repo,request,ledger,selection,authority=None):
    try:
        if tuple(row)!=HEADER or row['case_id']!=request.case_id:raise DataError('Wrong header or case')
        plan,pack,catalog=row_context(repo,request,ledger,authority)
        schema=synthesis_material(repo.root)[1]
        from .placement_review import verify_placements
        verify_placements(plan,pack)
        expected=assemble(request,plan,catalog,selection,schema)
        sources={s['source_id'] for s in pack['sources']}
        # Separate user authorization is never a dataset record.
        for c in plan['candidates']:sources.update(c.conditional_evidence_ids)
        for k in HEADER:
            if k.endswith('_json'):
                values=strict_loads(row[k])
                if not isinstance(values,list) or any(not isinstance(v,dict) for v in values):raise DataError('Invalid array of objects in '+k)
                if k=='evidence_refs_json' and any(v.get('source_id') not in sources for v in values):raise DataError('Unknown or cutoff-invisible evidence reference')
                if dumps(values)!=dumps(strict_loads(expected[k])):raise DataError('Conflict with reconstructed evidence in '+k)
            elif row[k]!=expected[k]:raise DataError('Conflict with reconstructed decision in '+k)
        verify_metric_operands(strict_loads(row['decision_metrics_json']),plan,pack,request)
        if sum(cents(a['allocation_usd']) for a in strict_loads(row['allocations_json']))+cents(Decimal(row['unallocated_budget_usd']))!=cents(request.budget_usd):
            raise DataError('Budget reconciliation failed')
        return {'status':plan['validation']['status'],'feasibility':plan['validation'],'optimality':plan['status'],'violations':[]}
    except (ValueError,KeyError,TypeError) as exc:return {'status':'failed','violations':[str(exc)]}


def verify_metric_operands(items,plan,pack,request):
    """Check the displayed operands against the original selected publication rows."""
    from decimal import Decimal
    from fractions import Fraction
    from .metrics import ratio_value
    from .models import Status
    visible={s['source_id']:s['fields'] for s in pack['sources']}
    rows={(m['scope']['scope_id'],m['ad_variant_id']):m for m in items}
    if len(rows)!=len(items):raise DataError('Duplicate metric key')
    for c in plan['candidates']:
        item=rows.get((c.scope_id,c.ad_id))
        if item is None:raise DataError('Candidate missing from metric rows')
        parts=c.operands.get('contributors',[{'delivery_id':c.delivery_id,'operands':c.operands}])
        spend=sum((Decimal(visible[p['delivery_id']]['spend_usd']) for p in parts),Decimal(0))
        if spend!=item['spend_usd']:raise DataError('Historical spend does not match distinct delivered batches')
        counts=[];nums=[];dens=[]
        for part in parts:
            for name,expected_event in [('outcome_selection',request.success_event),('secondary_selection',request.secondary_metric)]:
                sel=part['operands'].get(name)
                if sel is None or sel.selected is None:continue
                raw=visible.get(sel.selected.report_id)
                if not raw or raw['reported_on']>str(request.as_of) or raw['delivery_id']!=part['delivery_id']:
                    raise DataError('Selected report absent, future-published or for another delivery')
                if name=='outcome_selection':
                    if raw['stage']!='outcome' or raw['event']!=expected_event:raise DataError('Wrong outcome stream')
                    if raw['count'] is not None and sel.status==Status.CONFIRMED:counts.append(int(raw['count']))
                else:
                    if raw['metric']!=expected_event:raise DataError('Wrong secondary stream')
                    if raw['numerator'] is not None and raw['denominator'] is not None and sel.status==Status.CONFIRMED:
                        nums.append(int(raw['numerator']));dens.append(int(raw['denominator']))
        if item['primary']['status']=='confirmed':
            if len(counts)!=len(parts) or sum(counts)!=item['qualifying_outcomes']:raise DataError('Confirmed outcome operands disagree with selected reports')
            if request.objective=='cost_per_outcome':
                expected=ratio_value(spend,sum(counts)) if sum(counts) else None
                if expected!=item['primary']['value']:raise DataError('Primary CPA inconsistent with selected operands')
        secondary=item['secondary']
        if secondary['status']=='confirmed':
            if len(nums)!=len(parts) or sum(nums)!=secondary['numerator'] or sum(dens)!=secondary['denominator'] or sum(dens)<=0:
                raise DataError('Confirmed secondary operands disagree with selected reports')
            exact=Fraction(100*sum(nums),sum(dens));limit=Fraction(request.secondary_limit_pct)
            passes=exact<=limit if request.secondary_operator=='<=' else exact>=limit
            if secondary['meets_limit'] is not passes or secondary['value']!=ratio_value(exact.numerator,exact.denominator):
                raise DataError('Threshold or rate inconsistent with selected reports')
        elif secondary['meets_limit'] is not None:raise DataError('Unsettled secondary has a pass/fail decision')
