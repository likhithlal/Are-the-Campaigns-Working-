"""Phase 3 wire codecs. The original field registry remains the validation authority."""
from copy import deepcopy
from .exact_json import dumps
from .ledger_validation import schema_document
from .models import DataError
from .token_fit import compact_sources
from jsonschema import Draft202012Validator

from .citation_registry import registry,inventory
from .ledger_validation import resolve_quote

VERSION='registered-extraction-v4'


def response_schema(root,pack):
    schema=deepcopy(schema_document(root))
    entry=schema['properties']['entries']['items']['properties']
    quote=entry['sources']['items']
    refs=list(registry(pack))
    schema['$defs']['registered']={'type':'string','enum':refs}
    ref={'$ref':'#/$defs/registered'}
    quote['properties']={'ref':ref,'quote':{'type':['string','null']},'context':quote['properties']['context']}
    quote['required']=list(quote['properties'])
    creative=schema['properties']['creative_requirements']['items']['properties']
    for name in ('source_ids','observation_ids'):
        creative[name]['items']=ref
    case={'type':'string','enum':[pack['case_id']]}
    schema['properties']['case_id']=case
    entry['applies_to']['properties']['case_id']=case
    schema['properties']['citations']={'type':'array','items':quote}
    schema['required'].append('citations')
    entry['sources']['items']={'type':'integer'}
    entry['numeric_bindings']['items']['properties']['source']={'type':'integer'}
    return schema


def source_fields(pack):
    return {(s['source_id'],k):v for s in pack['sources'] for k,v in s['fields'].items()}


def contract_segments(text):
    """Keep decision and evaluation instructions verbatim. Identify non-case admin sections by heading."""
    import re
    headings=list(re.finditer(r'^#{1,3} .+$',text,re.MULTILINE))
    omitted=[]
    for i,heading in enumerate(headings):
        if heading.group() in {'## Files Provided','### Token Usage and Cost Analysis'}:
            omitted.append((heading.start(),headings[i+1].start() if i+1<len(headings) else len(text),heading.group()))
    start=0
    kept=[]
    for left,right,_ in omitted:
        if start<left:kept.append([start,left])
        start=right
    if start<len(text):kept.append([start,len(text)])
    return kept,omitted


def encode_response(canonical,pack):
    doc=deepcopy(canonical);citations=[];by_key={};fields=source_fields(pack)
    ids={pair:key for key,pair in registry(pack).items()}
    inv=inventory(pack)
    for req in doc['creative_requirements']:
        for name in ('source_ids','observation_ids'):
            req[name]=[next(k for (sid,field),k in ids.items() if sid==i and
                       (name!='observation_ids' or field=='content')) for i in req[name]]
    def intern(ref):
        q=dict(ref)
        if q['quote']==fields.get((q['source_id'],q['field'])):q['quote']=None
        q['ref']=ids[q.pop('source_id'),q.pop('field')]
        key=dumps(q)
        if key not in by_key:
            by_key[key]=len(citations);citations.append(q)
        return by_key[key]
    for e in doc['entries']:
        if (e['binding_key'] or '').startswith('delivery:') and e['resolution']=='resolved':
            assigned=delivery_fields(e,inv)
            values=e['value']['data']
            if any(v['value']!=assigned[v['name']] for v in values if v['name'] in assigned):
                raise DataError('Cannot compact contradictory delivery fields')
            e['value']['data']=[v for v in values if v['name'] not in assigned]
        e['sources']=[intern(s) for s in e['sources']]
        for binding in e['numeric_bindings']:binding['source']=intern(binding['source'])
    doc['citations']=citations
    return doc


def delivery_fields(entry,inv):
    identifier=entry['binding_key'].partition(':')[2]
    delivery=inv['deliveries'].get(identifier)
    if delivery is None:raise DataError('Unknown client delivery')
    fields={'cohort_scope_id':delivery['scope_id'],'stage':inv['stage'],'event':inv['event']}
    return {k:{'type':'text','unit':'text','data':v} for k,v in fields.items()}


def expand_citation(item,refs,pack):
    if not isinstance(item['ref'],str) or item['ref'] not in refs:raise DataError('Unregistered field reference')
    sid,field=refs[item['ref']]
    q={'source_id':sid,'field':field,'quote':item['quote'],'context':item['context']}
    text=source_fields(pack)[sid,field]
    if (sid,field)==('problem_statement.md','text'):
        kept,omitted=contract_segments(text)
        if omitted and (q['quote'] is None or not any(q['quote'] in text[a:b] and
                (not q['context'] or q['context'] in text[a:b]) for a,b in kept)):
            raise DataError('Citation outside supplied task-contract sections')
    if q['quote'] is None:q['quote']=text
    resolve_quote(q,pack)
    return q


def expand_entry(entry,citations,inv):
    def lookup(i):
        if type(i)!=int or not 0<=i<len(citations) or citations[i] is None:
            raise DataError('Invalid citation index')
        return dict(citations[i])
    entry=deepcopy(entry)
    if (entry['binding_key'] or '').startswith('delivery:') and entry['resolution']=='resolved':
        assigned=delivery_fields(entry,inv)
        if (entry['value'] or {}).get('type')!='object':raise DataError('Expected delivery object')
        values=entry['value']['data']
        if not isinstance(values,list) or any(not isinstance(v,dict) or 'name' not in v for v in values):raise DataError('Invalid typed selector fields')
        if any(v['name'] in assigned for v in values):raise DataError('Delivery identity supplied by Python only')
        values.extend({'name':k,'value':v} for k,v in assigned.items())
        values.sort(key=lambda x:x['name'])
    entry['sources']=[lookup(i) for i in entry['sources']]
    for b in entry['numeric_bindings']:b['source']=lookup(b['source'])
    return entry


def decode_response(wire,pack,root):
    try:Draft202012Validator(response_schema(root,pack)).validate(wire)
    except Exception:raise DataError('Invalid registered extraction schema') from None
    doc=deepcopy(wire)
    refs=registry(pack)
    inv=inventory(pack)
    citations=[expand_citation(q,refs,pack) for q in doc.pop('citations')]
    for req in doc['creative_requirements']:
        for name in ('source_ids','observation_ids'):
            req[name]=[refs[key][0] for key in req[name]]
        for oid in req['observation_ids']:
            if not any(o['observation_id']==oid and req['ad_id'] in o['referencing_ad_ids']
                       for o in pack['creative_observations']):
                raise DataError('Unrelated observation for served ad')
    doc['entries']=[expand_entry(e,citations,inv) for e in doc['entries']]
    return doc


def model_sources(pack):
    data=compact_sources(pack)
    # Keep original record IDs, full binding text and every publication alternative.
    # Hash-to-asset provenance is locally accessible via the observation ID.
    for item in data['observed_coverage']:
        item.pop('view_events',None)
    for table in data['source_tables']:
        table.pop('path')  # Recover original locator by (table,source_id,field).
        columns,rows=table['columns'],table['rows']
        if table['table']=='task_contract':
            col=columns.index('text')
            text=rows[0][col]
            kept,omitted=contract_segments(text)
            if omitted:
                rows[0][col]='\n'.join(text[a:b] for a,b in kept)
                table['source_ranges']={'text':kept,'omitted_admin_sections':omitted}
        retained=[]
        constants={}
        aliases={}
        for index,column in enumerate(columns):
            if column!='source_id' and all(row[index]==row[0] for row in rows):
                aliases[column]='source_id'
            elif column!='source_id' and len(rows)>1 and all(row[index]==rows[0][index] for row in rows):
                constants[column]=rows[0][index]
            else:
                retained.append(index)
        table.update(columns=[columns[i] for i in retained],rows=[[r[i] for i in retained] for r in rows])
        if constants:table['constant_fields']=constants
        if aliases:table['column_aliases']=aliases
    data.pop('pack_hash',None)
    return data


def model_catalog(catalog):
    # The selector accepts only catalog identifiers. Give it the entire set of
    # decisions, alternatives, limitations and observed facts, without raw spans
    # repeated from extraction or exact-ratio metadata repeated from validation.
    data={k:v for k,v in catalog.items() if k not in {'ledger','source_pack_hash'}}
    data['ledger']={k:{'value':v['value'],'source_ids':sorted({s['id'] for s in v['source_spans']})}
                    for k,v in catalog['ledger'].items()}
    data['metrics']=[{'key':r['key'],'primary':metric_digest(r['primary']),'secondary':metric_digest(r['secondary']),
                      'gates':[(g.code,g.passed,g.reason) for g in r['gates']],'source_ids':r['source_ids']} for r in catalog['metrics']]
    return data


def metric_digest(metric):
    if metric is None:return None
    return {'name':metric.name,'value':metric.value,'status':metric.status,'operands':metric.operands,
            'meets_limit':metric.meets_limit,'ids':metric.evidence_ids}


def compact_payload(config,prompt,schema,data,output,stage,repair=None):
    from .providers.openai_responses import request_payload
    # Existing shared-string encoder is applied exactly once by request_payload.
    from dataclasses import replace
    p=request_payload(replace(config,max_output_tokens=output),prompt,schema,data,repair)
    p['text']['format']['name']='phase3_'+stage
    return p

def material(root, stage,pack=None,semantic=False):
    from .stage_policy import EXTRACTION, SYNTHESIS
    if stage==EXTRACTION:
        if semantic:
            from .semantic_schema import schema
            from .evidence_construction import construct
            return (root/'code/prompts/semantic_v5.txt').read_text(),schema(construct(pack))
        return (root/'code/prompts/registered_extraction_v4.txt').read_text(),response_schema(root,pack)
    if stage==SYNTHESIS:
        from .synthesis import synthesis_material
        return synthesis_material(root)
    raise DataError('Unknown prompt stage')


def render(config,root,stage,source,repair=None):
    from .stage_policy import envelope, EXTRACTION
    if stage==EXTRACTION and config.semantic_v5:
        from .evidence_construction import construct,projection
        from .semantic_schema import schema as build_schema
        prompt,schema=material(root,stage,source,True)
        # Identity stays on the full schema. A repair renders only the rejected keys.
        if repair:
            schema=build_schema(construct(source),only=set(repair.get('missing') or []))
        return compact_payload(config,prompt,schema,projection(source,construct(source)),
                               envelope(config,stage).output_tokens,stage,repair)
    prompt,schema=material(root,stage,source)
    data=model_sources(source) if stage==EXTRACTION else model_catalog(source)
    if stage==EXTRACTION:
        data['inventory']=inventory(source)
        data['registry']={}
        for ref,(sid,field) in registry(source).items():
            data['registry'].setdefault(sid,{})[field]=ref
    return compact_payload(config,prompt,schema,data,envelope(config,stage).output_tokens,stage,repair)
