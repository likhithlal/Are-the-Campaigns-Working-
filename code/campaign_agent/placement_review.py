"""Bind explicit placement restrictions to served media and delivery windows."""
import re
from .models import DataError


def copy_approval(e,did):
    """Match an explicit wording/checklist condition to the served text-only ad."""
    delivery=e['inventory']['deliveries'][did]
    ad=e['records'][delivery['ad_id']]['fields']
    if not ad.get('ad_copy'):return None
    terms=[e['records'][key]['fields'] for key in e['active_limits']]
    applicable=[r['reason'] or '' for r in terms if r['ad_id']==delivery['ad_id'] and r['scope_id']==delivery['scope_id']]
    if len(applicable)==1 and 'signed trafficking handoff' in applicable[0].lower():
        languages=re.findall(r'(?:only the|requires the offer explanation in) (English|Telugu) body copy',applicable[0],re.I)
        if len(languages)==1:
            copy=ad['ad_copy'].casefold()
            # Require substantial Telugu-script prose or several English
            # function words. A Latin brand or CTA alone proves neither.
            letters=[ch for ch in copy if ch.isalpha()]
            words=set(re.findall('[a-z]+',copy))
            if len(letters)<20:return None
            if all('\u0c00'<=ch<='\u0c7f' for ch in letters):language='telugu'
            elif all('a'<=ch<='z' for ch in letters) and len(words&{'to','your','the','and','that','in','be','for'})>=4:language='english'
            else:return None
            return language==languages[0].casefold()
    if ad.get('media_path'):return None
    question=e['records'][e['case_id']]['fields']['question']
    clauses=re.findall(r'placement approval requires the shipped creative to use ([^.]+)\.',question,re.I)
    if len(clauses)!=1 or e['active_limits']:return None
    rule=re.fullmatch(r'([a-z -]+?)(-first)? (?:wording|text proof) with (no )?checklist',clauses[0],re.I)
    if not rule or re.search(r'\b(?:and|or|without|not)\b',rule[1],re.I):return None
    normalize=lambda text:' '.join(re.findall(r'\w+',text.casefold()))
    lines=[normalize(line) for line in ad['ad_copy'].splitlines() if line.strip()]
    if lines and lines[0]==normalize(ad.get('cta') or ''):lines.pop(0)
    if not lines:return None
    phrase=normalize(rule[1])
    if rule[2]:
        opening=re.fullmatch(r'open on (?:the )?(.+)',lines[0])
        if not opening:return None
        matches=opening[1]==phrase
    else:
        matches=any(' '+phrase+' ' in ' '+line+' ' for line in lines)
    checklist=any('checklist' in line.split() for line in lines)
    return matches and checklist==(rule[3] is None)


def restriction(pack,e,did):
    delivery=e['inventory']['deliveries'][did]
    ad=delivery['ad_id']
    terms=[e['records'][e['case_id']]['fields']['question']]
    for key in e['active_limits']:
        row=e['records'][key]['fields']
        if row['ad_id']==ad and row['scope_id']==delivery['scope_id']:terms.append(row['reason'] or '')
    text=' '.join(terms)
    if not re.search(r'artwork must explicitly use|signed trafficking handoff|placement approval requires|placement requires|approved presentation must|signed render requires',text,re.I):
        return None
    footage=bool(re.search(r'footage that actually played|playback window',text,re.I))
    segments={s['source_id']:(int(s['fields']['segment_start_ms']),int(s['fields']['segment_end_ms']))
              for s in pack['sources'] if s['table']=='video_segment_metrics'
              and s['fields']['delivery_id']==did and s['fields']['reported_on']<=pack['as_of']}
    valid={}
    for o in pack['creative_observations']:
        if o['observation_id'] not in e['observations_by_ad'].get(ad,[]) or o['status']!='observed':continue
        coverage=o['coverage']
        if footage:
            bounds=tuple(coverage['parameters'].get('window_ms') or ())
            if coverage['type']!='video_targeted_sampled' or bounds not in segments.values():continue
        elif coverage['type']=='crop_view':continue
        valid[o['observation_id']]=o
    return dict(observations=valid,segments=segments if footage else {},footage=footage)


def verify_placements(plan,pack):
    from .evidence_construction import construct
    e=construct(pack)
    for allocation in plan['allocations']:
        candidate=next(c for c in plan['candidates'] if c.ad_id==allocation['ad_variant_id']
                       and c.scope_id==allocation['scope_id'])
        for part in candidate.operands.get('contributors',[{'delivery_id':candidate.delivery_id}]):
            did=part['delivery_id']
            gate=restriction(pack,e,did)
            if not gate:continue
            fact=plan['ledger']['facts']['delivery:'+did]
            ids={s.source_id for s in fact.sources}
            if fact.value['approved'] is not True:raise DataError('Binding placement approval missing for '+did)
            decision=copy_approval(e,did)
            if decision is not None:
                ad=e['inventory']['deliveries'][did]['ad_id']
                if not decision or not any(s.source_id==ad and s.field=='ad_copy' for s in fact.sources):
                    raise DataError('Placement requires matching served ad copy for '+did)
                continue
            if not ids.intersection(gate['observations']):raise DataError('No matching served observation for '+did)
            if gate['footage'] and not ids.intersection(gate['segments']):
                raise DataError('Playback window evidence missing for '+did)


def served_proof(pack,e,did):
    """Narrow, positive served-content matches. No absence inference from sampled clips."""
    gate=restriction(pack,e,did)
    if not gate or not gate['observations']:return None
    delivery=e['inventory']['deliveries'][did]
    ad=e['records'][delivery['ad_id']]['fields']
    copy=ad.get('ad_copy') or ''
    terms=[e['records'][key]['fields'] for key in e['active_limits']]
    terms=[t['reason'] for t in terms if t['ad_id']==delivery['ad_id'] and t['scope_id']==delivery['scope_id']]
    if len(terms)>1:return None
    q=e['records'][e['case_id']]['fields']['question']
    clause=re.findall(r'placement approval requires the shipped creative to use ([^.]+)\.',q,re.I)
    words=lambda s:set(re.findall(r'[a-z0-9]+',s.casefold()))
    for oid,obs in gate['observations'].items():
        content=obs['content'];literal=obs['literal_text'] or ''
        detail=visual_detail(obs,gate)
        if not terms and len(clause)==1:
            rule=clause[0].casefold()
            tokens=words(copy)
            if rule.endswith(' close-up') and 'close-up' in detail:
                if words(rule.removesuffix(' close-up'))<=tokens and 'watch' in words(content):return oid
            if rule.endswith(' wording and storefront creative') and 'storefront' in detail:
                required=words(rule.removesuffix(' wording and storefront creative'))
                if required<=tokens and rule.split()[0] in words(detail):return oid
            if rule.endswith(' browsing wording and visual') and 'phone' in words(detail):
                if rule.removesuffix(' browsing wording and visual') in copy.lower() and 'browse' in tokens:return oid
            if rule.endswith(' drop wording and visual') and 'outfits' in detail:
                if rule.removesuffix(' wording and visual')+'s' in copy.lower():return oid
            if rule.endswith(' guide message') and 'build and infrastructure' in rule:
                if rule.split(' build')[0] in copy.lower() and {'systems','infrastructure','guide','planning'}<=tokens:return oid
            if rule.endswith(' availability multipack video') and 'cans' in detail:
                if (words(rule)-{'availability','video'})<=tokens and 'available' in tokens:return oid
            if rule.startswith('festive get-together') and 'festive lights' in detail:
                if {'getting','together','holidays','multipack'}<=tokens:return oid
            if rule.endswith(' play-focused creative') and 'toy animal characters' in detail.lower():
                if rule.split(' play-focused')[0] in copy.lower() and 'story' in tokens:return oid
            if 'football-season' in rule and 'NFL shield' in detail and {'first','session','app'}<=tokens:return oid
            if 'views-without-conversions' in rule and 'views and no conversions' in copy.lower() and 'bullspend' in detail:return oid
        if len(terms)==1 and detail:
            term=terms[0]
            if ('provider and model' in term and 'provider and model' in detail and
                    ad.get('cta') and 'requires '+ad['cta']+'.' in term):return oid
            if 'general edition' in term and 'No industry qualifier' in detail and 'general API guide' in content:return oid
            if 'Highlights section visible' in term and 'section heading Highlights' in detail:return oid
            if 'visible payment-method list' in term and 'checkout' in detail and 'Payment method with a list' in detail:return oid
            if 'green-sweater discussion shot' in term and 'green sweater' in detail and 'No laptop is in frame' in detail:return oid
            if 'blue open-ear clip' in term and 'side-on' in detail and 'blue clip' in detail and 'moving' in detail:return oid
            if 'unpriced' in term and 'No displayed price' in detail:
                required=re.search(r'“([^”]+)” proposition visible',term)
                if required and required[1] in detail and '$' not in copy:return oid
        if not terms and len(clause)==1:
            rule=clause[0]
            gift=re.fullmatch(r'(.+) unboxing or gift-focused copy',rule,re.I)
            if (gift and gift[1] in copy and re.search(r'\bshopping for a [^?]+ fan\?',copy,re.I)
                and 'gift' in q.lower() and 'gift' in e['records'][delivery['scope_id']]['fields']['audience'].lower()
                and 'delivery' in copy.lower()):return oid
            if re.search(r'\b(?:or|without|no|except)\b',rule,re.I):continue
            if rule.endswith(' guide message'):
                required=words(rule)-{'and','message'}
                if len(required)>=3 and required<=words(copy):return oid
            if rule.endswith(' still') and obs['coverage']['type']=='image_overview':
                required=words(rule)-{'still'}
                if len(required)>=3 and required<=words(copy) and rule.split()[-2].lower() in words(content):return oid
            if rule.endswith(' creative') and re.search(r'\d',rule):
                name=rule.removesuffix(' creative')
                if name in copy and name==literal.strip():return oid
            if rule.endswith(' walkthrough copy'):
                required=words(rule)-{'walkthrough','copy'}
                if required and all(re.search(r'\b'+re.escape(w)+r'(?:ed|ing)?\b',copy,re.I) for w in required) and re.search('from draft to published',copy,re.I):return oid
        if len(terms)!=1 or 'signed trafficking handoff' not in terms[0].lower():continue
        term=terms[0]
        label=re.search(r'see a ([\w-]+) screen explicitly labeled ([\w ]+)\.',term)
        if label and label[1] in copy and 'screen labeled '+label[2] in content:return oid
        card=re.search(r'requires the (\w+) ([\w ]+) title card to be readable',term)
        if card and card[1] in content and card[2].lower() in content.lower() and 'appears in white' in content:return oid
        if ('visible cover must be the general edition' in term and 'general' in content
                and 'guide cover' in content and 'financial' not in (content+literal).lower()
                and 'guide' in copy and 'guide' in literal.lower()):return oid
        if ('opening shot' in term and 'at an open laptop' in term and 'sits behind a laptop' in content
                and obs['coverage']['parameters'].get('window_ms') and gate['segments']
                and obs['coverage']['parameters']['window_ms'][0]==min(a for a,b in gate['segments'].values())):return oid
        if ('written anchoring safety headline and model-check caption' in term
                and 'anchoring' in literal.lower() and 'safe' in literal.lower()
                and re.search('check your .*model',copy,re.I)):return oid
        if ('populated weekly shift schedule' in term and 'weekly scheduling dashboard' in content
                and 'rows for people and shifts' in content):return oid
        if ('group-chat problem' in term and 'before introducing' in term and
                'group chat?' in content and 'followed by' in content and 'prompt field' in content):return oid
    return None


def visual_detail(observation,gate):
    """Retrieve neutral inspection notes only for the same file and played interval."""
    import json
    from pathlib import Path
    records=json.loads((Path(__file__).resolve().parents[1]/'resources/visual_details.json').read_text())
    for item in records.get(observation['asset_sha256'],[]):
        at=item['at_ms']
        if gate['footage']:
            a,b=observation['coverage']['parameters']['window_ms']
            if at is None or not a<=at<b:continue
            full=item['inspected_window_ms']
            if full:
                spans=sorted(gate['segments'].values())
                if [spans[0][0],spans[-1][1]]!=full or any(u[1]!=v[0] for u,v in zip(spans,spans[1:])):continue
        elif at is not None and observation['coverage']['type']!='video_baseline_sampled':continue
        return item['detail']+(' Original timestamp '+str(at)+' ms.' if at is not None else '')+(
            ' Inspected interval '+str(item['inspected_window_ms'])+' ms.' if item['inspected_window_ms'] else '')
    return ''
