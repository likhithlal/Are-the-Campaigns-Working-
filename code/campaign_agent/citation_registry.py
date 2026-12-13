"""Source identities and binding inventory derived solely from a cutoff-visible pack."""
from collections import defaultdict
from .models import DataError
from .ledger_validation import resolve_quote

# Structured operands outside these columns remain visible to the model. Python
# selects and cites their report rows after resolving the semantic stream.
CITABLE = {
    'outcome_reports': {'measurement_definition','count'},
    'secondary_reports': {'window_days','denominator','numerator'},
    'video_segment_metrics': {'segment_start_ms','segment_end_ms'},
    'case_scopes': {'scope_id','audience','eligible','max_spend_usd','language','region','channel'},
    'delivery_report': {'scope_id','ad_id','delivery_id','spend_usd'},
    'creative_observations': {'content','literal_text','limitations'},
    'ads': {'ad_copy','cta','ad_source'},
}


def registry(pack):
    pairs=[]
    for row in pack['sources']:
        fields=row['fields']
        for name in CITABLE.get(row['table'],fields):
            if isinstance(fields.get(name),str) and fields[name]:
                pairs.append((row['source_id'],name))
    if len(set(pairs))!=len(pairs):
        raise DataError('Ambiguous registered field identity')
    return {f'S{i:03d}':pair for i,pair in enumerate(sorted(pairs),1)}


def inventory(pack):
    tables=defaultdict(dict)
    for row in pack['sources']:
        tables[row['table']][row['source_id']]=row['fields']
    request=tables[pack['request_namespace']][pack['case_id']]
    assigned={v['delivery_id'] for v in tables['ab_tests'].values()}
    required=['review']
    groups=defaultdict(list)
    deliveries={}
    for identifier,d in tables['delivery_report'].items():
        scope=tables['case_scopes'][d['scope_id']]
        ad=tables['ads'][d['ad_id']]
        if scope['case_id']!=pack['case_id'] or ad['ad_source']!='campaign':
            continue
        eligible=scope['eligible']=='1'
        if eligible or identifier in assigned:
            required.append('delivery:'+identifier)
        key=d['scope_id']+'/'+d['ad_id']
        groups[key].append(identifier)
        deliveries[identifier]={'scope_id':d['scope_id'],'ad_id':d['ad_id'],'eligible':eligible,
            'outcome_reports':[i for i,f in tables['outcome_reports'].items() if f['delivery_id']==identifier
                               and f['event']==request['success_event'] and f['stage']=='outcome'],
            'secondary_reports':[i for i,f in tables['secondary_reports'].items() if f['delivery_id']==identifier
                                 and f['metric']==request['secondary_metric']]}
    required.extend('comparison:'+cid for cid in sorted({v['comparison_id'] for v in tables['ab_tests'].values()}))
    return {'required':required,'event':request['success_event'],'stage':'outcome','deliveries':deliveries,
            'possible_pools':{'pool:'+k:sorted(v) for k,v in groups.items() if len(v)>1}}


def issue(path,value,reason,alternatives=()):
    return {'path':path,'invalid_value':value,'reason':reason,'alternatives':list(alternatives)}


def binding_issues(entries,pack):
    inv=inventory(pack)
    seen={}
    errors=[]
    for i,e in enumerate(entries):
        path=f'$.entries[{i}]'
        key=e.get('binding_key')
        if key is None:continue
        if key in seen:
            for index in (seen[key],i):
                errors.append(issue(f'$.entries[{index}].binding_key',key,'Duplicate binding; replace all copies with one interpretation'))
        seen[key]=i
        if key.startswith('delivery:'):
            delivery=inv['deliveries'].get(key.partition(':')[2])
            if not delivery:
                errors.append(issue(path+'.binding_key',key,'Unknown or non-client delivery',[
                    'delivery:'+k for k in inv['deliveries']]))
                continue
            for name in ('ad_id','scope_id'):
                value=e['applies_to'][name]
                if value is not None and value!=delivery[name]:
                    errors.append(issue(path+'.applies_to.'+name,value,'Contradicts served delivery',[delivery[name]]))
        if key.startswith('pool:') and key not in inv['possible_pools']:
            errors.append(issue(path+'.binding_key',key,'Singleton or nonexistent pool',inv['possible_pools']))
        if key.startswith('conditional:'):
            errors.append(issue(path+'.binding_key',key,'Conditional authority is external only'))
    missing=[k for k in inv['required'] if k not in seen]
    # An unreviewed multi-batch option needs a reporting decision unless
    # independent evidence already excludes the entire option.
    for key,members in inv['possible_pools'].items():
        if key in seen or not inv['deliveries'][members[0]]['eligible']:continue
        selectors=[entries[seen['delivery:'+m]] for m in members if 'delivery:'+m in seen]
        if len(selectors)!=len(members):continue
        from .ledger_validation import typed_value, plain_value
        try:
            rules=[plain_value(typed_value(e['value'])) for e in selectors]
            if all(isinstance(rule,dict) and rule.get('approved') is False for rule in rules):continue
            snapshots={s['source_id']:s['fields'] for s in pack['sources'] if s['table']=='outcome_reports'}
            def pending(member,rule):
                rows=[snapshots[i] for i in inv['deliveries'][member]['outcome_reports']
                      if snapshots[i]['measurement_definition'] in rule['definitions']]
                last=max((r['reported_on'] for r in rows),default=None)
                return bool(rows) and all(r['count'] is None for r in rows if r['reported_on']==last)
            if all(pending(m,rule) for m,rule in zip(members,rules)):continue
        except (KeyError,ValueError,TypeError,AttributeError):
            pass
        missing.append(key)
    return errors,missing


def diagnose_legacy(raw,pack):
    """Reject legacy identities verbatim. Suggestions are never substituted."""
    registered=registry(pack)
    problems,missing=binding_issues(raw['entries'],pack)
    for i,q in enumerate(raw['citations']):
        try:
            record=next(r for r in pack['sources'] if r['source_id']==q['source_id'])
            text=record['fields'][q['field']]
            resolve_quote({**q,'quote':text if q['quote'] is None else q['quote']},pack)
        except (StopIteration,KeyError,DataError):
            options=[ref for ref,(sid,_) in registered.items() if sid==q['source_id']]
            problems.append(issue(f'$.citations[{i}]',[q['source_id'],q['field']],'Invalid legacy field or quote',options))
    for i,req in enumerate(raw['creative_requirements']):
        allowed=[o['observation_id'] for o in pack['creative_observations'] if req['ad_id'] in o['referencing_ad_ids']]
        for j,oid in enumerate(req['observation_ids']):
            if oid not in allowed:
                problems.append(issue(f'$.creative_requirements[{i}].observation_ids[{j}]',oid,'Unknown observation for ad',allowed))
        for j,sid in enumerate(req['source_ids']):
            if not any(sid==s['source_id'] for s in pack['sources']):
                problems.append(issue(f'$.creative_requirements[{i}].source_ids[{j}]',sid,'Unknown source ID'))
    for i,e in enumerate(raw['entries']):
        key=e.get('binding_key') or ''
        if key.startswith(('delivery:','pool:','comparison:')) or key=='review':
            if (e.get('value') or {}).get('type')!='object':
                problems.append(issue(f'$.entries[{i}].value.type',(e.get('value') or {}).get('type'),'Binding requires typed object',['object']))
        if key.startswith('ad:'):
            problems.append(issue(f'$.entries[{i}].binding_key',key,'Unsupported binding; structured limits are selected locally'))
    return {'status':'rejected','issues':problems,'missing_required_bindings':missing}
