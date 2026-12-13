"""Source-constrained editorial selection through the shared guarded Responses adapter."""
import re
from pathlib import Path
from uuid import uuid4
from jsonschema import Draft202012Validator, ValidationError
from .providers.openai_responses import OpenAIResponsesAdapter, request_payload
from .source_packs import content_hash, safe_output
from .ledger_validation import strict_loads
from .usage import write_trace
from .exact_json import dumps
from .models import DataError

_PROPOSAL=re.compile(r'(?:propose|sketch|design|specify|give|recommend|outline)[^.]{0,90}\b(?:test|rerun|experiment|comparison)\b',re.I)
ACTIONS = {
    'propose_image_brief':'Build a new still using the cited composition as a reference.',
    'propose_video_brief':'Build a new video opening using the cited scene as a reference.',
    'retain_as_reference':'Keep this visual as the reference for a later edit.',
    'test_as_opening':'Test using this sampled shot as the opening.',
    'adapt_peer_composition':'For a new client still, test a background treatment inspired by the cited peer composition, using the client’s featured product.',
    'test_framing':'Test a framing change while holding the other creative elements fixed.',
    'apply_authorized_crop':'Use the expressly permitted crop with the copy and CTA unchanged.',
}


def synthesis_material(root):
    return ((root/'code/prompts/synthesize_v1.txt').read_text(),
            strict_loads((root/'code/resources/synthesis_schema_v1.json').read_text()))


def creative_permissions(pack, ad_id, rule):
    """Bind reviewed permission to a specific upright rendered image transform."""
    items = [m for m in pack['media'] if m['ad_id']==ad_id and m.get('kind')=='image']
    if rule.get('requires_full_image') is True:
        return {'mode':'full_image_locked','crop_observation_ids':[]}
    if rule.get('allowed_transform')!='top_fraction_crop':
        return {'mode':'unresolved','crop_observation_ids':[]}
    from fractions import Fraction
    pct=Fraction(rule['retained_pct'])
    if not 0<pct<100 or rule.get('copy_unchanged') is not True or rule.get('cta_unchanged') is not True:
        raise DataError('Crop needs exact geometry and preserved copy/CTA')
    ids=[]
    for item in items:
        box=[0,0,item['display_width'],int(item['display_height']*pct/100)]
        ids.extend(o['observation_id'] for o in pack['creative_observations']
                   if o['asset_sha256']==item['asset_sha256'] and o['status']=='observed'
                   and o['coverage']['type']=='crop_view' and o['coverage']['parameters'].get('displayed_bbox')==box)
    return {'mode':'crop_only','crop_observation_ids':ids}


def make_catalog(plan,pack,request,comparisons):
    if plan['case_id']!=request.case_id or pack['case_id']!=request.case_id:
        raise DataError('Synthesis case mismatch')
    facts={'budget':{'text':f"The request budget is USD {request.budget_usd}.",'ids':[request.case_id]},
           'unused':{'text':f"The rollout leaves USD {plan['unallocated_budget_usd']} unused.",'ids':[request.case_id]}}
    for c in plan['candidates']:
        if 'cpa' in c.operands:
            shown=c.operands['qualifying_outcomes'] if c.operands['qualifying_outcomes'] is not None else 'unreportable'
            separate=c.operands.get('delivery_counts')
            if separate and c.operands['qualifying_outcomes'] is None:
                listed=', '.join(f"{item['delivery_id']}={item['qualifying_outcomes']}" for item in separate)
                shown=f"unreportable. Separate delivery counts without a combined count: {listed}"
            facts[c.key]={'text':f"{c.ad_id} in {c.scope_id} recorded {c.operands['spend_usd']} USD of spend. Qualifying outcomes: {shown}.",
                          'ids':list(c.evidence_ids)}
    for allocation in plan['allocations']:
        ad,scope=allocation['ad_variant_id'],allocation['scope_id']
        candidate=next(c for c in plan['candidates'] if (c.ad_id,c.scope_id)==(ad,scope))
        evidence=list(candidate.evidence_ids)
        for resource in plan['resources']:
            if candidate.key in resource.members:evidence.extend(resource.evidence_ids)
        facts['book:'+candidate.key]={'text':f"Book USD {allocation['allocation_usd']} for {ad} in {scope} under the {request.objective} objective.",
                                      'ids':list(dict.fromkeys(evidence))}
    for c in plan['candidates']:
        secondary=c.operands.get('secondary')
        if secondary:
            outcome='passes' if secondary.meets_limit is True else 'fails' if secondary.meets_limit is False else 'is unresolved against'
            facts['quality:'+c.key]={'text':f"{c.key}: the {secondary.status} {request.secondary_metric} {outcome} the {request.secondary_operator} {request.secondary_limit_pct}% limit.",
                                     'ids':list(c.evidence_ids)}
    for option in plan.get('fixed_options',()):
        if option.option_id not in plan.get('fixed_option_ids',()):continue
        if not all(p.secondary_denominator for p in option.components):continue
        numerator=sum(p.secondary_numerator for p in option.components)
        denominator=sum(p.secondary_denominator for p in option.components)
        outcomes=sum(p.outcomes for p in option.components)
        facts['book:projected:'+option.option_id]=dict(
            text=f'{option.option_id} projects {outcomes} qualifying outcomes and {numerator} uninstalls from {denominator} installs.',
            ids=list(option.evidence_ids))
    if plan['test_feasibility']:
        test=plan['test_feasibility']
        if test['minimum_known_cost_usd']>test['available_for_test_usd']:
            shortfall=test['minimum_known_cost_usd']-test['available_for_test_usd']
            facts['test_shortfall']={'text':f"The proposed test needs at least USD {test['minimum_known_cost_usd']}. Against the USD {test['available_for_test_usd']} left after rollout, the shortfall is at least USD {shortfall}.",
                                     'ids':list(test['evidence_ids'])}
    segment_metrics = {}
    from fractions import Fraction
    from decimal import Decimal
    for source in pack['sources']:
        if source['table'] != 'video_segment_metrics':
            continue
        f = source['fields']
        clicks, starts = f['cta_clicks'], int(f['playbacks_at_start'])
        if clicks is None or starts == 0:
            continue
        rate = Fraction(100 * int(clicks), starts)
        identifier = source['source_id']
        value = Decimal(rate.numerator) / Decimal(rate.denominator)
        segment_metrics[identifier] = {'clicks':int(clicks),'playbacks_at_start':starts,'exact_ratio':rate,
            'original_window_ms':[int(f['segment_start_ms']),int(f['segment_end_ms'])],'delivery_id':f['delivery_id']}
        facts['segment:'+identifier] = {'text':f"Original {f['segment_start_ms']}–{f['segment_end_ms']} ms: {clicks} CTA clicks across {starts} starting playbacks ({value:.2f} per hundred). This measures engagement.",
            'ids':[identifier,f['delivery_id']]}
    served_ads={m['ad_id'] for m in pack['media']}
    observations={o['observation_id']:{'ads':sorted(served_ads.intersection(o['referencing_ad_ids'])),'content':o['content'],'literal_text':o['literal_text'],'status':o['status'],
        'coverage':o['coverage']['type'],'window':o['coverage']['parameters'].get('window_ms'),'region':o['region'],
        'limitations':o['limitations'],'audio':o['coverage']['audio_status'],
        'original_ms':[f['actual_original_ms'] for f in o['coverage'].get('frames',[])],
        'asset_sha256':o['asset_sha256']} for o in pack['creative_observations']}
    rules=plan['ledger']['facts']
    from .comparison_analysis import reference_comparability
    references={}
    for ref in pack['reference_deliveries']:
        identifier=ref['delivery_id']
        if ref['status']!='visible':
            continue
        reviewed=rules.get('reference:'+identifier)
        reference=reference_comparability(pack,identifier,reviewed)
        references[identifier]=reference
        text=f"{identifier} served {ref['served_ad_id']} ({ref['ad_source']})."
        if reference['can_transfer_target'] is False:text+=' The resolved comparability checks preclude transferring an engagement target.'
        elif reference['can_transfer_target'] is None:text+=' Target comparability remains unresolved.'
        facts['reference:'+identifier]={'text':text,'ids':[identifier,ref['served_ad_id']]+(list(reviewed.evidence_ids) if reviewed else [])}
    designs={};permissions={}
    for key,fact in rules.items():
        if key.startswith('proposed_design:'):
            design=fact.value
            if (set(design)!={'arms','varied','held_fixed','decision_rule'} or
                any(not isinstance(design[k],list) or not all(isinstance(x,str) and x.strip() for x in design[k]) for k in ('arms','varied','held_fixed')) or
                len(set(design['arms']))!=2 or len(design['arms'])!=2 or len(design['varied'])!=1 or not design['held_fixed'] or
                set(design['varied'])&set(design['held_fixed']) or not isinstance(design['decision_rule'],str) or not design['decision_rule'].strip()):
                raise DataError('Incomplete single-change test design')
            designs[key] = {**design,'source_ids':fact.evidence_ids}
        if key.startswith('creative:'):
            ad_id=key.partition(':')[2]
            permissions[ad_id]=creative_permissions(pack,ad_id,fact.value)
    if not designs and plan['test_feasibility'] and 'test' in rules:
        terms=rules['test'].value
        slot=re.search(r'separate test slot in ([^.]+?) using the balance after',request.question,re.I)
        if slot and [a['arm_id'] for a in terms['arms']]==['control','challenger']:
            purpose=request.question.split('Use the mature evidence')[0].strip()
            if purpose and len(purpose)<350:
                designs['proposed_design:separate_slot']=dict(
                    arms=['Control: current approved creative in '+slot.group(1),
                          'Challenger: change only the requested cue. '+purpose],
                    varied=['Requested creative cue'],held_fixed=['randomized eligible audience','placement',
                        'offer','spend per arm','measurement window'],
                    decision_rule=f"Switch only after both arms mature and the challenger lowers the cost per {request.success_event.replace('_', ' ')} at equal spend while meeting {request.secondary_metric} {request.secondary_operator} {request.secondary_limit_pct}%. Otherwise keep the control.",
                    source_ids=rules['test'].evidence_ids)
    if plan.get('schedule_review') and not designs:
        schedule=plan['schedule_review']
        designs['proposed_design:signed_slot']=dict(
            arms=['Current rollout creative',schedule['change']],varied=[schedule['change']],
            held_fixed=['randomized eligible audience','placement','offer','CTA','destination','measurement window'],
            decision_rule=f"Confirm the calendar year and inventory before booking. Switch only after both arms settle if the challenger lowers cost per {request.success_event.replace('_',' ')} and meets {request.secondary_metric} {request.secondary_operator} {request.secondary_limit_pct}%. Otherwise retain the control.",
            source_ids=rules['test'].evidence_ids)
    placement_proofs={}
    for name,fact in rules.items():
        if name.startswith('delivery:') and fact.reason.startswith('Verified placement cue in '):
            oid=fact.reason.split()[-1]
            if oid not in observations:raise DataError('Missing placement cue')
            did=name.split(':')[1]
            from .placement_review import restriction,visual_detail
            from .evidence_construction import construct
            gate=restriction(pack,construct(pack),did)
            note=visual_detail(gate['observations'][oid],gate)
            if note:observations[oid]['content']+=' '+note
            placement_proofs[did]=oid
    if placement_proofs and not designs and _PROPOSAL.search(request.question):
        designs['proposed_design:served_cue']=dict(arms=['Current cleared creative','Shorten only the first sentence while keeping the same claim and approved cue.'],
            varied=['Length of first sentence'],held_fixed=['cleared visual and its timing','audience','placement','offer','CTA','destination','budget','measurement window'],
            decision_rule=f"After both randomized arms settle, switch only for lower cost per {request.success_event.replace('_',' ')} while meeting {request.secondary_metric} {request.secondary_operator} {request.secondary_limit_pct}%.",
            source_ids=[request.case_id,*placement_proofs.values()])
    proposal_note=None
    if 'apply the proposed creative edit' in request.question.lower():
        from .semantic_extraction import existing_edit,construct
        edit=existing_edit(pack,construct(pack))
        if edit:
            ad,did,region,line=edit
            facts['edit_availability']=dict(ids=[ad,did,request.case_id],text=f'The supplied edit already ran in {region} as {ad} ({did}), opening with “{line}” Reuse only the existing version if funded. Confirm inventory before the flight. No production date for a new render is established.')
    if not proposal_note and not designs and _PROPOSAL.search(request.question or ''):
        proposal_note=('The request asks for a follow-up test. That wording is not a funding constraint, so rollout planning did not wait for proposal text. '
                       'Recorded frame times and segment bounds remain available for synthesis. This plan does not invent an opening observation.')
    return {'case_id':request.case_id,'as_of':pack['as_of'],'question':request.question,'source_pack_hash':pack['pack_hash'],
            'proposal_note':proposal_note,'placement_proofs':placement_proofs,
            'ledger':{k:{'value':f.value,'source_spans':[{'id':s.source_id,'field':s.field,'quote':s.quote} for s in f.sources]} for k,f in rules.items()},
            'status':plan['status'],'objective':plan['objective'],'allocations':plan['allocations'],'unused':plan['unallocated_budget_usd'],
            'references':references,'segment_metrics':segment_metrics,'resources':plan['resources'],'test_feasibility':plan['test_feasibility'],'metrics':[
            {'key':c.key,'primary':c.operands.get('net_value_per_media_usd',c.operands.get('cpa')),'secondary':c.operands.get('secondary'),
             'gates':c.gates,'source_ids':c.evidence_ids} for c in plan['candidates']],
            'ad_fields':{s['source_id']:{k:s['fields'][k] for k in ('ad_copy','cta','ad_source')} for s in pack['sources'] if s['table']=='ads'},
            'facts':facts,'observations':observations,'comparisons':{a['comparison_id']:a for a in comparisons},
            'designs':designs,'permissions':permissions,'conditional_checks':plan['validation']}


def validate_selection(selection,catalog,schema):
    try:Draft202012Validator(schema).validate(selection)
    except ValidationError:raise DataError('Invalid synthesis schema or attempted deterministic-field override') from None
    if selection['case_id']!=catalog['case_id']:raise DataError('Wrong synthesis case')
    for key,registry in [('rationale_facts','facts'),('comparison_ids','comparisons'),('test_design_ids','designs')]:
        refs=selection[key]
        if len(refs)!=len(set(refs)) or set(refs)-catalog[registry].keys():raise DataError('Unknown, duplicate or incompatible typed fact reference: '+key)
    if not selection['rationale_facts']:raise DataError('Rationale requires grounded facts')
    if set(selection['comparison_ids'])!=set(catalog['comparisons']):raise DataError('Completed comparison omitted')
    if catalog['designs'] and not selection['test_design_ids']:
        raise DataError('Requested reviewed test design omitted')
    if catalog['test_feasibility'] is not None and len(selection['test_design_ids'])!=1:
        raise DataError('Priced proposal needs its own reviewed test design')
    for rec in selection['creative']:
        obs=catalog['observations'].get(rec['observation_id'])
        if obs is None or obs['status']!='observed' or rec['ad_id'] not in obs['ads']:raise DataError('Creative claim lacks matching viewed evidence')
        if rec['action'] in {'propose_video_brief','propose_image_brief'} and catalog['ad_fields'][rec['ad_id']]['ad_source']!='campaign':
            raise DataError('Use a client ad as the source of proposed copy/CTA')
        permission=catalog['permissions'].get(rec['ad_id'],{})
        if rec['action']=='adapt_peer_composition' and catalog['ad_fields'][rec['ad_id']]['ad_source']!='peer':
            raise DataError('Peer inspiration requires an actual peer creative')
        if rec['action']=='apply_authorized_crop' and rec['observation_id'] not in permission.get('crop_observation_ids',[]):
            raise DataError('Crop lacks permission for the actual transform')
        if rec['action']=='test_as_opening' and obs['coverage']!='video_targeted_sampled':
            raise DataError('Opening hypothesis requires viewed target-window samples')
        if rec['action']!='retain_as_reference' and permission.get('mode')=='full_image_locked':
            raise DataError('Creative edit contradicts the lock')
    return selection


def deterministic_selection(catalog,schema):
    """Source-bound editorial fallback after bounded model failures."""
    designs=sorted(catalog['designs'])
    if catalog['test_feasibility'] is not None and len(designs)!=1:
        raise DataError('Priced proposal lacks one unambiguous reviewed design')
    facts=catalog['facts']
    chosen=[key for key in ('budget',) if key in facts]
    chosen.extend(sorted(k for k in facts if k.startswith(('book:','quality:'))))
    chosen.extend(sorted('reference:'+key for key,value in catalog['references'].items()
                         if value.get('can_transfer_target') is not True and 'reference:'+key in facts))
    if 'unused' in facts:chosen.append('unused')
    if 'test_shortfall' in facts:chosen.append('test_shortfall')
    if 'edit_availability' in facts:chosen.append('edit_availability')
    creative=[]
    for allocation in catalog['allocations']:
        ad=allocation['ad_variant_id']
        permission=catalog['permissions'].get(ad,{})
        if permission.get('mode')=='crop_only':
            ids=permission.get('crop_observation_ids') or []
            if not ids:raise DataError('Authorized crop lacks viewed render')
            creative.append({'ad_id':ad,'observation_id':ids[0],'action':'apply_authorized_crop'})
    result={'case_id':catalog['case_id'],'rationale_facts':chosen,'creative':creative,
            'comparison_ids':sorted(catalog['comparisons']),'test_design_ids':designs}
    return validate_selection(result,catalog,schema)


def synthesize(repository,catalog,config,adapter=None,*,explicit_final_run=False,cache_dir=None,trace_dir=None,receipt=None,cache_only=False):
    adapter=adapter or OpenAIResponsesAdapter(config)
    prompt,schema=synthesis_material(repository.root)
    def build(repair=None):
        if config.stage_policy:
            from .preflight_wire import render
            from .stage_policy import SYNTHESIS
            return render(config,repository.root,SYNTHESIS,catalog,repair)
        wire=request_payload(config,prompt,schema,catalog,repair)
        wire['text']['format']['name']='campaign_recommendation_synthesis'
        return wire
    payload=build()
    base=repository.root/'code/campaign_agent'
    code_hash=content_hash({str(p.relative_to(base)):p.read_text() for p in sorted(base.rglob('*.py'))})
    key=content_hash({'stage':'synthesis-v1','code_hash':code_hash,'payload':payload,'mode':adapter.mode})
    cache=safe_output(Path(cache_dir or config.llm_cache_dir)/'synthesis'/(key+'.json'),repository)
    trace=safe_output(Path(trace_dir or config.trace_dir)/'synthesis'/(uuid4().hex+'.json'),repository)
    if cache.exists():
        data=strict_loads(cache.read_text())
        selection=validate_selection(data['selection'],catalog,schema)
        if data['key']!=key or data['digest']!=content_hash(selection):raise DataError('Invalid synthesis cache')
        write_trace(trace,{'execution':'cache','origin_mode':adapter.mode,'key':key,'actual_provider_requests':0})
        if receipt is not None:receipt.update(execution='cache')
        return selection
    if cache_only:raise DataError('No validated synthesis cache for interrupted dispatch; reconcile before retry')
    from .full_run import authorized as full_authorized, SCOPE as FULL_SCOPE
    if full_authorized(config,catalog['case_id']):
        import sqlite3
        with sqlite3.connect(config.budget_state_path) as db:
            completed=db.execute("SELECT COUNT(*) FROM api_attempts WHERE case_id=? AND stage='recommendation_synthesis' AND authorization_scope=? AND accounting_status='reported'",
                                 (catalog['case_id'],FULL_SCOPE)).fetchone()[0]
        if completed>=2:
            from .checkpoint_io import save
            result=deterministic_selection(catalog,schema)
            save(cache,{'key':key,'digest':content_hash(result),'selection':result})
            if receipt is not None:receipt.update(execution='deterministic')
            return result
    adapter.authorize(explicit_final_run)
    resumed=False
    if full_authorized(config,catalog['case_id']):
        from .providers.openai_responses import parse_response
        prior=[]
        for path in (Path(trace_dir or config.trace_dir)/'synthesis').glob('*.json'):
            item=strict_loads(path.read_text(encoding='utf-8'))
            if item.get('case_id')==catalog['case_id'] and item.get('validation_issue') and item.get('raw_response'):
                prior.append(item)
        if len(prior)==1:
            try:
                response=parse_response(prior[0]['raw_response'])
                validate_selection(response,catalog,schema)
            except DataError as error:
                payload=build({'issue':str(error)})
                resumed=True
    for index in range(1 if resumed else min(2,config.max_attempts_per_case)):
        attempt=adapter.dispatch(catalog['case_id'],payload,stage='recommendation_synthesis',explicit_final_run=explicit_final_run)
        issue=None
        try:
            if attempt.error_code:raise DataError(attempt.error_code)
            result=validate_selection(attempt.data,catalog,schema)
        except DataError as error:issue=str(error)
        write_trace(trace.with_stem(trace.stem+f'-{index}'),{'stage':'synthesis','execution':adapter.mode,'key':key,'case_id':catalog['case_id'],
            'attempt':index+1,'repair':bool(index or resumed),'raw_response':attempt.response,'validation_issue':issue,'elapsed_seconds':attempt.elapsed_seconds,
            'reservation':attempt.reservation,'accounting':attempt.accounting,'actual_provider_requests':int(adapter.mode=='live')},(config.api_key,))
        if issue is None:
            from .checkpoint_io import save
            save(cache,{'key':key,'digest':content_hash(result),'selection':result})
            if receipt is not None:receipt.update(execution=adapter.mode)
            return result
        if attempt.error_code:break
        payload=build({'issue':issue})
    result=deterministic_selection(catalog,schema)
    from .checkpoint_io import save
    save(cache,{'key':key,'digest':content_hash(result),'selection':result})
    write_trace(trace.with_stem(trace.stem+'-deterministic'),{'stage':'synthesis','execution':'local',
        'case_id':catalog['case_id'],'reason':'Bounded model selection invalid; source-bound fallback used',
        'actual_provider_requests':0})
    if receipt is not None:receipt.update(execution='deterministic')
    return result
