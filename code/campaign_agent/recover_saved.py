"""Replay failed live extractions, including the original targeted repair, offline."""
from collections import Counter
import re
from .batch import locked, read, save, file_hash, row_context, assemble, validate_row, synthesis_material
from .loaders import Repository
from .config import load_config
from .stage_policy import activate
from .providers.openai_responses import parse_response
from .semantic_extraction import process_response
from .synthesis import deterministic_selection
from .models import DataError


def group_failure(stage,reason):
    """Diagnostic grouping only. The full reason remains authoritative."""
    if stage!='extraction':return stage
    categories=[
        ('economics',r'incentive|contribution|economics'),
        ('minimum',r'minimum evidence|minimum field|minimum threshold|confirmed outcomes|check.minimum'),
        ('approval',r'approval|approved|handoff|crop|visual'),
        ('reference',r'peer|reference'),
        ('reservation',r'reserv|fixed.only|package price|whole.outcome'),
        ('test',r'\btest\b|test_date|test_slot|date role'),
        ('comparison',r'comparison|CTA|assignment|arm|overlap'),
        ('allocation',r'allocation|budget|split|spend'),
        ('measurement',r'window|secondary|outcome|stream|cohort|reconciliation'),
        ('schema',r'schema|represent|operand|task')]
    return next((label for label,pattern in categories if re.search(pattern,reason,re.I)),'other')


def replay(repo,config,pack,paths,clarify=None):
    retained=[]
    report=None
    for path in sorted(paths,key=lambda p:int(p.stem.split('.')[-1])):
        trace=read(path)
        identity=trace['hashes']
        if trace.get('case_id')!=pack['case_id']:continue
        if (identity.get('mode')!='live' or identity.get('pack_hash')!=pack['pack_hash']
                or identity['generation']['model']!=config.model):continue
        try:wire=parse_response(trace['raw_response'])
        except DataError:continue
        replacements=None
        if trace['repair']:
            replacements=list(trace['repair_feedback']['missing'])
        else:retained=[]
        provenance=dict(identity,saved_trace=str(path.relative_to(repo.root)),provider_request_id=trace['request_id'])
        if not trace['repair'] and 'reservation' in wire.get('decisions',{}):
            from .signed_terms import fixed_bundle
            from .evidence_construction import construct
            terms=fixed_bundle(construct(pack))
            if terms:
                wire['decisions'].update(terms)
                provenance['source_rebinding']=sorted(terms)
        doc,report,retained=process_response(wire,pack,repo.root,provenance,retained,replacements)
        if doc and report['status']=='valid':return doc
        if not trace['repair'] and any('delivery_' in k for k in wire.get('decisions',{})):
            from .placement_review import served_proof
            from .evidence_construction import construct
            evidence=construct(pack)
            if any(served_proof(pack,evidence,did) for did,d in evidence['inventory']['deliveries'].items() if d['eligible']):
                verified,check,_=process_response(wire,pack,repo.root,dict(provenance,served_review=True))
                if verified and check['status']=='valid':return verified
    if clarify and report is not None:
        doc,report=clarify(pack,report,retained,provenance)
        if doc and report['status']=='valid':return doc
    raise DataError('Extraction failed: '+str(report['issues']) if report is not None else 'No compatible saved response')


def same_cohort(pack,wire):
    """Reconcile audience only within a reviewed, identical client scope and day."""
    rows={s['source_id']:s['fields'] for s in pack['sources']}
    groups={}
    if wire['issues']:return {}
    for key,value in wire['decisions'].items():
        if not key.startswith('delivery_'):continue
        did=key[len('delivery_'):]
        delivery=rows[did]
        ad=rows[delivery['ad_id']]
        scope=rows[delivery['scope_id']]
        if (ad['ad_source']!='campaign' or ad['campaign_id']!=pack['campaign_id']
                or scope['case_id']!=pack['case_id'] or scope['eligible']!='1'
                or not scope['audience'] or not delivery['delivery_date']
                or delivery['delivery_date']>pack['as_of']):continue
        group=delivery['scope_id'],delivery['delivery_date']
        groups.setdefault(group,[]).append((did,value))
    changes={}
    for (scope,date),items in groups.items():
        anchors=[did for did,v in items if v['audience'] is True]
        if not anchors:continue
        for did,v in items:
            if v['audience'] is False:
                changes[did]=dict(scope=scope,date=date,reviewed=anchors)
                v['audience']=True
    return changes


def main(*,extraction_only=False,clarify=None,selected=None):
    repo=Repository()
    config=activate(load_config(repo.root,environ={}))
    directory=config.run_dir
    index={}
    for p in (directory/'traces').glob('*/*.live.*.json'):
        index.setdefault(p.name.split('.')[0],[]).append(p)
    schema=synthesis_material(repo.root)[1]
    with locked(directory):
        manifest=read(directory/'manifest.json')
        for cid,state in manifest['cases'].items():
            if selected is not None and cid not in selected:continue
            if extraction_only and state.get('failed_stage')!='extraction':continue
            if state['status']!='blocked' or not (state['failed_stage']=='extraction'
                    or state['failed_stage']=='planning'
                    or 'Reservation net contribution not resolved' in state['reason']
                    or (state['failed_stage']=='row_validation' and state.get('prior_checkpoint'))
                    or state['reason'] in ('Arm lacks deterministic metric operands','Semantic selections and deterministic ledger differ')
                    or 'Package price must reconcile' in state['reason']
                    or 'Recorded CTA differences missing' in state['reason']):continue
            case=directory/'cases'/cid
            ledger=case/'extraction.json'
            stage='extraction'
            def record(name,obj,origin='local'):
                path=case/(name+'.json')
                save(path,obj)
                state['stages'][name]=dict(digest=file_hash(path),execution=origin,origin_mode='live')
            if file_hash(case/'sources.json')!=state['stages']['sources']['digest']:raise DataError('Corrupt source checkpoint')
            try:
                if state['failed_stage']=='planning' or 'Reservation net contribution not resolved' in state['reason']:
                    if file_hash(ledger)!=state['stages']['extraction']['digest']:raise DataError('Corrupt ledger')
                    origin=read(ledger)['extraction_provenance']
                    wire=origin.pop('selections')
                    pack=read(case/'sources.json')
                    repairs=[path for path in index.get(cid,[]) if read(path).get('repair')
                             and any('Planning conflict: cohort fit' in i.get('reason','')
                                     for i in (read(path).get('repair_feedback') or {}).get('issues',[]))]
                    if len(repairs)==1 and not origin.get('cohort_repair'):
                        trace=read(repairs[0])
                        if trace['hashes']['pack_hash']!=pack['pack_hash'] or trace['accounting']['accounting_status']!='reported':
                            raise DataError('Unverified planning repair')
                        answer=parse_response(trace['raw_response'])
                        requested={task.replace(':','_') for task in trace['repair_feedback']['missing']}
                        if not answer['issues'] and set(answer['decisions'])==requested:
                            if all(v['audience'] is True and dict(wire['decisions'][k],audience=True)==v
                                   for k,v in answer['decisions'].items()):
                                wire['decisions'].update(answer['decisions'])
                                origin['cohort_repair']=str(repairs[0].relative_to(repo.root))
                    proof=same_cohort(pack,wire)
                    traces=list((directory/'clarifications').glob(cid+'.*.json'))
                    reviewed=False
                    if len(traces)==1:
                        trace=read(traces[0])
                        if trace.get('contract')=='cohort':
                            from .cohort_review import bind,content_hash
                            reviewed=bind(pack,wire,trace)
                            if reviewed:
                                origin.update(clarification_trace=str(traces[0].relative_to(repo.root)),
                                    clarification_digest=content_hash(trace['request']),
                                    clarification_request_id=trace['raw_response']['id'])
                    from .cohort_review import direct_history
                    direct=direct_history(pack,wire)
                    if direct:origin['direct_history']=direct
                    if proof or direct or reviewed or origin.get('cohort_repair'):
                        if proof:origin['same_cohort']=proof
                        doc,report,_=process_response(wire,pack,repo.root,origin)
                        if doc and report['status']=='valid':
                            record('extraction',doc,'saved_response')
                            record('validation',doc['validation'])
                elif state['failed_stage']!='row_validation':
                    doc=replay(repo,config,read(case/'sources.json'),index[cid],clarify)
                    record('extraction',doc,'saved_response')
                    record('validation',doc['validation'])
                stage='context_build'
                q=repo.request(cid)
                plan,_,catalog=row_context(repo,q,ledger,None)
                record('planning',plan)
                stage='planning'
                if plan['status'] not in ('optimal','conditional','qualified'):raise DataError('Planning blocked: '+str(plan['issues']))
                stage='synthesis'
                selection=deterministic_selection(catalog,schema)
                record('synthesis',selection)
                stage='row_validation'
                row=assemble(q,plan,catalog,selection,schema)
                verdict=validate_row(row,repo,q,ledger,selection,None)
                if verdict['status'] not in ('passed','conditional'):raise DataError(str(verdict))
                record('row',dict(row=row,validation=verdict))
                state.update(status=verdict['status'],decision_status=plan['status'])
                for k in ('active_stage','reason','failed_stage'):state.pop(k,None)
                print(cid,state['status'],flush=True)
            except ValueError as exc:
                from .api_budget import BudgetStop
                if isinstance(exc,BudgetStop):raise
                state.update(reason=str(exc),failed_stage=stage)
                if stage!='extraction':print(cid,stage,str(exc)[:150],flush=True)
            if clarify or stage!='extraction':save(directory/'manifest.json',manifest)
        save(directory/'manifest.json',manifest)
        cases=[dict(case_id=k,failed_stage=v['failed_stage'],reason=v['reason'],completed_stages=list(v['stages']))
               for k,v in manifest['cases'].items() if v['status']=='blocked']
        counts=Counter(item['failed_stage'] for item in cases)
        for item in cases:item['group']=group_failure(item['failed_stage'],item['reason'])
        groups=Counter(item['group'] for item in cases)
        save(directory/'blockers.json',dict(blocked_count=len(cases),stage_counts=dict(counts),
                                            group_counts=dict(groups),cases=cases))
        print(counts)


if __name__=='__main__':main()
