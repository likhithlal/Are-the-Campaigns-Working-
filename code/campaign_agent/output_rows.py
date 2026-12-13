"""UTF-8 preview rows using the published eight-column contract."""
import csv
from pathlib import Path
from .exact_json import dumps
from .metrics import ratio_value
from .models import Status,DataError
from .synthesis import ACTIONS,validate_selection
from .ledger_validation import strict_loads

HEADER=('case_id','allocations_json','unallocated_budget_usd','decision_metrics_json','creative_recommendations_json',
        'comparisons_json','evidence_refs_json','rationale')


def metric_row(candidate,request):
    o=candidate.operands
    primary=o.get('cpa')
    name='cost_per_outcome';unit='USD';value=primary.value if primary else None
    status=primary.status if primary else Status.UNAVAILABLE
    if request.objective=='net_value':
        name='net_value'
        net=o.get('net_value')
        value=net.value if net else None
        status=net.status if net else Status.UNAVAILABLE
    elif request.objective=='max_confirmed_outcomes':
        name=request.success_event;unit='count';value=o.get('qualifying_outcomes') if status==Status.CONFIRMED else None
    secondary=o.get('secondary')
    sec={'name':request.secondary_metric,'unit':'percent','operator':request.secondary_operator,'limit':request.secondary_limit_pct,
         'status':secondary.status if secondary else Status.UNAVAILABLE,'value':secondary.value if secondary else None,
         'meets_limit':secondary.meets_limit if secondary else None}
    if secondary:sec.update({k:secondary.operands[k] for k in ('numerator','denominator')})
    if o.get('secondary_aggregation')=='each_delivery':
        sec['aggregation']='each_delivery'
        sec['delivery_gates']=[{'delivery_id':p['delivery_id'],'meets_limit':p['operands']['secondary'].meets_limit} for p in o['contributors']]
    if 'bounded_gate' in o:sec['bounded_audit']=o['bounded_gate']
    row={'ad_variant_id':candidate.ad_id,'scope':{'scope_id':candidate.scope_id},'spend_usd':o['spend_usd'],
         'qualifying_outcomes':o.get('qualifying_outcomes'),'primary':{'name':name,'unit':unit,'value':value,'status':status},'secondary':sec}
    if o.get('delivery_counts'):
        row['delivery_counts']=[{'delivery_id':item['delivery_id'],'qualifying_outcomes':item['qualifying_outcomes']} for item in o['delivery_counts']]
    return row


def completed_row(analysis):
    def display(value):
        return 'unreportable' if value is None else format(value,'.4f').rstrip('0').rstrip('.') if hasattr(value,'as_tuple') else str(value)
    parts=[]
    for arm in analysis['arm_results']:
        p=arm['primary'];s=arm['secondary']
        if arm.get('qualifying_outcomes') is None and arm.get('delivery_counts'):
            listed=', '.join(f"{item['delivery_id']}={item['qualifying_outcomes']}" for item in arm['delivery_counts'])
            count_text='Separate delivery counts without a combined count: '+listed
        else:
            count_text=str(arm['qualifying_outcomes']) if arm['qualifying_outcomes'] is not None else 'unreportable'
        parts.append(f"{arm['arm_id']} ({', '.join(arm['delivery_ids'])}): USD {arm['spend_usd']} spend, {count_text} qualifying outcomes, {p.name} {display(p.value)} ({p.status}), secondary {s.operands['numerator']}/{s.operands['denominator']} = {display(s.value)}% ({s.status}, meets limit {s.meets_limit}).")
    return {k:analysis[k] for k in ('status','comparison_id','arms','varied','held_fixed')} | {
        'finding':' '.join(parts+[f"Attribution to {analysis['causal_target']}: {analysis['causal_credit']}."]+analysis['limitations']),
        'arm_results':analysis['arm_results'],'descriptive_differences':analysis['descriptive_differences']}


def assemble(request,plan,catalog,selection,schema):
    validate_selection(selection,catalog,schema)
    if plan['status'] not in ('optimal','conditional','qualified') or plan['validation']['status'] not in ('passed','conditional'):
        raise DataError('Unresolved or infeasible plan cannot become a submission-shaped answer')
    if not plan['allocations'] and request.budget_usd and not plan['fixed_options'] and not all(
        any(g.passed is False for g in c.gates) or (request.objective=='net_value' and c.reward_per_cent<=0 and c.fundable)
        or c.maximum_cents==0 for c in plan['candidates']):
        raise DataError('Empty allocation lacks resolved abstention basis')
    if not plan['allocations'] and request.budget_usd and not plan['candidates']:
        raise DataError('Missing evidence cannot authorize an empty answer')
    allocations=[{'ad_variant_id':a['ad_variant_id'],'scope':{'scope_id':a['scope_id']},'allocation_usd':a['allocation_usd']} for a in plan['allocations']]
    evidence={}
    def cite(ids,detail):
        for i in ids:
            if detail not in evidence.setdefault(i,[]):evidence[i].append(detail)
    metrics=[]
    for candidate in plan['candidates']:
        metrics.append(metric_row(candidate,request));cite(candidate.evidence_ids,'Historical operands and applicability for '+candidate.key)
    for resource in plan['resources']:cite(resource.evidence_ids,resource.reason)
    for fact in plan['ledger']['facts'].values():cite(fact.evidence_ids,fact.reason)
    creative=[]
    for rec in selection['creative']:
        obs=catalog['observations'][rec['observation_id']]
        ref=obs['content']
        if obs['window']:ref+=f" Sampled original window {obs['window'][0]}–{obs['window'][1]} ms."
        target_ad=rec['ad_id']
        change=ACTIONS[rec['action']]
        if rec['action'] in {'propose_image_brief','propose_video_brief'}:
            fields=catalog['ad_fields'][target_ad]
            change+=f" Scene reference: {obs['content']}"
            if fields['ad_copy']:change+=f" Use the supplied copy: {fields['ad_copy']}"
            if fields['cta']:change+=f" Keep the placement CTA label: {fields['cta']}."
            cite([target_ad],'Supplied copy and structured CTA for proposed creative')
            target_ad=None
        if rec['action']=='adapt_peer_composition':
            cite([target_ad],'Peer composition used only for creative inspiration')
            target_ad=None
        creative.append({'ad_variant_id':target_ad,'element':obs['coverage'],'proposed_change':change,'reference':ref})
        cite([rec['observation_id']],ref)
    for a in allocations:
        perm=catalog['permissions'].get(a['ad_variant_id'],{})
        if perm.get('mode')=='crop_only' and not any(r['ad_id']==a['ad_variant_id'] and r['action']=='apply_authorized_crop' for r in selection['creative']):
            raise DataError('Booked creative omits required rendered crop')
    comparisons=[]
    for identifier in selection['comparison_ids']:
        analysis=catalog['comparisons'][identifier]
        comparisons.append(completed_row(analysis));cite(analysis['evidence_ids'],'Assignment, variation and controls for '+identifier)
    for identifier in selection['test_design_ids']:
        design=catalog['designs'][identifier]
        item={'status':'proposed','comparison_id':None,**{k:design[k] for k in ('arms','varied','held_fixed','decision_rule')}}
        if plan['test_feasibility']:item.update(plan['test_feasibility']);item['feasibility_status']=item['status'];item['status']='proposed'
        comparisons.append(item);cite(design['source_ids'],'Scope and decision terms for proposed contrast')
    for k in selection['rationale_facts']:
        cite(catalog['facts'][k]['ids'],catalog['facts'][k]['text'])
    rationale=' '.join(catalog['facts'][i]['text'] for i in selection['rationale_facts'])
    if plan.get('schedule_review'):
        t=plan['test_feasibility']
        rationale+=' Keep the test separate from rollout. The year is unspecified, so confirm calendar dates before booking.'
        for slot in t['quoted_slots']:
            cost=('at least ' if slot['price_is_floor'] else '')+'USD '+str(slot['quoted_cost_usd'])
            rationale+=f" {slot['slot']} costs {cost} against USD {t['available_for_test_usd']} left and requires {slot['delivery_days']} delivery days plus {slot['review_days']} review days."
            if not slot['sample_sufficient']:rationale+=f" Secure {slot['required_per_arm']-slot['available_per_arm']} more eligible participants per arm."
            if not slot['fits_same_month_window']:rationale+=' Start earlier or move the review later.'
            if not slot['fits_quoted_budget']:rationale+=' Additional budget is required.'
    withheld=[c for c in plan['candidates'] if c.operands.get('withheld_cohort')]
    if withheld:
        if not allocations:raise DataError('Cohort uncertainty alone cannot justify blanket abstention')
        for c in withheld:
            rationale+=' Withhold '+c.key+' until audience fit is confirmed. Historical results describe that cohort only.'
            cite([c.scope_id,c.delivery_id],'Historical audience requiring rollout confirmation')
    if catalog.get('placement_proofs'):
        if not allocations:raise DataError('No funded independently reviewed creative')
        for c in plan['candidates']:
            if any(g.code=='placement_withheld' for g in c.gates):
                rationale+=' Hold '+c.key+' until separate placement evidence is verified.'
            oid=catalog['placement_proofs'].get(c.delivery_id)
            if not oid:continue
            obs=catalog['observations'][oid]
            proof=obs['content']
            if obs['window']:proof+=f" Sampled source window {obs['window'][0]}–{obs['window'][1]} ms."
            if obs['literal_text']:proof+=' Visible text: '+obs['literal_text']
            proof+=' Served copy: '+catalog['ad_fields'][c.ad_id]['ad_copy']
            cite([oid,c.ad_id],proof)
            creative.append(dict(ad_variant_id=c.ad_id,element=obs['coverage'],proposed_change='Keep the cited placement cue and served CTA unchanged.',reference=proof))
    described_regions=set()
    for ad,permission in catalog['permissions'].items():
        if permission['mode'] not in {'full_image_locked','crop_only'}:continue
        for span in catalog['ledger']['creative:'+ad]['source_spans']:
            oid=span['id']
            observation=catalog['observations'].get(oid)
            if (oid in described_regions or not observation or observation['status']!='observed' or
                observation['coverage']!='image_region' or not observation['literal_text'] or ad not in observation['ads']):continue
            described_regions.add(oid)
            rationale+=' Viewed region text: '+observation['literal_text']+'. '+' '.join(observation['limitations'])
            cite([oid],'Viewed region transcription and inspection limits')
    for c in plan['candidates']:
        if any(g.code=='locked_render' and g.passed is False for g in c.gates):
            rationale+=' '+c.key+' cannot run the locked full image under the placement address rule.'
        if c.operands.get('contributors') and not c.operands.get('pooling_rule'):
            rationale+=' '+c.key+' has no verified combined qualifying count. Keep the batch results separate.'
            if c.operands['cpa'].status=='pending':
                rationale+=' Wait for publication verification on all assigned batches before financing this edit.'
    if any(c.operands.get('booking_basis') for c in plan['candidates']):
        rationale+=' Use the incumbent’s standalone eligible delivery as a descriptive booking baseline. Self-selection and overlapping exposure prevent carrying a measured challenger gain into the booking.'
    if any(c.operands.get('individual_only') for c in plan['candidates']):
        rationale+=' Rank only options with confirmed placement evidence. No comparison of pooled treatment efficiency or claim of crop-specific lift is supported.'
    if plan['status']=='conditional':rationale+=' Conditional booking under the explicit-cap-only assumption. Capacity units and enforcement remain unresolved.'
    note=catalog.get('proposal_note')
    if note:
        rationale+=' '+note
        cite([request.case_id],note)
    return dict(zip(HEADER,(request.case_id,dumps(allocations),format(plan['unallocated_budget_usd'],'f'),dumps(metrics),dumps(creative),dumps(comparisons),
                            dumps([{'source_id':i,'detail':' | '.join(v)} for i,v in sorted(evidence.items())]),rationale)))


def write_previews(path,rows,root):
    path=Path(path).resolve();allowed=(Path(root)/'work/phase2').resolve()
    if allowed not in path.parents or path.name=='output.csv' or path.suffix!='.csv':raise DataError('Preview CSV must be under work/phase2')
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=HEADER);writer.writeheader();writer.writerows(rows)
