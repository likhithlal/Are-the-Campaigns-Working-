"""Pre-planning checks and bounded replacement of rejected registered bindings."""
from copy import deepcopy
from jsonschema import Draft202012Validator
from .citation_registry import registry, inventory, binding_issues, issue
from .preflight_wire import response_schema, decode_response, expand_entry, expand_citation
from .ledger_validation import validate_extraction
from .models import DataError


def diagnosed_entries(wire,pack,root):
    """Collect independent errors without admitting any partial ledger to planning."""
    schema=response_schema(root,pack)
    refs=registry(pack)
    inv=inventory(pack)
    validator=Draft202012Validator(schema)
    errors=[]
    for err in validator.iter_errors(wire):
        path='$'+''.join(f'[{x}]' if isinstance(x,int) else '.'+x for x in err.absolute_path)
        alternatives=err.validator_value if err.validator=='enum' else ()
        value=err.instance
        if isinstance(value,(dict,list)):
            value=list(value) if isinstance(value,dict) else len(value)
        errors.append(issue(path,value,'Schema violation: '+str(err.validator),alternatives))
    # Only parse structural objects under the strict contract. Invalid field
    # identifiers are caught independently so unrelated entries survive repair.
    if any(not e['path'].startswith('$.citations[') or not e['path'].endswith('.ref') for e in errors):
        return errors,inv['required'],[]
    errors=[]
    citations=[]
    for i,q in enumerate(wire['citations']):
        path=f'$.citations[{i}]'
        try:
            citations.append(expand_citation(q,refs,pack))
        except DataError as exc:
            citations.append(None)
            sid=refs.get(q['ref'],(None,None))[0] if isinstance(q['ref'],str) else None
            choices=[k for k,pair in refs.items() if pair[0]==sid] if sid else list(refs)
            field='quote' if sid else 'ref'
            errors.append(issue(path+'.'+field,q[field],str(exc),choices))
    entries=wire['entries']
    problems,missing=binding_issues(entries,pack)
    errors.extend(problems)
    retained=[]
    for i,e in enumerate(entries):
        path=f'$.entries[{i}]'
        if any(p['path'].startswith(path+'.') for p in problems):continue
        indices=[(f'sources[{j}]',v) for j,v in enumerate(e['sources'])]
        indices.extend((f'numeric_bindings[{j}].source',b['source']) for j,b in enumerate(e['numeric_bindings']))
        bad=False
        for name,index in indices:
            if type(index)!=int or not 0<=index<len(citations) or citations[index] is None:
                errors.append(issue(path+'.'+name,index,'Invalid citation index or rejected citation',
                                    [j for j,q in enumerate(citations) if q is not None]))
                bad=True
        if bad:continue
        try:
            item=expand_entry(e,citations,inv)
            probe={'case_id':pack['case_id'],'entries':[item],'binding_rules_complete':False,
                   'unresolved_issues':[],'creative_requirements':[]}
            doc,verdict=validate_extraction(probe,pack,root)
            if doc is None:raise DataError(verdict['issues'][0]['message'])
            retained.append(item)
        except (DataError,KeyError,TypeError) as exc:
            errors.append(issue(path+'.value',e['value'],str(exc)))
    for i,req in enumerate(wire['creative_requirements']):
        ads={s['source_id'] for s in pack['sources'] if s['table']=='ads'}
        if req['ad_id'] not in ads:
            errors.append(issue(f'$.creative_requirements[{i}].ad_id',req['ad_id'],'Unknown ad',sorted(ads)))
        observed={o['observation_id'] for o in pack['creative_observations'] if req['ad_id'] in o['referencing_ad_ids']}
        for j,ref in enumerate(req['observation_ids']):
            if refs[ref][0] not in observed:
                options=[k for k,(sid,field) in refs.items() if sid in observed and field=='content']
                errors.append(issue(f'$.creative_requirements[{i}].observation_ids[{j}]',ref,'Observation is unrelated to this ad',options))
    return errors,missing,retained


def process_response(wire,pack,root,provenance,retained=(),replacements=()):
    """Wire indexes are local to each attempt. Merge only canonical entries."""
    try:
        raw=decode_response(wire,pack,root)
        raw['entries']=deepcopy(list(retained))+raw['entries']
        problems,missing=binding_issues(raw['entries'],pack)
        supplied={e['binding_key'] for e in raw['entries']}
        absent=[key for key in replacements if key not in supplied]
        if absent:
            return None,{'status':'invalid','planning_bindings_ready':False,'missing_required_bindings':absent,
                         'issues':[issue('$.entries',None,'Repair omitted a rejected binding',absent)]},[]
        if problems or missing:raise DataError('Invalid or incomplete binding inventory')
        doc,report=validate_extraction(raw,pack,root,provenance)
        if doc is not None:return doc,report,[]
        reason=report['issues'][0]['message']
    except DataError as exc:
        reason=str(exc)
    errors,missing,keep=diagnosed_entries(wire,pack,root)
    if not errors and not missing:errors=[issue('$',None,reason)]
    required=inventory(pack)['required']
    kept={e['binding_key'] for e in keep}
    missing=list(dict.fromkeys(missing+[k for k in required if k not in kept]))
    # Do not silently lose a rejected optional rule during a targeted repair.
    optional=[]
    if isinstance(wire,dict) and isinstance(wire.get('entries'),list):
        for entry in wire['entries']:
            key=entry.get('binding_key') if isinstance(entry,dict) else None
            if (isinstance(key,str) and key not in kept and key not in missing
                and (key in {'test','contribution'} or key.startswith(('shared:','rate_rule:','reservation:',
                         'reference:','creative:','bounded:','proposed_design:','contribution:')))):
                optional.append(key)
    missing.extend(sorted(set(optional)))
    return None,{'status':'invalid','schema_valid':Draft202012Validator(response_schema(root,pack)).is_valid(wire),
                 'source_supported':False,'planning_bindings_ready':False,'issues':errors,
                 'missing_required_bindings':missing},keep


def repair_request(report,retained):
    errors=deepcopy(report['issues'])
    for item in errors:
        if len(item.get('alternatives',[]))>16:
            item['alternatives']='Use the supplied registry or valid local citation indexes for this field'
    return {'issues':errors,'missing_required_bindings':report['missing_required_bindings'],
            'retained_keys':[e['binding_key'] for e in retained],
            'instruction':'Only submit missing/rejected entries with fresh local citations. Keep the source data authoritative. Do not invent a resolution.'}
