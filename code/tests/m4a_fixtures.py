"""Offline response authorship from reviewed test-only M2 oracles and cited creative sources.

No production code imports this module. Responses are authored fixtures, not model output.
"""
from decimal import Decimal
from pathlib import Path
import json
import re
from campaign_agent.constraints import ConstraintKind
from campaign_agent.exact_json import dumps
from campaign_agent.ledger_validation import expected_unit,strict_loads,NUMBER_WORDS
from campaign_agent.source_packs import pack_registry
from tests.m2_fixtures import CASES,write_ledgers

CREATIVE_CASES=('case_638','case_639','case_640','case_641')


def node(value,path=''):
    unit=expected_unit(path) or 'text'
    if value is None:return {'type':'null','unit':'unknown','data':None}
    if type(value) is bool:return {'type':'boolean','unit':'boolean','data':value}
    if type(value) is int:return {'type':'integer','unit':unit if unit!='text' else 'count','data':value}
    if isinstance(value,Decimal):return {'type':'decimal','unit':unit if unit!='text' else 'count','data':value}
    if isinstance(value,dict):return {'type':'object','unit':'compound','data':[{'name':key,'value':node(v,key)} for key,v in value.items()]}
    if isinstance(value,(tuple,list)):return {'type':'array','unit':'compound','data':[node(v,path) for v in value]}
    return {'type':'date' if re.fullmatch(r'\d{4}-\d{2}-\d{2}',value) else 'text','unit':'days' if re.fullmatch(r'\d{4}-\d{2}-\d{2}',value) else 'text','data':value}


def numeric_leaves(value,path=''):
    if value['type']=='object':return [x for child in value['data'] for x in numeric_leaves(child['value'],(path+'.' if path else '')+child['name'])]
    if value['type']=='array':return [x for i,child in enumerate(value['data']) for x in numeric_leaves(child,f'{path}[{i}]')]
    if value['type'] in {'integer','decimal'}:return [(path,value)]
    return []


def quote(source_id,field,text):return {'source_id':source_id,'field':field,'quote':text,'context':None}


def numeric_binding(path,value,sources,registry):
    number=Decimal(str(value['data']));unit=value['unit']
    for source in sources:
        matches=[(key,text) for key,text in registry.items() if key[1]==source['source_id'] and key[2]==source['field']]
        if not matches:continue
        text=matches[0][1]
        try:direct=Decimal(text)
        except Exception:direct=None
        if direct is not None and direct.is_finite() and direct==number and expected_unit(source['field']) in {None,unit}:
            return {'value_path':path,'unit':unit,'source':quote(source['source_id'],source['field'],text)}
    for source in sources:
        text=source['quote']
        for match in re.finditer(r'(?<![\w.])-?\d+(?:,\d{3})*(?:\.\d+)?(?!\w|\.\d)',text):
            if Decimal(match.group().replace(',',''))!=number:continue
            # Authored fixture helper searches short clauses; resulting citations are reviewed in the report.
            for radius in range(12,81):
                start=max(0,match.start()-radius);end=min(len(text),match.end()+radius)
                candidate=text[start:end]
                scrubbed=re.sub(r'\d{4}-\d{2}-\d{2}','DATE',candidate)
                nums=re.findall(r'(?<![\w.])-?\d+(?:,\d{3})*(?:\.\d+)?(?!\w|\.\d)',scrubbed)
                if [Decimal(n.replace(',','')) for n in nums]!=[number] or len(re.findall('[A-Za-z]',candidate))<3:continue
                if unit=='USD' and not ('$' in candidate or 'USD' in candidate):continue
                if unit=='percent' and '%' not in candidate:continue
                if unit=='count' and '%' in candidate:continue
                # Use a unique literal context to avoid ambiguous repeated-number offsets.
                full=next(t for k,t in registry.items() if k[1]==source['source_id'] and k[2]==source['field'])
                occurrences=[m.start() for m in re.finditer(re.escape(candidate),full)]
                if len(occurrences)==1:
                    return {'value_path':path,'unit':unit,'source':quote(source['source_id'],source['field'],candidate)}
                for context_radius in [50,80,110]:
                    context=text[max(0,match.start()-context_radius):min(len(text),match.end()+context_radius)]
                    if full.count(context)==1 and context.count(candidate)==1:
                        q=quote(source['source_id'],source['field'],candidate);q['context']=context
                        return {'value_path':path,'unit':unit,'source':q}
    for source in sources:
        for match in re.finditer(r'(?<![\w.])-?\d+(?:,\d{3})*(?:\.\d+)?(?!\w|\.\d)',source['quote']):
            if Decimal(match.group().replace(',',''))!=number:continue
            for left in range(0,12):
                for right in range(8,32):
                    candidate=source['quote'][max(0,match.start()-left):match.end()+right]
                    nums=re.findall(r'(?<![\w.])-?\d+(?:,\d{3})*(?:\.\d+)?(?!\w|\.\d)',candidate)
                    if [Decimal(n.replace(',','')) for n in nums]!=[number] or len(re.findall('[A-Za-z]',candidate))<3:continue
                    if unit=='USD' and '$' not in candidate:continue
                    if unit=='percent' and '%' not in candidate:continue
                    if unit=='count' and ('%' in candidate or '$' in candidate):continue
                    if source['quote'].count(candidate)==1:
                        return {'value_path':path,'unit':unit,'source':quote(source['source_id'],source['field'],candidate)}
    if unit in {'count','recipients','days'}:
        for source in sources:
            for word,stated in NUMBER_WORDS.items():
                if stated!=number:continue
                for m in re.finditer(r'\b'+word+r'\b',source['quote'],re.I):
                    candidate=source['quote'][m.start():m.end()+18]
                    if not re.search(r'\d|[$%]',candidate) and source['quote'].count(candidate)==1:
                        return {'value_path':path,'unit':unit,'source':quote(source['source_id'],source['field'],candidate)}
    raise ValueError(f'No narrow fixture citation for {path}={number} {unit}')


def make_entry(kind,key,value,sources,pack,*,resolution='resolved',explanation='Reviewed offline fixture interpretation; not autonomous extraction quality.',app=None):
    typed=node(value)
    return {'kind':kind,'binding_key':key,'value':typed,'applies_to':app or {'case_id':pack['case_id'],'scope_id':None,'ad_id':None,'group_id':None},
            'sources':sources,'numeric_bindings':[numeric_binding(p,v,sources,pack_registry(pack)) for p,v in numeric_leaves(typed)],
            'resolution':resolution,'explanation':explanation,'conflicts':[],'effective_on':None,'published_on':None}


def reviewed_response(pack,ledger):
    entries=[]
    kinds={'review':ConstraintKind.OBJECTIVE.value,'delivery':ConstraintKind.MEASUREMENT_DEFINITION.value,
           'contribution':ConstraintKind.CONTRIBUTION.value,'shared':ConstraintKind.SHARED_CAP.value,
           'reservation':ConstraintKind.RESERVATION.value,'rate_rule':ConstraintKind.SECONDARY_THRESHOLD.value,
           'bounded':ConstraintKind.BOUNDED_AUDIT.value,'test':ConstraintKind.TEST_DESIGN.value}
    for key,fact in ledger['facts'].items():
        if key.startswith('conditional:'):continue
        sources=[quote(s['source_id'],s['field'],s['quote']) for s in fact['sources']]
        entries.append(make_entry(kinds[key.split(':')[0]],key,fact['value'],sources,pack,explanation=fact['reason']))
    for key,fact in ledger['facts'].items():
        if not key.startswith('conditional:'):continue
        rule=fact['value'];limit=next(s for s in pack['sources'] if s['source_id']==rule['limit_id'])
        entries.append(make_entry(ConstraintKind.CAPACITY.value,None,
            {'remaining_capacity':int(limit['fields']['remaining_capacity']),'unit_name':None,'conversion_rule':None},
            [quote(limit['source_id'],'remaining_capacity',limit['fields']['remaining_capacity']),quote(limit['source_id'],'reason',limit['fields']['reason'])],pack,
            resolution='unresolved',explanation='Physical capacity units remain unknown; any conditional permission must be supplied separately.',
            app={'case_id':pack['case_id'],'scope_id':rule['scope_id'],'ad_id':rule['ad_id'],'group_id':None}))
    return {'case_id':pack['case_id'],'binding_rules_complete':True,'entries':entries,'creative_requirements':[],'unresolved_issues':[]}


def creative_response(pack):
    case_id=pack['case_id']
    request=next(s for s in pack['sources'] if s['source_id']==case_id and s['table']==pack['request_namespace'])
    q=quote(case_id,'question',request['fields']['question'])
    entries=[];requirements=[]
    if case_id in {'case_638','case_639'}:
        if case_id=='case_638':
            value={'allowed_transform':'top_fraction_crop','retained_pct':76,'copy_unchanged':True,'cta_unchanged':True}
            kind=ConstraintKind.CROP.value
        else:
            value={'requires_full_image':True,'alternate_allowed':False,'crop_allowed':False,'text_only_allowed':False}
            kind=ConstraintKind.PRODUCTION_LOCK.value
        entries.append(make_entry(kind,None,value,[q],pack))
        requirements=[{'asset_sha256':None,'card_position':None,'coverage_requirement':'full_region','ad_id':'ad_71','kind':'fine_print','start_ms':None,'end_ms':None,'bbox':[20,475,460,530],
                       'observation_ids':[],'reason':'Visible address needs the viewed footer region','source_ids':[case_id]}]
    else:
        comparisons=[s for s in pack['sources'] if s['table']=='ab_tests']
        sources=[quote(s['source_id'],field,s['fields'][field]) for s in comparisons for field in ['assignment_method','changed_element','held_fixed']]
        same_cta=case_id=='case_640'
        entries.append(make_entry(ConstraintKind.COMPARISON_DESIGN.value,None,
            {'cta_held_fixed':same_cta,'changed_elements':['copy_language'] if same_cta else ['copy_language','cta'],
             'audience_language':'te-IN','supplied_image_identical':True},sources+[q],pack))
        requirements=[{'asset_sha256':None,'card_position':None,'coverage_requirement':'recorded_samples','ad_id':'ad_85','kind':'image_overview','start_ms':None,'end_ms':None,'bbox':None,
                       'observation_ids':[],'reason':'Inspect the supplied shared photograph separately from copy and CTA','source_ids':[case_id]}]
    # A creative-only regression fixture does not claim complete funding semantics.
    return {'case_id':case_id,'binding_rules_complete':False,'entries':entries,'creative_requirements':requirements,
            'unresolved_issues':['Offline creative/design interpretation fixture; full planning bindings intentionally not supplied.']}
