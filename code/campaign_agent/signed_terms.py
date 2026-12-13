"""Compile complete request-wide caps and alternative signed booking quotes."""
import re
from decimal import Decimal


def shared_versions(e):
    cid=e['case_id']
    text=e['records'][cid]['fields']['question']
    members=re.findall(r'shared cap covers (ad_\d+) and (ad_\d+) together',text,re.I)
    if len(members)!=1:return
    versions=list(re.finditer(r'shared cap published and effective on (\d{4}-\d{2}-\d{2}) (?:was|is) \$(\d+)\.',text,re.I))
    if not versions or len(versions)+1!=len(re.findall('shared cap',text,re.I)):return
    result=[]
    for match in versions:
        ref=next((k for k,a in e['quantities'].items() if a['source']['source_id']==cid and
                  a['source']['field']=='question' and a['unit']=='USD' and a['offset']==match.start(2)),None)
        if not ref:return
        result.append(dict(label=match.group(1),group_id='+'.join(members[0]),ad_ids=list(members[0]),
                           effective_on=match.group(1),reported_on=match.group(1),cap_usd=ref))
    if len({r['label'] for r in result})==len(result):return result


def historical_alternatives(e):
    cid=e['case_id']
    text=e['records'][cid]['fields']['question']
    if not (re.search('at most one',text,re.I) and re.search('round(?:ing)? (?:the projected count )?down',text,re.I)
            and re.search(r'historical (?:outcomes|spend)',text,re.I)
            and re.search(r'settled historical secondary rate',text,re.I)):return
    def find_key(sid,field,offset=None):
        keys=[k for k,a in e['quantities'].items() if a['source']['source_id']==sid
              and a['source']['field']==field and a['unit']=='USD' and (offset is None or a['offset']==offset)]
        if len(keys)==1:return keys[0]
    options=[]
    contributions=[]
    for sid in e['active_limits']:
        row=e['records'][sid]['fields']
        reason=row['reason'] or ''
        amount=re.search(r'^Signed (?:account finance terms for this full|indivisible booking for the next flight:) \$(\d+(?:\.\d+)?) (?:booking|total)',reason,re.I)
        if not amount:return
        ref=find_key(sid,'max_spend_usd')
        if not ref or e['quantities'][ref]['value']!=Decimal(amount[1]):return
        package=find_key(sid,'reason',amount.start(1))
        if not package or e['quantities'][package]['value']!=e['quantities'][ref]['value']:return
        group=row['scope_id']+'/'+row['ad_id']
        if group not in e['groups'] or len(e['groups'][group])!=1:return
        if 'economics' in e['tasks']:
            unit=re.search(r'Contribution is \$(\d+(?:\.\d+)?) per qualifying order',reason,re.I)
            incentive=find_key(cid,'incentive_cost_usd')
            if not unit or not incentive or 'before the per-order incentive' not in reason or 'subtract the per-order incentive' not in text:return
            value=find_key(sid,'reason',unit.start(1))
            if not value:return
            contributions.append(dict(ad=row['ad_id'],unit_contribution=value,incentive=incentive,
                                      incentive_already_included=False))
        options.append(dict(label=group,projection='historical_floor',exclusive_tags=['single_booking'],
                            package_price_usd=package,components=[dict(group=group,price_usd=ref,outcomes=None,
                            secondary_denominator=None,secondary_numerator=None)]))
    expected={k.partition(':')[2] for k in e['tasks'] if k.startswith('delivery:')}
    if len(options)<2 or len(options)!=len(expected) or {e['groups'][o['label']][0] for o in options}!=expected:return
    out=dict(reservation=options,review={'policy':'fixed_historical'})
    if contributions:out['contribution']=contributions
    return out


def replay_bindings(repo,pack,report,retained,provenance):
    """Resolve operand errors only. Preserve every outstanding substantive issue."""
    from .semantic_extraction import construct,process_response,_wire_from_rules
    e=construct(pack)
    from .relative_schedule import signed_schedule
    schedule=signed_schedule(e)
    if schedule and all((i.get('task')=='test' and i.get('state')=='unresolved') or
                        (i.get('reason')=='Unsupported date role' and i.get('invalid_value')=='test') or
                        ('only needs the quoted slot parameters' in i.get('reason','') and i.get('state')=='unresolved')
                        for i in report['issues']):
        wire=_wire_from_rules(e,[d for d in retained if d['task']!='test'])
        wire['decisions']['test']=schedule['terms']
        doc,check,_=process_response(wire,pack,repo.root,dict(provenance,source_rebinding=['test']))
        return doc,check
    issues=[i for i in report['issues'] if i.get('state')]
    if issues and all('performance rows, not qualifying rollout placements' in i['reason'] for i in issues):
        from .cohort_review import direct_history
        wire=_wire_from_rules(e,retained)
        proof=direct_history(pack,wire)
        q=e['records'][e['case_id']]['fields']['question']
        if (proof and 'approved rollout placements' in q and 'separate test slot' in q
            and all(i['task'] in proof and proof[i['task']]['region'] in q for i in issues)):
            doc,check,_=process_response(wire,pack,repo.root,dict(provenance,direct_history=proof))
            return doc,check
    if (len(issues)==2 and any('schema only allows pooled' in i['reason'] for i in issues)
            and any('random assignment unsupported' in i['reason'] for i in issues)
            and len(e['inventory']['possible_pools'])==1 and len(e['comparisons'])==1):
        # Neither a shared roster nor deduplication proves random assignment.
        # Keep conflicting treatment batches separate, with no pooled funding.
        wire=_wire_from_rules(e,retained)
        cid,links=next(iter(e['comparisons'].items()))
        rows=[e['records'][k]['fields'] for k in links]
        pool=next(iter(e['inventory']['possible_pools']))
        from .semantic_schema import wire_name
        if (all('roster' in a['assignment_method'] and 'random' not in a['assignment_method'].lower() for a in rows)
            and wire_name('comparison:'+cid) in wire['decisions']):
            wire['decisions'][wire_name('comparison:'+cid)]['assignment']='unresolved'
            wire['decisions'][wire_name(pool)]={'method':'individual_only'}
            doc,check,_=process_response(wire,pack,repo.root,dict(provenance,source_rebinding=[pool]))
            return doc,check
    if issues:
        # Two distinct publication dates are versions. A pending creative
        # question is not a completed comparison or a rollout condition.
        text=e['records'][e['case_id']]['fields']['question']
        versions=shared_versions(e)
        if not versions or len(versions)<2 or 'The test is awaiting approval.' not in text:return None,report
        if e['comparisons'] or 'check:test' in e['tasks']:return None,report
        if not all((i.get('task')=='check:shared' and 'cap-date phrasing' in i['reason'])
                   or (i.get('task')=='review' and 'comparison task schema' in i['reason']
                       and 'pending creative question' in i['reason']) for i in issues):return None,report
    terms=historical_alternatives(e) or fixed_bundle(e)
    shared=shared_versions(e)
    if shared:terms={'shared':shared}
    if not terms:return None,report
    wire=_wire_from_rules(e,retained)
    wire['decisions'].update(terms)
    doc,check,_=process_response(wire,pack,repo.root,dict(provenance,source_rebinding=sorted(terms)))
    return doc,check


def fixed_bundle(e):
    """Extract standalone quotes and overlapping two-market offers by amount offset."""
    cid=e['case_id']
    req=e['records'][cid]['fields']
    text=req['question']
    if ('bundle overlaps both standalone buys' not in text or 'cannot be prorated' not in text
            or 'combined projected uninstall and install counts' not in text
            or req['objective']!='max_confirmed_outcomes' or req['secondary_operator']!='<='):return
    combined=re.search(r'Apply the (\d+(?:\.\d+)?)% secondary limit',text)
    if not combined or Decimal(combined[1])!=Decimal(req['secondary_limit_pct']):return
    keys={v['offset']:k for k,v in e['quantities'].items()
          if v['source']['source_id']==cid and v['source']['field']=='question'}
    def group(region,ad):
        options=[key for key in e['groups'] if key.endswith('/'+ad)
                 and e['records'][key.partition('/')[0]]['fields']['region']==region]
        return options[0] if len(options)==1 else None
    singles=list(re.finditer(r'spend \$(\d+) on (ad_\d+) in ([\w -]+?) for (\d+) qualifying orders from (\d+) installs with (\d+) expected uninstalls?\.',text))
    bundle=re.search(r'bundle: spend \$(\d+) on ([\w -]+?) (ad_\d+) for (\d+) qualifying orders and \$(\d+) on ([\w -]+?) (ad_\d+) for (\d+)\.',text)
    quality=re.search(r'bundle projects (\d+) uninstalls? from (\d+) ([\w -]+?) installs and (\d+) from (\d+) ([\w -]+?) installs\.',text)
    if len(singles)!=2 or not bundle or not quality:return
    options=[]
    components=[]
    for line in singles:
        key=group(line[3],line[2])
        if not key:return
        part=dict(group=key,price_usd=keys.get(line.start(1)),outcomes=keys.get(line.start(4)),
                  secondary_numerator=keys.get(line.start(6)),secondary_denominator=keys.get(line.start(5)))
        if not all(part.values()):return
        options.append(dict(label=key,components=[part],exclusive_tags=[key],
                            projection='signed_fixed_counts',package_price_usd=part['price_usd']))
    for i,j in [(1,1),(5,4)]:
        if bundle[i+1]!=quality[j+2]:return
        key=group(bundle[i+1],bundle[i+2])
        part=dict(group=key,price_usd=keys.get(bundle.start(i)),outcomes=keys.get(bundle.start(i+3)),
                  secondary_numerator=keys.get(quality.start(j)),secondary_denominator=keys.get(quality.start(j+1)))
        if not all(part.values()):return
        components.append(part)
    tags=[o['label'] for o in options]
    if len(set(tags))!=2 or set(tags)!={p['group'] for p in components}:return
    options.append(dict(label='bundle',components=components,exclusive_tags=tags,projection='signed_fixed_counts',
                        package_price_usd=None))
    result=dict(reservation=options,review={'policy':'fixed_projection'})
    if 'check:market_rate' in e['tasks']:
        market=re.search(r'(\d+)% uninstall cap in every funded market',text)
        if not market or market.start(1) not in keys:return
        result['rate_rule']=[dict(label='market',per_scope=True,operator='<=',limit_pct=keys[market.start(1)])]
    return result
