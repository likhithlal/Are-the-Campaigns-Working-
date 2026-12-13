"""Generic extraction/cache/trace orchestration. No case fixtures or sample oracle."""
from pathlib import Path
from decimal import Decimal
from uuid import uuid4
from .source_packs import content_hash,safe_output
from .ledger_validation import strict_loads,schema_document,validate_extraction
from .providers.openai_responses import OpenAIResponsesAdapter,request_payload,ProviderError
from .usage import write_trace,sanitize
from .exact_json import dumps
from .models import DataError

EXTRACTION_VERSION='ledger-extraction-v1'


def extraction_material(root):
    root=Path(root)
    prompt=(root/'code/prompts/extract_ledger_v1.txt').read_text(encoding='utf-8')
    schema=schema_document(root)
    base=root/'code/campaign_agent'
    code={str(path.relative_to(base)):path.read_text(encoding='utf-8') for path in sorted(base.rglob('*.py'))}
    return prompt,schema,{'prompt_hash':content_hash(prompt),'schema_hash':content_hash(schema),
                          'code_hash':content_hash(code),'version':EXTRACTION_VERSION}


def extraction_identity(pack,config,root,mode):
    _,_,versions=extraction_material(root)
    generation={'provider':config.provider,'model':config.model,'reasoning_effort':config.reasoning_effort,
                'service_tier':config.service_tier,'max_input_tokens':config.max_input_tokens,
                'max_output_tokens':config.max_output_tokens,'input_mode':config.input_mode,
                'hosted_tools':config.allow_hosted_tools}
    if config.stage_policy:
        from .preflight_wire import material
        from .stage_policy import EXTRACTION
        p,s=material(root,EXTRACTION,pack,config.semantic_v5)
        from .preflight_wire import VERSION
        if config.semantic_v5:from .semantic_schema import VERSION
        from .stage_policy import envelope
        limits=envelope(config,EXTRACTION)
        generation.update(max_input_tokens=limits.input_tokens,max_output_tokens=limits.output_tokens)
        versions.update(prompt_hash=content_hash(p),schema_hash=content_hash(s),version=VERSION,policy=config.stage_policy)
    identity={**versions,'pack_hash':pack['pack_hash'],'cutoff':pack['as_of'],'generation':generation,'mode':mode}
    return content_hash(identity),identity


def pending_semantic_repair(repository,pack,config,trace_dir,mode):
    """Resume one targeted repair after an initial attempt failed before that repair was sent."""
    from .semantic_schema import VERSION
    from .preflight_wire import material
    from .stage_policy import EXTRACTION
    from .providers.openai_responses import parse_response
    from .semantic_extraction import process_response,repair_request
    prompt,schema=material(repository.root,EXTRACTION,pack,True)
    prompt_hash,schema_hash=content_hash(prompt),content_hash(schema)
    considered=[]
    root=Path(trace_dir)
    if not root.is_dir():return None
    for path in sorted(root.glob('*/'+pack['case_id']+'.'+mode+'.*.json')):
        data=strict_loads(path.read_text(encoding='utf-8'))
        hashes=data.get('hashes') or {}
        generation=hashes.get('generation') or {}
        if (hashes.get('pack_hash')!=pack['pack_hash'] or hashes.get('version')!=VERSION
                or hashes.get('mode')!=mode or generation.get('model')!=config.model
                or hashes.get('policy')!=config.stage_policy):
            continue
        data=dict(data)
        data['_hash_match']=hashes.get('prompt_hash')==prompt_hash and hashes.get('schema_hash')==schema_hash
        considered.append(data)
    matched=[item for item in considered if item['_hash_match']]
    if matched:
        if any(item.get('repair') for item in matched) or len(matched)!=1:
            raise DataError('Semantic repair already attempted' if any(item.get('repair') for item in matched)
                            else 'Ambiguous unrepaired extraction traces')
        target=matched[0]
    elif any(item.get('repair') for item in considered) or len(considered)!=1:
        # A prior repair, or more than one unrepaired trace, is not resumed after the contract change.
        return None
    else:
        # One unrepaired trace may be repaired once even when the prompt or schema hash changed.
        target=considered[0]
    try:
        wire=parse_response(target.get('raw_response'))
        document,validation,retained=process_response(wire,pack,repository.root,{'mode':mode})
    except DataError:
        raise
    except Exception:
        raise DataError('Cannot resume the failed semantic extraction') from None
    if document is not None:return None
    if not (validation.get('missing_required_bindings') or validation.get('contradicted_tasks')):return None
    return repair_request(validation,retained),retained


def extract_ledger(repository,pack,config,*,adapter=None,cache_dir=None,trace_dir=None,explicit_final_run=False,cache_only=False):
    adapter=adapter or OpenAIResponsesAdapter(config)
    run_id=uuid4().hex
    mode=adapter.mode
    key,identity=extraction_identity(pack,config,repository.root,mode)
    cache_dir=Path(cache_dir or config.llm_cache_dir)
    trace_dir=Path(trace_dir or config.trace_dir)
    cache_file=cache_dir/(key+'.json')
    cache_status='miss'
    if cache_file.is_file():
        cached=strict_loads(cache_file.read_text(encoding='utf-8'))
        if (cached.get('cache_key')==key and cached.get('mode')==mode and
                cached.get('payload_hash')==content_hash(cached['raw_extraction']) and
                all(cached.get('origin_provenance',{}).get(k)==v for k,v in identity.items())):
            from .semantic_extraction import revalidate
            validate=revalidate if config.stage_policy and config.semantic_v5 else validate_extraction
            document,validation=validate(cached['raw_extraction'],pack,repository.root,
                cached['origin_provenance'])
            if document is not None and config.stage_policy:
                from .citation_registry import binding_issues
                problems,missing=binding_issues(document['raw_extraction']['entries'],pack)
                if problems or missing:document=None
            if document is not None:
                trace={'case_id':pack['case_id'],'run_id':run_id,'execution': 'cache','origin_mode':mode,
                       'cache_key':key,'hashes':identity,'actual_provider_requests':0,
                       'new_provider_usage':None,'new_cost_usd':None,'validation':validation}
                write_trace(trace_dir/run_id/(pack['case_id']+'.cache.json'),trace,(config.api_key,))
                return document,{'status':validation['status'],'execution':'cache','origin_mode':mode,
                                 'cache_key':key,'actual_provider_requests':0,'validation':validation,'attempts':[]}
        cache_status='stale'
    # Recompile source-compatible completed responses after a compiler correction.
    # No new provider attempt is needed when the original structured answer now
    # validates against the current source pack and contract.
    if config.stage_policy and config.semantic_v5 and mode=='live':
        from .providers.openai_responses import parse_response
        from .semantic_extraction import process_response
        from .checkpoint_io import save
        candidates=[]
        for base in (trace_dir,repository.root/'work/phase3/v5_live/traces'):
            if base.is_dir():
                candidates.extend(base.glob('*/'+pack['case_id']+'.live.*.json'))
        def attempt_number(path):
            try:return int(path.stem.rsplit('.',1)[-1])
            except ValueError:return 0
        for path in sorted(set(candidates),key=attempt_number):
            prior=strict_loads(path.read_text(encoding='utf-8'))
            hashes=prior.get('hashes') or {}
            if (hashes.get('pack_hash')!=pack['pack_hash'] or hashes.get('mode')!='live' or
                    (hashes.get('generation') or {}).get('model')!=config.model or
                    hashes.get('prompt_hash')!=identity.get('prompt_hash') or
                    hashes.get('schema_hash')!=identity.get('schema_hash')):
                continue
            try:wire=parse_response(prior.get('raw_response'))
            except DataError:continue
            provenance={**identity,'mode':'live','provider_request_id':prior.get('request_id'),
                        'saved_trace':str(path.relative_to(repository.root))}
            doc,check,_=process_response(wire,pack,repository.root,provenance)
            if doc is None or check['status']!='valid':continue
            record={'cache_key':key,'mode':mode,'raw_extraction':doc['raw_extraction'],
                    'payload_hash':content_hash(doc['raw_extraction']),
                    'origin_provenance':doc['extraction_provenance'],
                    'origin_request_id':prior.get('request_id')}
            save(safe_output(cache_file,repository),sanitize(record,(config.api_key,)))
            return doc,{'status':'valid','execution':'saved_response','origin_mode':'live',
                        'cache_key':key,'actual_provider_requests':0,'validation':check,'attempts':[]}
    # Authorization is checked before request construction, token logic, budget writes or transport.
    if cache_only:raise DataError('No validated extraction cache for interrupted dispatch; reconcile before retry')
    adapter.authorize(explicit_final_run)
    prompt,schema,_=extraction_material(repository.root)
    attempts=[];repair=None;document=None;validation=None
    retained=[]
    from .smoke import _corrected
    resume=None
    if config.stage_policy and config.semantic_v5 and not _corrected.get() and not cache_only:
        resume=pending_semantic_repair(repository,pack,config,trace_dir,mode)
    if resume:
        repair,retained=resume
    for index in range(1 if _corrected.get() or resume else min(2,config.max_attempts_per_case)):
        if config.stage_policy:
            from .preflight_wire import render
            if config.semantic_v5:from .semantic_extraction import process_response,repair_request
            else:from .extraction_review import process_response,repair_request
            from .stage_policy import EXTRACTION
            payload=render(config,repository.root,EXTRACTION,pack,repair)
        else:
            payload=request_payload(config,prompt,schema,pack,repair)
        attempt=adapter.dispatch(pack['case_id'],payload,explicit_final_run=explicit_final_run)
        provenance={**identity,'mode':mode,'cache_status':cache_status,'attempt':index+1,
                    'provider_request_id':attempt.response.get('id') if attempt.response else None}
        if attempt.data is not None:
            if config.stage_policy:
                if config.semantic_v5:
                    replacements=None if repair is None else list(repair.get('missing') or [])
                else:
                    replacements=repair.get('missing_required_bindings',repair.get('missing',())) if repair else ()
                document,validation,retained=process_response(attempt.data,pack,repository.root,provenance,
                                                              retained,replacements)
            else:
                document,validation=validate_extraction(attempt.data,pack,repository.root,provenance)
        else:
            validation={'status':'invalid','schema_valid':False,'source_supported':False,'planning_bindings_ready':False,
                        'issues':[{'code':attempt.error_code,'message':'No accepted structured extraction'}]}
        trace={'case_id':pack['case_id'],'run_id':run_id,'execution':mode,'cache_key':key,'hashes':identity,
               'attempt':index+1,'repair':repair is not None,'provider':config.provider,'model':config.model,
               'request_id':provenance['provider_request_id'],'raw_response':attempt.response,'repair_feedback':repair,
               'validation':validation,'elapsed_seconds':attempt.elapsed_seconds,'accounting':attempt.accounting,
               'reservation':attempt.reservation,'actual_provider_requests':1 if mode=='live' else 0,
               'usage_interpretation':'provider-reported live' if mode=='live' else 'simulated replay, not actual extraction quality or spend'}
        attempts.append(write_trace(trace_dir/run_id/(pack['case_id']+f'.{mode}.{attempt.reservation.attempt_id}.json'),trace,(config.api_key,)))
        if document is not None and validation['status']=='valid':break
        # V5 selections do not carry the v4 completeness fields. Missing keys must not be read as incomplete claims.
        if document is not None and (not attempt.data.get('binding_rules_complete', True) or attempt.data.get('unresolved_issues') or
                any(entry.resolution!='resolved' for entry in document['entries'])):
            # Explicit missing evidence/conflicts are valid unresolved findings, not an invitation to invent certainty.
            break
        # There is at most one semantic repair. Refusals, incomplete output and uncertain/API failures do not auto-retry.
        if _corrected.get() or attempt.error_code is not None:break
        if config.stage_policy:
            missing=validation.get('missing_required_bindings') or []
            contradicted=validation.get('contradicted_tasks') or []
            # A contradictory issue is repaired once even when every task key is present.
            # Hazards alone do not qualify, and an empty issues list still does not certify completeness.
            if document is not None or index or (validation['status']=='unresolved' and not missing and not contradicted):break
            repair=repair_request(validation,retained)
            continue
        repair={'issues':validation['issues'],'unresolved_issues':attempt.data.get('unresolved_issues',[]) if isinstance(attempt.data,dict) else [],
                'instruction':'One bounded repair: resolve only what source evidence supports; retain remaining unknowns.'}
    if document is not None:
        record={'cache_key':key,'mode':mode,'raw_extraction':document['raw_extraction'],
                'payload_hash':content_hash(document['raw_extraction']),
                'origin_provenance':document['extraction_provenance'],
                'origin_request_id':document['extraction_provenance'].get('provider_request_id')}
        from .checkpoint_io import save
        save(safe_output(cache_file,repository),sanitize(record,(config.api_key,)))
    return document,{'status':validation['status'],'execution':mode,'cache_key':key,
                      'actual_provider_requests':sum(a['actual_provider_requests'] for a in attempts),
                      'validation':validation,'attempts':attempts}
