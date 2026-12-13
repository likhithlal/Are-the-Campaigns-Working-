"""Test only. Migrate independent reviewed judgments, never the reviewed allocations."""
from copy import deepcopy
from campaign_agent.evidence_construction import construct
from campaign_agent.semantic_schema import decision_slots, evidence_states


def _props(slot):
    value=slot.value_schema
    if slot.many:value=value['items']
    return value['properties']


def selections(pack,review):
    """Schema-shaped synthetic selections. Not a live extraction."""
    e=construct(pack)
    slots=decision_slots(e)
    rows={s['source_id']:s['fields'] for s in pack['sources']}
    def find(fact_key):
        for slot in slots:
            if slot.task_key==fact_key:return slot
        kind,_,_=fact_key.partition(':')
        for slot in slots:
            if slot.many and slot.identity.get('task')==kind:return slot
            if not slot.many and slot.task_key==kind:return slot
        return None
    def ref(value,unit,ad=None,field=None):
        if value is None:return None
        return next(k for k,a in e['quantities'].items() if a['value']==value and a['unit']==unit
                    and (not field or field==a['source']['field'])
                    and rows[a['source']['source_id']].get('ad_id',ad)==ad)
    bodies={s.wire_name:[] for s in slots if s.many}
    singles={}
    def emit(slot,body):
        cleaned={name:body[name] for name in _props(slot)}
        if slot.many:bodies[slot.wire_name].append(cleaned)
        else:singles[slot.wire_name]=cleaned
    for k,f in review['facts'].items():
        slot=find(k)
        if slot is None:continue
        v=deepcopy(f['value']);t,_,ident=k.partition(':')
        props=_props(slot)
        if t=='review':
            policy='fixed_projection' if v['secondary_level']=='fixed_projection' else 'fixed_historical' if v['fixed_only'] else 'divisible'
            if policy not in props['policy']['enum']:policy=props['policy']['enum'][0]
            body=dict(policy=policy)
        elif t=='delivery':
            if k not in e['tasks']:continue
            s=e['streams'][ident]
            body=dict(suitable=True,audience=v['compatible_audience'])
            if 'approved' in props:body['approved']=v['approved']
            if 'use' in props:body['use']=[i for i,d in s['definitions'].items() if d in v['definitions']]
            if 'secondary_days' in props:body['secondary_days']=v['secondary_window_days']
            if 'minimum' in props:body['minimum']=None
        elif t=='comparison':
            v.pop('comparison_id',None)
            for field in ('held_fixed','varied'):v[field]=[x for x in v[field] if x!='CTA']
            design=' '.join(rows[sid]['assignment_method'] for sid in e['comparisons'][ident])
            states=evidence_states(design)
            v['overlap']=states['overlap'];v['verification_open']=states['verification_open']
            if 'booking_basis' in props:
                raw=v.get('booking_basis') or {}
                if isinstance(raw,list):raw={item['batch']:item['basis'] for item in raw}
                v['booking_basis']={batch:raw[batch] for batch in props['booking_basis']['properties']}
            else:v.pop('booking_basis',None)
            body=v
        elif t=='reference':
            v.pop('delivery_id',None);v.pop('ad_source',None);body=v
        elif t=='pool':body=dict(method=v.get('reporting',v.get('secondary_aggregation')))
        elif t=='bounded':
            body=dict(batch=ident,failures='N6',unresolved='N3')
        elif t=='rate_rule':
            v['limit_pct']=ref(v['limit_pct'],'percent',field='question' if v['per_scope'] else 'secondary_limit_pct')
            v['label']=ident;body=v
        elif t=='creative':
            body=dict(original_conforms=v.get('original_conforms'),render=v.get('allowed_transform','full_image_locked'),retained_pct=ref(v.get('retained_pct'),'percent',ident))
        elif t=='contribution':
            body=dict(ad=ident or None,unit_contribution=ref(v['unit_contribution'],'USD',ident),
                      incentive=ref(v['incentive'],'USD'),incentive_already_included=v['incentive_already_included'])
        elif t=='shared':
            v['cap_usd']=ref(v['cap_usd'],'USD');v['label']=ident;body=v
        elif t=='reservation':
            body=dict(label=v['option_id'],exclusive_tags=v['exclusive_tags'],projection=v['projection'],
                      components=[],package_price_usd=None)
            for i,c in enumerate(v['components']):
                group=c['scope_id']+'/'+c['ad_id']
                if v['projection']=='historical_floor':
                    values=[ref(c['price_usd'],'USD',c['ad_id'],field='max_spend_usd'),None,None,None]
                else:
                    refs={'seattle':[[2,3,4,5]],'boston':[[6,7,8,9]],'bundle':[[10,11,15,14],[12,13,17,16]]}
                    values=['N'+str(j) for j in refs[ident][i]]
                body['components'].append(dict(group=group,**dict(zip(('price_usd','outcomes','secondary_denominator','secondary_numerator'),values))))
        elif t=='test':
            body=dict(fees=None,price_schedule_complete=False,throughput_mode=None,
                      shared_daily_throughput=None,start_date=None,review_days=None,result_deadline=None,
                      arms=[dict(arm_id=a['arm_id'],pricing_basis=a['pricing_basis'],media_price_usd=ref(a['media_price_usd'],'USD'),
                                 required_sample=None,available_sample=None,sample_unit=None,daily_throughput=None) for a in v['arms']])
        else:continue
        emit(slot,body)
    for pool in e['inventory']['possible_pools']:
        slot=find(pool)
        if slot and pool not in review['facts'] and slot.wire_name not in singles:
            emit(slot,{'method':'excluded'})
    decisions=dict(singles)
    for name,items in bodies.items():
        if items:decisions[name]=items
    return dict(decisions=decisions,issues=[])
