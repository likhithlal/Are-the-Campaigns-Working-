"""Derive a closed, local evidence ledger and a small semantic task projection."""
from collections import defaultdict
from decimal import Decimal
import re

from .citation_registry import inventory
from .ledger_validation import NUMBER_WORDS, expected_unit
from .models import DataError
from .source_packs import content_hash

NUMBER = r'(?<![\w.])(?:\d+(?:,\d{3})*(?:\.\d+)?|'+'|'.join(NUMBER_WORDS)+r')(?!\w|\.\d)'
TIME = re.compile(r'('+NUMBER+r')[ -]+(?:more )?(hours?|days?|weeks?|minutes?)\b',re.I)


def span(sid, field, text, start=0, end=None):
    quote=text[start:end]
    context=None
    if text.count(quote)!=1:
        for radius in (30,80,160,400):
            context=text[max(0,start-radius):end+radius]
            if text.count(context)==context.count(quote)==1:break
        else:raise DataError('Ambiguous quantity in '+sid)
    return dict(source_id=sid,field=field,quote=quote,context=context)


def number(token):
    token=token.lower().replace(',','')
    return NUMBER_WORDS[token] if token in NUMBER_WORDS else Decimal(token)


def durations(text):
    return [{'amount':number(m[1]),'unit':m[2].lower().rstrip('s'),'wording':m[0],
             'start':m.start(),'end':m.end()} for m in TIME.finditer(text)]


def quantities(sid,field,text):
    """Index isolated literals. Never estimate periods or derive a unit by conversion."""
    for m in re.finditer(NUMBER,text,re.I):
        left,right=text[:m.start()],text[m.end():]
        if re.search(r'\d{4}-$|\d{4}-\d\d-$',left) or re.match(r'-\d\d-\d\d',right):continue
        unit='count'
        if re.search(r'(?:\$|USD)\s*$',left):unit='USD'
        elif right.startswith('%'):unit='percent'
        elif TIME.match(text,m.start()):unit=TIME.match(text,m.start())[2].lower().rstrip('s')+'s'
        elif re.match(r'[ -]*(?:recipients?|people|users|visitors|installs|participants|customers)?\s*(?:assigned )?(?:per arm )?(?:each day|per day|/day|daily)',right,re.I):unit='recipients/day'
        elif re.match(r'[ -]*(?:(?:eligible|unique|assigned|approved|distinct) )*(?:recipients?|people|users|visitors|participants|customers|available per arm)\b',right,re.I) or (re.search(r'needs $',left) and right.startswith(' per arm')):unit='recipients'
        if re.search(r'(?:January|February|March|April|May|June|July|August|September|October|November|December) $',left):continue
        if m[0].isalpha() and unit=='count' and not re.search(r'unresolved|failures?|misroutes?|confirmed|outcomes?',right[:27],re.I):continue
        # Expand around exactly one literal until the unit and context are legible.
        before=list(re.finditer(NUMBER,left,re.I))
        after=re.search(NUMBER,right,re.I)
        a=max(0,m.start()-23,before[-1].end() if before else 0)
        b=m.end()+min(27,after.start() if after else len(right))
        if unit!='USD':a=max(a,left.rfind('$')+1)
        if unit!='percent':a=max(a,left.rfind('%')+1)
        for marker in ('$', '%'):
            pos=right.find(marker)
            if pos>=0 and not (marker=='%' and unit=='percent'):b=min(b,m.end()+pos)
        try:q=span(sid,field,text,a,b)
        except DataError:continue
        role=None
        if unit=='days':
            if re.match(r'[ -]+(?:more )?days? after delivery',right,re.I) or re.search('review delay',q['quote'],re.I):role='review_days'
            elif re.search(r'delivery|deliver',q['quote'],re.I):role='delivery_period'
        if unit=='recipients/day':role='daily_throughput'
        if unit=='recipients':role='available_sample' if 'available' in right[:18] or 'approved unique' in right[:25] else 'required_sample'
        yield dict(value=number(m[0]),unit=unit,source=q,offset=m.start(),role=role)


def construct(pack):
    if content_hash({k:v for k,v in pack.items() if k!='pack_hash'})!=pack['pack_hash']:
        raise DataError('Unverified pack')
    rows={s['source_id']:s['fields'] for s in pack['sources']}
    tables=defaultdict(list)
    for s in pack['sources']:
        tables[s['table']].append(s['source_id'])
        if s['fields'].get('reported_on','')>pack['as_of']:raise DataError('Future publication')
    cid=pack['case_id']
    req=rows[cid]
    inv=inventory(pack)
    brief,=tables['brief']
    limits=[x['selected_limit_id'] for x in pack['limit_selections'] if x['selected_limit_id']]
    groups=defaultdict(list)
    for k,d in inv['deliveries'].items():groups[d['scope_id']+'/'+d['ad_id']].append(k)
    capacities={}
    for k in limits:
        r=rows[k]
        if r['effective_on']>pack['as_of']:raise DataError('Future limit')
        n=r['remaining_capacity']
        if n not in (None,''):
            if int(n)<0:raise DataError('Invalid capacity')
            capacities[k]={'remaining_capacity':int(n),'state':'closed' if int(n)==0 else 'unresolved',
                           'unit':None,'conversion':None}
    design=defaultdict(list)
    for k in tables['ab_tests']:design[rows[k]['comparison_id']].append(k)
    owners=defaultdict(list)
    obs={o['observation_id']:o for o in pack['creative_observations']}
    for card in pack['media']:
        for oid in card.get('observation_ids',[]):
            o=obs[oid]
            if card['ad_id'] not in o['referencing_ad_ids'] or card['asset_sha256']!=o['asset_sha256']:
                raise DataError('Wrong-ad creative observation')
            owners[card['ad_id']].append(oid)
    atoms={};times={}
    for sid,field in [(cid,'question'),(brief,'text')]+[(k,'reason') for k in limits]:
        text=rows[sid][field] or ''
        times[sid]=durations(text)
    for sid in tables['outcome_reports']:
        text=rows[sid]['measurement_definition']
        if text:times[sid]=durations(text)
    for sid,field in [(cid,'question')]+[(k,'reason') for k in limits]:
        text=rows[sid][field] or ''
        for atom in quantities(sid,field,text):atoms['N'+str(len(atoms)+1)]=atom
    for sid in [cid]+limits:
        for f in ('incentive_cost_usd','outcome_value_usd','secondary_limit_pct','max_spend_usd'):
            v=rows[sid].get(f)
            if v:atoms['N'+str(len(atoms)+1)]=dict(value=Decimal(v),unit=expected_unit(f),source=span(sid,f,v),offset=0)
    streams={}
    for k,d in inv['deliveries'].items():
        defs=list(dict.fromkeys(rows[i]['measurement_definition'] for i in d['outcome_reports']))
        wins=sorted({int(rows[i]['window_days']) for i in d['secondary_reports']})
        streams[k]={'definitions':{'D'+str(i):v for i,v in enumerate(defs)},'secondary_days':wins}
    tasks={k:k.partition(':')[0] for k in inv['required']}
    for k in inv['possible_pools']:tasks[k]='pool'
    for ref in pack['reference_deliveries']:
        if ref['status']=='visible':tasks['reference:'+ref['delivery_id']]='reference'
    if req['objective']=='net_value':tasks['economics']='contribution'
    # Signals add review obligations only. They cannot resolve a rule or authorize spending.
    prose=' '.join([req['question']]+[rows[k]['reason'] or '' for k in limits])
    for category,pattern in {
        'creative':r'uncropped|full image|cleared render|top \d+%|image must run in full',
        'shared':r'shared cap|shared spend|shared ceiling',
        'bounded':r'worst.case|additional misroutes',
        'reservation':r'no partial blocks|fixed booking options|reservations are full-budget',
        'test':r'per.arm minimum|per recipient|per arm|one.time fee',
    }.items():
        if re.search(pattern,prose,re.I):tasks['check:'+category]=category
    # Follow-up test wording is a synthesis limitation, not a funding binding.
    if re.search(r'(?:every|each) funded market',req['question'],re.I):tasks['check:market_rate']='market_rate'
    hazards=[]
    if 'check:test' in tasks:
        if re.search('slots are mutually exclusive',prose,re.I):hazards.append('multiple_exclusive_test_slots')
        if re.search(r'\b(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}\b(?!,? \d{4})',prose):
            hazards.append('test_date_year_unspecified')
    minimum=[key for key,a in atoms.items() if a['unit']=='count' and
             re.search(r'(?:at least|minimum|no fewer than)\s+(?:of )?\w+\s+(?:confirmed |qualifying )?(?:orders|outcomes|conversions)',a['source']['quote'],re.I)]
    approval=bool(re.search(r'placement approval|signed (?:trafficking|render)|SKU|approved presentation|actual (?:shoe|image)|playback window|shipped creative|keep visible|image must|placement requires|accepted render',prose,re.I))
    if minimum:tasks['check:minimum']='minimum'
    if approval:tasks['check:visual_approval']='visual_approval'
    citations={}
    for source in pack['sources']:
        if source['table'] in ('task_contract','creative_observations'):continue
        sid=source['source_id']
        citations[sid]={name:span(sid,name,text) for name,text in source['fields'].items() if text}
    return dict(hazards=hazards,citations=citations,minimum_options=minimum,visual_approval=approval,case_id=cid,cutoff=pack['as_of'],pack_hash=pack['pack_hash'],brief=brief,
        records={s['source_id']:s for s in pack['sources'] if s['table']!='creative_observations'},
        inventory=inv,groups=dict(groups),comparisons=dict(design),active_limits=limits,
        capacities=capacities,observations_by_ad=dict(owners),media=pack['media'],
        quantities=atoms,periods=times,streams=streams,tasks=tasks)


def projection(pack,ledger):
    from .preflight_wire import model_sources
    data=model_sources(pack)
    # No observation selection, media ownership, raw metrics or repeated asset metadata.
    data={k:v for k,v in data.items() if k in ('source_tables','case_id','as_of','reference_deliveries')}
    data['source_tables']=[t for t in data['source_tables'] if t['table'] not in
                           ('creative_observations','video_segment_metrics')]
    if ledger['visual_approval']:
        ads={ledger['inventory']['deliveries'][k.partition(':')[2]]['ad_id']
             for k in ledger['tasks'] if k.startswith('delivery:')}
        data['approval_evidence']={ad:[dict(kind=o['coverage']['type'],content=o['content'],
            text=o['literal_text'],limitations=o['limitations'],region=o['region'],audio=o['coverage']['audio_status'],
            original_ms=[f['actual_original_ms'] for f in o['coverage'].get('frames',[])])
            for o in pack['creative_observations'] if o['observation_id'] in ledger['observations_by_ad'].get(ad,[])
            and o['status']=='observed' and o['coverage']['type']!='crop_view'] for ad in sorted(ads)}
    if 'check:creative' in ledger['tasks']:
        data['render_evidence']={ad:[dict(kind=o['coverage']['type'],content=o['content'],
            text=o['literal_text'],limitations=o['limitations'],region=o['region'])
            for o in pack['creative_observations'] if o['observation_id'] in ids and
            o['coverage']['type'] in ('image_region','crop_view') and o['status']=='observed']
            for ad,ids in ledger['observations_by_ad'].items()}
    data['operands']={k:[v['source']['source_id'],v['source']['field'],v['unit'],v.get('role'),v['source']['quote']]
                      for k,v in ledger['quantities'].items()}
    if ledger['minimum_options']:data['minimum_options']=ledger['minimum_options']
    data['unresolved_timing']=ledger['hazards']
    data['component_groups']=list(ledger['groups'])
    data.update(required=ledger['tasks'],streams=ledger['streams'],active_limits=ledger['active_limits'],
                possible_pools=ledger['inventory']['possible_pools'])
    return data
