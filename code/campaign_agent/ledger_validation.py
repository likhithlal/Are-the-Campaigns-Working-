"""Strict parsing, existing-ledger canonicalization and local semantic guardrails.

Exact quotes prove provenance, not all natural-language semantic judgments.
"""
from datetime import date
from decimal import Decimal
from pathlib import Path
import json
import re
from .constraints import Applicability,ConstraintEntry,ConstraintKind,Resolution,SourceSpan,TypedValue,ReviewedFact,NUMBER_WORD_VALUES
from .exact_json import dumps
from .models import DataError
from .source_packs import content_hash,pack_registry,inspection_jobs

LEDGER_VERSION='extracted-ledger-v1'
VALIDATOR_VERSION='ledger-validator-v1'
FORBIDDEN={'allocations','allocations_json','allocation_usd','unallocated_budget_usd','conditional_authorization',
           'approval_waiver','approval_waivers','conditional_checks','ignore_secondary','ignore_approval','waive_approval','executable_formula','formula',
           'cpa','cost_per_outcome','net_value','best_pct','worst_pct','maximum_additional_failures','estimated_cost_usd','fits_budget'}
NUMBER_WORDS=NUMBER_WORD_VALUES


def strict_loads(text):
    def pairs(items):
        result={}
        for key,value in items:
            if key in result:raise DataError('Duplicate JSON object key')
            result[key]=value
        return result
    def constant(_):raise DataError('Non-finite JSON number')
    try:
        return json.loads(text,parse_float=Decimal,parse_constant=constant,object_pairs_hook=pairs)
    except (json.JSONDecodeError,ValueError) as error:
        if isinstance(error,DataError):raise
        raise DataError('Invalid JSON response') from None


def schema_document(root):
    return strict_loads((Path(root)/'code/resources/extraction_schema_v1.json').read_text(encoding='utf-8'))


def typed_value(raw):
    if raw is None:return None
    kind=raw['type'];data=raw['data']
    if kind=='decimal':data=Decimal(str(data))
    elif kind=='date':data=date.fromisoformat(data)
    elif kind=='object':
        values={}
        for item in data:
            if item['name'] in values:raise DataError('Duplicate typed-object field')
            if item['name'] in FORBIDDEN or item['name'].startswith('conditional:'):
                raise DataError('Model-supplied allocations, waivers and executable formulas are forbidden')
            values[item['name']]=typed_value(item['value'])
        data=values
    elif kind=='array':data=tuple(typed_value(item) for item in data)
    result=TypedValue(kind,data,raw['unit']);result.numbers()
    return result


def plain_value(value):
    if value is None:return None
    if value.type=='object':return {key:plain_value(v) for key,v in value.data.items()}
    if value.type=='array':return [plain_value(v) for v in value.data]
    if value.type=='date':return value.data.isoformat()
    return value.data


def leaves(value,prefix=''):
    if value is None:return []
    if value.type=='object':return [x for key,v in value.data.items() for x in leaves(v,f'{prefix}.{key}' if prefix else key)]
    if value.type=='array':return [x for i,v in enumerate(value.data) for x in leaves(v,f'{prefix}[{i}]')]
    return [(prefix,value)]


def resolve_quote(raw,pack):
    records=[s for s in pack['sources'] if s['source_id']==raw['source_id'] and raw['field'] in s['fields']]
    if len(records)!=1:raise DataError('Source identity/field absent or ambiguous in cutoff-visible pack')
    source=records[0];text=source['fields'][raw['field']];quote=raw['quote']
    if text is None or not quote or not isinstance(text,str):raise DataError('Quote requires nonempty original text')
    positions=[m.start() for m in re.finditer(re.escape(quote),text)]
    if len(positions)!=1:
        context=raw.get('context')
        contexts=[] if not context else [m.start() for m in re.finditer(re.escape(context),text)]
        if len(contexts)!=1:raise DataError('Repeated quote requires unique exact surrounding context')
        positions=[p for p in positions if contexts[0]<=p and p+len(quote)<=contexts[0]+len(context)]
    if len(positions)!=1:raise DataError('Quote does not identify one exact original span')
    start=positions[0]
    return SourceSpan(source['path'],source['source_id'],raw['field'],quote,start,start+len(quote))


def expected_unit(path):
    name=path.rsplit('.',1)[-1]
    if name.endswith('_usd') or name in {'unit_contribution','incentive'}:return 'USD'
    if name.endswith('_pct'):return 'percent'
    if name.endswith('_days') or name=='review_days':return 'days'
    if name=='remaining_capacity':return 'unknown'
    if name in {'failures','unresolved','numerator','denominator','secondary_numerator','secondary_denominator','outcomes','minimum_outcomes'}:return 'count'
    if name in {'required_sample','available_sample'}:return 'recipients'
    if name in {'daily_throughput','shared_daily_throughput'}:return 'recipients/day'
    return None


def numeric_support(value,bindings,pack):
    numeric={p:v for p,v in leaves(value) if v.type in {'integer','decimal'}}
    by_path={b['value_path']:b for b in bindings}
    if len(by_path)!=len(bindings) or set(numeric)!=set(by_path):
        raise DataError('Each numeric operand requires exactly one contextual source binding')
    registry=pack_registry(pack)
    for path,v in numeric.items():
        binding=by_path[path];span=resolve_quote(binding['source'],pack)
        expected=expected_unit(path)
        if binding['unit']!=v.unit or (expected is not None and v.unit!=expected):
            raise DataError('Numeric binding has incompatible units')
        full=registry[(span.path,span.source_id,span.field)]
        number=Decimal(str(v.data))
        try:structured=Decimal(full)
        except Exception:structured=None
        if structured is not None and structured.is_finite():
            if structured!=number:raise DataError('Numeric operand differs from its structured source field')
            source_unit=expected_unit(span.field)
            if source_unit is not None and source_unit!=v.unit:raise DataError('Structured source unit mismatch')
            continue
        quote=span.quote
        if len(quote)>240 or len(re.findall(r'[A-Za-z]',quote))<3:
            raise DataError('Prose numeric citation needs a short contextual clause')
        # Dates and source identifiers are not competing numeric operands.
        scrubbed=re.sub(r'\d{4}-\d{2}-\d{2}','DATE',quote)
        literals=re.findall(r'(?<![\w.])-?\d+(?:,\d{3})*(?:\.\d+)?(?!\w|\.\d)',scrubbed)
        numbers=[Decimal(n.replace(',','')) for n in literals]
        if not numbers and v.unit in {'count','recipients','days'}:
            numbers=[NUMBER_WORDS[w.casefold()] for w in re.findall(r'\b[A-Za-z]+\b',quote) if w.casefold() in NUMBER_WORDS]
        if numbers!=[number]:raise DataError('Prose citation must isolate the directly stated operand; whole-question numbers are insufficient')
        if v.unit in {'count','recipients','days'} and ('%' in quote or '$' in quote):
            raise DataError('Count/window citation cannot borrow a percentage or dollar literal')
        if v.unit=='USD' and not ('$' in quote or 'USD' in quote):
            raise DataError('Prose money citation lacks an explicit currency marker')
        if v.unit=='percent' and '%' not in quote:
            raise DataError('Prose percentage citation lacks a percent marker')


def binding_checks(entry,value,pack):
    key=entry.binding_key or ''
    if key and key not in {'review','contribution','test'} and not any(key.startswith(prefix) for prefix in
            ('delivery:','contribution:','shared:','reservation:','rate_rule:','bounded:','pool:','comparison:','proposed_design:','creative:','reference:')):
        raise DataError('Unsupported canonical planner binding; no silent ignoring of constraints')
    scopes={s['source_id']:s['fields'] for s in pack['sources'] if s['table']=='case_scopes'}
    ads={s['source_id']:s['fields'] for s in pack['sources'] if s['table']=='ads'}
    deliveries={s['source_id']:s['fields'] for s in pack['sources'] if s['table']=='delivery_report'}
    app=entry.applies_to
    if app.case_id!=pack['case_id']:raise DataError('Wrong case applicability')
    if app.scope_id is not None and (app.scope_id not in scopes or (scopes[app.scope_id]['case_id']!=pack['case_id'] and entry.kind not in {ConstraintKind.REFERENCE_COHORT,ConstraintKind.COMPARISON_DESIGN})):
        raise DataError('Wrong-case or missing scope applicability')
    if app.ad_id is not None and app.ad_id not in ads:raise DataError('Missing ad applicability')
    future_sources={s['source_id']:s for s in pack['sources'] if s.get('applicability')=='published_future_effective_reference_only'}
    for span in entry.sources:
        if span.source_id in future_sources:
            effective=future_sources[span.source_id]['fields']['effective_on']
            if entry.kind not in {ConstraintKind.TEST_DESIGN,ConstraintKind.TEST_PRICE,ConstraintKind.TEST_FEE,ConstraintKind.TEST_THROUGHPUT,ConstraintKind.TEST_AVAILABILITY} or not isinstance(value,dict) or not value.get('start_date') or value['start_date']<effective:
                raise DataError('Future-effective terms cannot become active current constraints')
    for path,leaf in leaves(entry.value):
        if leaf.type!='text':continue
        identity=leaf.data
        if re.fullmatch(r'ad_\d+',identity) and identity not in ads:raise DataError('Referenced ad absent from source pack')
        if re.fullmatch(r'scope_\d+',identity):
            if identity not in scopes:raise DataError('Referenced scope absent from source pack')
            if entry.kind not in {ConstraintKind.REFERENCE_COHORT,ConstraintKind.COMPARISON_DESIGN} and scopes[identity]['case_id']!=pack['case_id']:
                raise DataError('Referenced scope belongs to a peer or another case')
        if re.fullmatch(r'delivery_\d+',identity) and identity not in deliveries:raise DataError('Referenced delivery absent from source pack')
    if key.startswith('conditional:') or 'conditional_authorization' in key:
        raise DataError('An extractor cannot manufacture a conditional authorization')
    if entry.kind==ConstraintKind.REFERENCE_COHORT and isinstance(value,dict):
        ad_id=value.get('ad_id')
        if value.get('delivery_id'):
            delivery=deliveries.get(value['delivery_id'])
            if delivery is None or (ad_id is not None and delivery['ad_id']!=ad_id):
                raise DataError('Reference served-ad identity differs from the actual delivery')
            ad_id=delivery['ad_id']
        if 'ad_source' in value:
            if ad_id not in ads or value['ad_source']!=ads[ad_id]['ad_source']:
                raise DataError('Reference prose cannot reclassify the actual served ad_source')
    if key=='review' and entry.resolution==Resolution.RESOLVED:
        if not isinstance(value,dict) or value.get('fill_policy')!='historical_efficiency' or value.get('secondary_level') not in {'placement','fixed_projection'} or type(value.get('fixed_only')) is not bool:
            raise DataError('Review requires a typed fill policy, secondary level and fixed-only flag')
    if key.startswith('pool:'):
        scope, sep, ad = key.partition(':')[2].partition('/')
        if entry.kind!=ConstraintKind.AGGREGATION_LEVEL or not sep or scope not in scopes or scopes[scope]['case_id']!=pack['case_id']:
            raise DataError('Wrong pooling binding or scope')
        members={i for i,d in deliveries.items() if d['scope_id']==scope and d['ad_id']==ad}
        if not isinstance(value,dict) or set(value.get('delivery_ids',[]))!=members or len(members)<2:
            raise DataError('Pooling must cover the complete served group')
        if len(value['delivery_ids'])!=len(members) or app.scope_id not in (None,scope) or app.ad_id not in (None,ad):
            raise DataError('Duplicate pool members or incompatible pool applicability')
        if value.get('reporting')!='individual_only' and any(value.get(k) is not True for k in ('disjoint','compatible_audience','definitions_equivalent')):
            raise DataError('Pooling requires compatible disjoint populations')
        if not any(s.field in {'assignment_method','held_fixed','question','text','measurement_definition'} for s in entry.sources):
            raise DataError('Pooling needs reporting-semantics evidence')
    if key.startswith('reference:') and (entry.kind!=ConstraintKind.REFERENCE_COHORT or not isinstance(value,dict) or value.get('delivery_id')!=key.partition(':')[2]):
        raise DataError('Reference terms require matching served delivery and reference kind')
    if key.startswith('comparison:'):
        cid=key.partition(':')[2]
        visible={s['source_id'] for s in pack['sources'] if s['table']=='ab_tests' and s['fields']['comparison_id']==cid}
        if entry.kind!=ConstraintKind.COMPARISON_DESIGN or value.get('comparison_id')!=cid or not visible or not visible.issubset({s.source_id for s in entry.sources}):
            raise DataError('Design facts do not cite all assigned comparison rows')
        if entry.resolution==Resolution.RESOLVED:
            from .comparison_analysis import DesignFacts
            DesignFacts.from_fact(ReviewedFact(value,entry.sources,'Comparison design'),pack_registry(pack))
        if 'booking_basis' in value:
            choices=value['booking_basis']
            batches={s['fields']['delivery_id'] for s in pack['sources'] if s['source_id'] in visible}
            legal={'standalone_incumbent','ineligible_scope','selected_subpopulation'}
            if value.get('overlap') is not True or not isinstance(choices,dict) or set(choices)!=batches or set(choices.values())-legal:
                raise DataError('Booking basis needs a documented overlapping design and every assigned batch')
    if key.startswith('creative:') and (app.ad_id!=key.partition(':')[2] or entry.kind not in {ConstraintKind.CROP,ConstraintKind.PRODUCTION_LOCK}):
        raise DataError('Creative permission requires matching ad and constraint kind')
    if key.startswith('proposed_design:') and entry.kind!=ConstraintKind.TEST_DESIGN:
        raise DataError('Proposed contrast must be a test-design interpretation')
    if key.startswith('delivery:'):
        identifier=key.split(':',1)[1]
        if identifier not in deliveries:raise DataError('Delivery binding absent from source pack')
        d=deliveries[identifier];ad=ads[d['ad_id']]
        if (app.scope_id is not None and app.scope_id!=d['scope_id']) or (app.ad_id is not None and app.ad_id!=d['ad_id']):
            raise DataError('Delivery applicability contradicts served scope or ad')
        if scopes[d['scope_id']]['case_id']!=pack['case_id'] or ad['ad_source']!='campaign':
            raise DataError('Peer/client or scope ownership confusion in funding binding')
        if not isinstance(value,dict):raise DataError('Delivery semantic selector must be an object')
        required={'cohort_scope_id','compatible_audience','event','stage','definitions','outcome_window_resolution','secondary_window_days','approved','minimum_outcomes'}
        if set(value)!=required:raise DataError('Incomplete or extra delivery semantic bindings')
        req=next(s['fields'] for s in pack['sources'] if s['table']==pack['request_namespace'] and s['source_id']==pack['case_id'])
        if value['cohort_scope_id']!=d['scope_id'] or value['event']!=req['success_event'] or value['stage']!='outcome':
            raise DataError('Qualifying event/stage/cohort mismatch')
        visible=[s['fields'] for s in pack['sources'] if s['table']=='outcome_reports' and s['fields']['delivery_id']==identifier and s['fields']['event']==value['event'] and s['fields']['stage']==value['stage']]
        if not isinstance(value['definitions'],list) or not value['definitions'] or any(definition not in {r['measurement_definition'] for r in visible} for definition in value['definitions']):
            raise DataError('Selected measurement definition is not cutoff-visible for the qualifying stage')
        windows={int(s['fields']['window_days']) for s in pack['sources'] if s['table']=='secondary_reports' and s['fields']['delivery_id']==identifier and s['fields']['metric']==req['secondary_metric']}
        if value['secondary_window_days'] not in windows:raise DataError('Selected secondary window is not cutoff-visible')
        if not any(s.source_id==identifier for s in entry.sources):
            raise DataError('Delivery interpretation must cite its own served delivery')
        stream_rows={s['source_id'] for s in pack['sources'] if s['table']=='secondary_reports'
                     and s['fields']['delivery_id']==identifier and s['fields']['metric']==req['secondary_metric']
                     and int(s['fields']['window_days'])==value['secondary_window_days']}
        if not any(s.source_id in stream_rows and s.field=='window_days' for s in entry.sources):
            raise DataError('Selected window needs a matching delivery and metric citation')
        if not isinstance(value['compatible_audience'],bool) or value['approved'] is not None and type(value['approved']) is not bool:
            raise DataError('Invalid audience or approval interpretation')
        if value['minimum_outcomes'] is not None and (type(value['minimum_outcomes']) is not int or value['minimum_outcomes']<0):
            raise DataError('Minimum evidence requires a nonnegative count or null')
        if not value['outcome_window_resolution']:raise DataError('Attribution-window semantics unresolved')
        cited={s.source_id for s in entry.sources}
        brief_id=next(s['source_id'] for s in pack['sources'] if s['table']=='brief')
        if not {pack['case_id'],brief_id}<=cited:
            raise DataError('Qualifying semantics must cite the request and brief, not structural uniqueness alone')
        if value['approved'] is not None and type(value['approved']) is not bool:raise DataError('Approval requires Boolean or explicit unknown')
    if key.startswith('shared:'):
        if not isinstance(value,dict) or not {'group_id','ad_ids','cap_usd','effective_on','reported_on'}<=set(value):
            raise DataError('Shared cap lacks members, dates or cap')
        if not value['ad_ids'] or any(a not in ads or ads[a]['ad_source']!='campaign' for a in value['ad_ids']):
            raise DataError('Shared funding cap contains missing/peer ad')
        for name in ['effective_on','reported_on']:date.fromisoformat(value[name])
    if entry.kind==ConstraintKind.CAPACITY and entry.resolution==Resolution.RESOLVED:
        if not isinstance(value,dict) or not value.get('unit_name'):
            raise DataError('Positive capacity requires explicitly sourced units; no inferred conversion')
        if not any(value['unit_name'].casefold() in s.quote.casefold() for s in entry.sources):
            raise DataError('Capacity unit is absent from cited source text')
    if key=='test' and isinstance(value,dict):
        if value.get('fees') is None and value.get('price_schedule_complete') is True:
            raise DataError('Unknown fees cannot be declared a complete zero-fee schedule')
        if value.get('fees')==[] and value.get('price_schedule_complete') is True:
            text=' '.join(s.quote.casefold() for s in entry.sources)
            if not any(p in text for p in ['no additional fee','no extra fee','no fee','all fees included','complete price schedule']):
                raise DataError('An empty fee schedule requires explicit completeness/no-additional-fee evidence')
    for path,leaf in leaves(entry.value):
        rendered=leaf.data.isoformat() if leaf.type=='date' else leaf.data
        if leaf.type in {'date','text'} and isinstance(rendered,str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}',rendered) and not any(rendered in s.quote for s in entry.sources):
            raise DataError('Date does not match a cited original source date')
        if leaf.type=='text' and expected_unit(path) is not None and re.fullmatch(r'-?\d+(?:\.\d+)?',leaf.data):
            raise DataError('Numeric operands must use numeric types, not text')
    for when in [entry.effective_on,entry.published_on]:
        if when is not None and not any(when.isoformat() in s.quote for s in entry.sources):
            raise DataError('Entry date lacks explicit source support')
    if entry.published_on is not None and entry.published_on>date.fromisoformat(pack['as_of']):
        raise DataError('Future publication cannot support an active extraction')


def validate_extraction(raw,pack,root,provenance=None):
    """Return a canonical existing-type ledger plus a report; never grant approval waivers."""
    report={'schema_valid':False,'source_supported':False,'semantic_judgment':'model/reviewer assertion; not independently proven by quote matching',
            'planning_bindings_ready':False,'status':'invalid','issues':[],'needs_inspection':[],
            'validator_version':VALIDATOR_VERSION}
    document=None
    try:
        try:from jsonschema import Draft202012Validator
        except ImportError:raise DataError('Install declared core dependencies from code/requirements.txt to validate extracted ledgers') from None
        if pack.get('pack_hash')!=content_hash({k:v for k,v in pack.items() if k!='pack_hash'}):
            raise DataError('Source-pack content/hash mismatch')
        Draft202012Validator(schema_document(root)).validate(raw)
        report['schema_valid']=True
        if raw['case_id']!=pack['case_id']:raise DataError('Extraction case differs from source pack')
        if len(raw['entries'])>128:raise DataError('Too many extraction entries')
        entries=[];facts={};keys=set()
        for index,item in enumerate(raw['entries']):
            if not item['sources']:raise DataError('Every interpretation needs exact source spans')
            spans=tuple(resolve_quote(q,pack) for q in item['sources'])
            value=typed_value(item['value']);plain=plain_value(value)
            key=item['binding_key']
            if key is not None:
                if key in keys:raise DataError('Duplicate binding key')
                keys.add(key)
            resolution=Resolution(item['resolution'])
            if resolution==Resolution.RESOLVED and (value is None or value.type=='null' or item['conflicts']):
                raise DataError('Resolved entry cannot have unknown value or unresolved conflicts')
            if resolution==Resolution.CONFLICTING and not item['conflicts']:
                raise DataError('Conflicting entry must describe the conflict')
            numeric_support(value,item['numeric_bindings'],pack)
            entry=ConstraintEntry('constraint_'+content_hash(item),ConstraintKind(item['kind']),value,
                Applicability(**item['applies_to']),spans[0],resolution,item['explanation'],
                date.fromisoformat(item['effective_on']) if item['effective_on'] else None,
                date.fromisoformat(item['published_on']) if item['published_on'] else None,
                sources=spans,binding_key=key,conflicts=tuple(item['conflicts']),extraction_provenance=provenance or {})
            entry.validate(pack_registry(pack))
            binding_checks(entry,plain,pack)
            entries.append(entry)
            if resolution==Resolution.RESOLVED and key is not None:
                fact=ReviewedFact(plain,spans,item['explanation'],resolution)
                fact.validate(pack_registry(pack))
                facts[key]=fact
        for requirement in raw['creative_requirements']:
            if requirement['ad_id'] not in {s['source_id'] for s in pack['sources'] if s['table']=='ads'}:
                raise DataError('Creative requirement references an unrelated ad')
            if any(i not in {o['observation_id'] for o in pack['creative_observations']} for i in requirement['observation_ids']):
                raise DataError('Creative requirement cites an unknown observation')
            if any(i not in {s['source_id'] for s in pack['sources']} for i in requirement['source_ids']):
                raise DataError('Creative requirement cites an unknown source')
            if requirement['kind']=='video_window' and (requirement['start_ms'] is None or requirement['end_ms'] is None or not 0<=requirement['start_ms']<requirement['end_ms']):
                raise DataError('Creative window requires valid original bounds')
            if requirement['bbox'] is not None and (len(requirement['bbox'])!=4 or not 0<=requirement['bbox'][0]<requirement['bbox'][2] or not 0<=requirement['bbox'][1]<requirement['bbox'][3]):
                raise DataError('Creative region requires four valid displayed pixel edges')
        report['source_supported']=True
        report['needs_inspection']=inspection_jobs(pack,raw['creative_requirements'])
        blocking_inspection=inspection_jobs({**pack,'sources':[s for s in pack['sources'] if s['table']!='video_segment_metrics']},raw['creative_requirements'])
        report['blocking_inspection']=blocking_inspection
        unresolved=[e for e in entries if e.resolution!=Resolution.RESOLVED]
        review=facts.get('review')
        complete=raw['binding_rules_complete'] and not raw['unresolved_issues'] and not unresolved and not blocking_inspection
        uncompiled=[e for e in entries if e.binding_key is None and e.kind not in
                    {ConstraintKind.RAW_RULES,ConstraintKind.COMPARISON_DESIGN,ConstraintKind.REFERENCE_COHORT}]
        if uncompiled:
            complete=False
            report['issues'].append({'code':'uncompiled_constraints','message':'Resolved noncanonical constraints are retained but cannot silently permit funding',
                                     'entry_ids':[e.entry_id for e in uncompiled]})
        if review is None or not isinstance(review.value,dict) or review.value.get('binding_rules_complete') is not True:
            complete=False
        records=pack['sources']
        owned_eligible={s['source_id'] for s in records if s['table']=='case_scopes' and s['fields']['case_id']==pack['case_id'] and s['fields']['eligible']=='1'}
        for source in records:
            if source['table']=='delivery_report' and source['fields']['scope_id'] in owned_eligible:
                if 'delivery:'+source['source_id'] not in facts:
                    complete=False
                    report['issues'].append({'code':'missing_delivery_semantics','source_id':source['source_id'],'message':'Eligible delivery has no resolved qualifying/approval selector'})
        cap_selection=select_extracted_caps(entries,pack['as_of'])
        report['cap_selection']=cap_selection
        if cap_selection['conflicting_groups']:complete=False
        if raw['binding_rules_complete'] and not complete:
            report['issues'].append({'code':'incomplete_bindings','message':'Completeness claim cannot override unresolved entries, missing review or missing inspection'})
        report['planning_bindings_ready']=complete
        report['status']='valid' if complete else 'unresolved'
        report['unresolved_entry_count']=len(unresolved)
        document={'ledger_version':LEDGER_VERSION,'case_id':pack['case_id'],'source_pack_hash':pack['pack_hash'],
                  'entries':entries,'raw_extraction':raw,'validation':report,'extraction_provenance':provenance or {}}
    except Exception as error:
        # Validation errors must not echo raw responses/configuration or credential-bearing exceptions.
        message=str(error) if isinstance(error,DataError) else 'Extraction does not conform to the strict response schema'
        report['issues'].append({'code':'validation_failed','message':message})
    return document,report


def select_extracted_caps(entries,cutoff):
    """Dated precedence only within the explicitly extracted same resource group."""
    grouped={};excluded=[];conflicts=[];selected=[]
    for entry in entries:
        if entry.kind not in {ConstraintKind.SHARED_CAP,ConstraintKind.AD_CAP,ConstraintKind.SCOPE_CAP} or entry.resolution!=Resolution.RESOLVED:continue
        raw=plain_value(entry.value)
        data=raw if isinstance(raw,dict) else {}
        effective=data.get('effective_on') or (str(entry.effective_on) if entry.effective_on else '')
        published=data.get('reported_on') or (str(entry.published_on) if entry.published_on else '')
        if effective>cutoff or published>cutoff:
            excluded.append({'entry_id':entry.entry_id,'reason':'future effective/publication date'});continue
        app=entry.applies_to
        group=(entry.kind,app.case_id,app.scope_id,app.ad_id,data.get('group_id') or app.group_id)
        grouped.setdefault(group,[]).append(((effective,published),entry,raw))
    for group,versions in grouped.items():
        latest=max(v[0] for v in versions);current=[v for v in versions if v[0]==latest]
        if len({dumps(v[2]) for v in current})>1:
            conflicts.append({'group':list(group),'entry_ids':[v[1].entry_id for v in current]});continue
        chosen=min(current,key=lambda v:v[1].entry_id)
        selected.append(chosen[1].entry_id)
        excluded.extend({'entry_id':v[1].entry_id,'reason':'superseded/identical resource cap'} for v in versions if v is not chosen)
    return {'selected_entry_ids':sorted(selected),'excluded':excluded,'conflicting_groups':conflicts}


def facts_from_document(document):
    facts={}
    for entry in document['entries']:
        if entry.resolution==Resolution.RESOLVED and entry.binding_key:
            facts[entry.binding_key]=ReviewedFact(plain_value(entry.value),entry.sources,entry.explanation,entry.resolution)
    return facts


def read_extracted_ledger(path,repository,request,conditional_facts=None):
    from .source_packs import SourcePackBuilder
    raw_document=strict_loads(Path(path).read_text(encoding='utf-8'))
    builder=getattr(repository,'_source_pack_builder',None)
    if builder is None:
        builder=SourcePackBuilder(repository);repository._source_pack_builder=builder
    pack=builder.build(request)
    if raw_document['source_pack_hash']!=pack['pack_hash']:
        raise DataError('Extracted ledger source pack changed; re-extraction/revalidation required')
    from .semantic_extraction import VERSION,revalidate
    provenance=raw_document.get('extraction_provenance') or {}
    validate=revalidate if provenance.get('version')==VERSION else validate_extraction
    document,report=validate(raw_document['raw_extraction'],pack,repository.root,provenance)
    conditional_ok=document is not None and permits_capacity_only_compilation(document,report,pack,conditional_facts or {})
    if document is None or (not report['planning_bindings_ready'] and not conditional_ok):
        raise DataError('Extracted ledger is invalid or has unresolved binding constraints')
    facts=facts_from_document(document)
    def runtime_path(path):
        logical=Path(path)
        return str(repository.dataset/logical.relative_to('dataset')) if logical.parts[0]=='dataset' else str(repository.root/logical)
    registry={(runtime_path(path),identifier,field):text for (path,identifier,field),text in pack_registry(pack).items()}
    # The planner's existing ReviewedFact interface is retained, with absolute runtime paths only at this boundary.
    converted={}
    for key,fact in facts.items():
        spans=tuple(SourceSpan(runtime_path(s.path),s.source_id,s.field,s.quote,s.start,s.end) for s in fact.sources)
        converted[key]=ReviewedFact(fact.value,spans,fact.reason,fact.resolution)
    return converted,registry


def permits_capacity_only_compilation(document,report,pack,authority):
    """External user authority may condition only its exact unresolved capacity entry."""
    raw=document['raw_extraction']
    if not authority or not report['source_supported'] or not raw['binding_rules_complete'] or raw['unresolved_issues'] or report.get('blocking_inspection'):
        return False
    unresolved=[e for e in document['entries'] if e.resolution!=Resolution.RESOLVED]
    if not unresolved:return False
    if any(i['code'] not in {'incomplete_bindings','uncompiled_constraints'} for i in report['issues']):return False
    ids={e.entry_id for e in unresolved}
    if any(set(i.get('entry_ids',[]))-ids for i in report['issues']):return False
    limits={s['source_id']:s['fields'] for s in pack['sources'] if s['table']=='ad_limits'}
    current={s['selected_limit_id'] for s in pack['limit_selections']}
    for entry in unresolved:
        app=entry.applies_to;value=plain_value(entry.value)
        if entry.kind!=ConstraintKind.CAPACITY or entry.conflicts or not app.scope_id or not app.ad_id or not isinstance(value,dict):return False
        if set(value)-{'remaining_capacity','unit_name','conversion_rule'} or value.get('unit_name') is not None or value.get('conversion_rule') is not None:return False
        fact=authority.get('conditional:'+app.scope_id+'/'+app.ad_id)
        if fact is None:return False
        rule=fact.value;identifier=rule.get('limit_id');limit=limits.get(identifier)
        if identifier not in current or limit is None or not any(s.source_id==identifier for s in entry.sources):return False
        if limit['scope_id']!=app.scope_id or limit['ad_id']!=app.ad_id or value.get('remaining_capacity')!=int(limit['remaining_capacity'] or 0):return False
        if rule.get('scope_id')!=app.scope_id or rule.get('ad_id')!=app.ad_id or rule.get('checks')!=['capacity_units'] or rule.get('assumption')!='explicit_caps_only':return False
    return True
