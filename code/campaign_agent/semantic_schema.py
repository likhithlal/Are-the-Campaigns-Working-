"""Strict per-pack selection grammar. No positional citation references."""
import re
from .ledger_validation import expected_unit
from .models import DataError

VERSION='semantic-extraction-v5'
TEXT={'type':'string'}
BOOL={'type':'boolean'}
MAYBE={'type':['boolean','null']}
OPTION={'type':['string','null']}
_NAME=re.compile(r'[A-Za-z_][A-Za-z0-9_-]{0,63}')
# Documented strict structured-output subset already accepted by this adapter:
# object, array, string, boolean, integer, enum, anyOf, and null. Every object
# is closed and fully required. Property names stay within the identifier subset.
_UNSUPPORTED=frozenset({'minItems','maxItems','uniqueItems','minLength','maxLength','pattern','format',
                        'minimum','maximum','multipleOf','oneOf','allOf','not','if','then','else','$ref','$defs'})


def obj(**fields):
    return dict(type='object',properties=fields,required=list(fields),additionalProperties=False)


def array(item):
    return dict(type='array',items=item)


def enum(*choices):
    return dict(type='string',enum=list(choices))


def wire_name(task_key):
    name=re.sub(r'[^A-Za-z0-9_-]','_',task_key)
    if not name or name[0].isdigit():name='k_'+name
    if len(name)>64:
        from hashlib import sha256
        name=name[:55]+'_'+sha256(task_key.encode()).hexdigest()[:8]
    if not _NAME.fullmatch(name):raise DataError('Decision key is outside the strict property-name subset')
    return name


def assert_provider_subset(node,path='$'):
    if isinstance(node,list):
        for i,child in enumerate(node):assert_provider_subset(child,f'{path}[{i}]')
        return
    if not isinstance(node,dict):return
    banned=_UNSUPPORTED.intersection(node)
    if banned:raise DataError('Unsupported strict-schema keyword at '+path+': '+','.join(sorted(banned)))
    if 'anyOf' in node:
        if set(node)!={'anyOf'}:raise DataError('anyOf schema carries unsupported keywords at '+path)
        for i,child in enumerate(node['anyOf']):assert_provider_subset(child,f'{path}/anyOf[{i}]')
        return
    if node.get('type')=='object':
        if node.get('additionalProperties') is not False or set(node.get('required',()))!=set(node.get('properties',())):
            raise DataError('Strict object must be closed and fully required at '+path)
        for name,child in node['properties'].items():
            if not _NAME.fullmatch(name):raise DataError('Property name outside the strict subset at '+path+'.'+name)
            assert_provider_subset(child,path+'.'+name)
        return
    if node.get('type')=='array':
        if set(node)!={'type','items'}:raise DataError('Array schema carries unsupported keywords at '+path)
        assert_provider_subset(node['items'],path+'[]')
        return
    kind=node.get('type')
    if kind=='null' and set(node)=={'type'}:return
    if kind=='string' or kind=='integer' or kind=='boolean':
        allowed={'type'}|({'enum'} if 'enum' in node else set())
        if set(node)!=allowed:raise DataError('Unsupported scalar keywords at '+path)
        return
    if isinstance(kind,list) and set(kind)<={'boolean','null','string','integer'} and set(node)=={'type'}:
        return
    raise DataError('Unsupported strict-schema node at '+path)


def evidence_states(design):
    # Positive/negative evidence predicates are deliberately conservative. Silence
    # never establishes a negative. Opposing signals cannot establish either.
    patterns={
        'overlap':(r'already exposed households received an additional|subjects appeared in both arms|overlap was confirmed',
                   r'one eligible assignment per subject across both arms|roster passed deduplication and no replacements|no (?:participant |household )?overlap (?:was |is )?(?:found|confirmed)'),
        'verification_open':(r'(?:publisher check|verification|review)[^.]{0,95}(?:still open|remains open|is pending)',
                             r'(?:publisher check|verification|review)[^.]{0,55}(?:was closed|is complete\b|has closed)')}
    result={}
    for k,(yes,no) in patterns.items():
        a,b=(bool(re.search(p,design,re.I)) for p in (yes,no))
        result[k]='unknown' if a==b else 'established' if a else 'explicitly_ruled_out'
    return result


def _rows(e):
    return {sid:rec['fields'] for sid,rec in e['records'].items()}


def _design_text(e,comparison_id):
    rows=_rows(e)
    return ' '.join(rows[sid]['assignment_method'] for sid in e['comparisons'][comparison_id])


def _confirmed_standalone(e,rows,batch):
    delivery=e['inventory']['deliveries'][batch]
    outs,secs=delivery['outcome_reports'],delivery['secondary_reports']
    if not outs or not secs:return False
    latest_o=max(outs,key=lambda k:rows[k]['reported_on'])
    latest_s=max(secs,key=lambda k:rows[k]['reported_on'])
    return rows[latest_o].get('count') not in (None,'') and rows[latest_s].get('numerator') not in (None,'')


def booking_support(e,comparison_id):
    """Bases with source-backed evidence. None means contamination was not established.

    An empty dict means overlap is documented but at least one assigned delivery has
    no supported basis, so the schema must not invent one.
    """
    rows=_rows(e)
    ids=e['comparisons'][comparison_id]
    if evidence_states(_design_text(e,comparison_id))['overlap']!='established':return None
    from collections import Counter
    arms=Counter(rows[sid]['arm_id'] for sid in ids)
    choices={}
    for sid in ids:
        batch=rows[sid]['delivery_id']
        delivery=e['inventory']['deliveries'][batch]
        eligible=rows[delivery['scope_id']]['eligible']=='1'
        text=rows[sid]['assignment_method']
        found=[]
        if not eligible:found.append('ineligible_scope')
        else:
            if arms[rows[sid]['arm_id']]==1 and _confirmed_standalone(e,rows,batch):
                found.append('standalone_incumbent')
            if re.search(r'opt-in|opt in|self-select|selected (?:sub)?population|responded to',text,re.I):
                found.append('selected_subpopulation')
        if found:choices[batch]=found
    assigned={rows[sid]['delivery_id'] for sid in ids}
    if set(choices)!=assigned:return {}
    order=['standalone_incumbent','selected_subpopulation','ineligible_scope']
    return {batch:[b for b in order if b in found] for batch,found in choices.items()}


class Slot:
    def __init__(self,task_key,value_schema,identity,repair_key,many=False):
        self.task_key=task_key
        self.wire_name=wire_name(task_key)
        self.value_schema=value_schema
        self.identity=identity
        self.repair_key=repair_key
        self.many=many

    def bind(self,body):
        return {**self.identity,**body}


_STRUCTURED_ROLE={'price_usd':'max_spend_usd','incentive':'incentive_cost_usd',
                   'unit_contribution':'outcome_value_usd','limit_pct':'secondary_limit_pct'}
_SAMPLE_ROLE={'review_days':'review_days','available_sample':'available_sample','required_sample':'required_sample',
              'daily_throughput':'daily_throughput','shared_daily_throughput':'daily_throughput'}
_OPERAND_FIELDS=('unit_contribution','incentive','retained_pct','cap_usd','limit_pct','failures','unresolved',
                 'package_price_usd','price_usd','outcomes','secondary_numerator','secondary_denominator',
                 'media_price_usd','amount_usd','shared_daily_throughput','review_days','daily_throughput',
                 'required_sample','available_sample','minimum_outcomes')


def legal_operands(e, field):
    """Unit-compatible N keys the compiler can bind for one operand field."""
    unit=expected_unit(field)
    if not unit:return []
    keys=[]
    for key,atom in e['quantities'].items():
        if atom['unit']!=unit:continue
        source=atom['source']
        if source['field'] not in ('question','reason') and source['field']!=_STRUCTURED_ROLE.get(field):
            continue
        if field in _SAMPLE_ROLE and atom.get('role')!=_SAMPLE_ROLE[field]:continue
        quote=source['quote']
        if field=='retained_pct' and not re.search(r'top\s+\d+%',quote,re.I):continue
        if field=='minimum_outcomes' and not re.search(r'(?:at least|minimum|no fewer than)\s+(?:of )?\w+\s+(?:confirmed |qualifying )?(?:orders|outcomes|conversions)',quote,re.I):
            continue
        keys.append(key)
    if field=='unit_contribution':
        specific=[k for k in keys if e['quantities'][k]['source']['field']=='outcome_value_usd' or
                  re.search(r'retained|contribution|outcome value|per order',e['quantities'][k]['source']['quote'],re.I)]
        if specific:return specific
    if field=='incentive':
        return [k for k in keys if e['quantities'][k]['source']['field']=='incentive_cost_usd' or
                re.search(r'incentive',e['quantities'][k]['source']['quote'],re.I)]
    return keys


def operand_schema(e, field, nullable=False):
    """Closed enum of legal N keys. No free string when nothing qualifies."""
    keys=legal_operands(e, field)
    if not keys:return {'type':'null'}
    choice={'type':'string','enum':keys}
    if nullable:return {'anyOf':[choice,{'type':'null'}]}
    return choice


def operand_catalog(e):
    """Permitted keys with the original value, unit and supporting wording."""
    catalog={}
    for field in _OPERAND_FIELDS:
        rows=[]
        for key in legal_operands(e, field):
            atom=e['quantities'][key]
            source=atom['source']
            rows.append({'key':key,'value':str(atom['value']),'unit':atom['unit'],
                         'source':source['source_id']+'.'+source['field'],'wording':source['quote']})
        if rows or field in {'unit_contribution','incentive','retained_pct'}:
            catalog[field]=rows
    return catalog


def pool_methods(e, key):
    """Offer pooled methods only when a disjoint roster is already established."""
    rows=_rows(e)
    members=e['inventory']['possible_pools'][key]
    ids=[sid for arm in e['comparisons'].values() for sid in arm if rows[sid]['delivery_id'] in members]
    design=' '.join(rows[sid]['assignment_method'] for sid in ids)
    covered={rows[sid]['delivery_id'] for sid in ids}==set(members)
    if evidence_states(design)['overlap']=='explicitly_ruled_out' and covered and len(members)>1:
        return ['pooled','each_delivery','individual_only','excluded']
    return ['individual_only','excluded']


def _included(slot,only):
    if only is None:return True
    names={slot.repair_key,slot.task_key,slot.wire_name}
    if names.intersection(only):return True
    # An array slot is resent whole when any of its labeled rules failed.
    if slot.many:
        prefix=slot.identity.get('task','')+':'
        return any(item.startswith(prefix) for item in only)
    return False


def decision_slots(e,only=None):
    tasks=e['tasks']
    slots=[]
    def add(task_key,repair_key,props,identity=None,many=False):
        identity=identity or {'task':task_key}
        value=array(obj(**props)) if many else obj(**props)
        slots.append(Slot(task_key,value,identity,repair_key,many))
    policies=['divisible']
    if 'check:reservation' in tasks:
        policies+=['fixed_historical','fixed_projection','mixed_projection']
    add('review','review',dict(policy=enum(*policies)))
    for key in sorted(k for k,v in tasks.items() if v=='delivery'):
        stream=e['streams'][key.split(':',1)[1]]
        props=dict(suitable=BOOL,audience=BOOL)
        if e['visual_approval']:props['approved']=MAYBE
        if len(stream['definitions'])>1:props['use']=array(enum(*sorted(stream['definitions'])))
        if len(stream['secondary_days'])>1:
            props['secondary_days']={'type':'integer','enum':sorted(stream['secondary_days'])}
        if e['minimum_options']:props['minimum']={'anyOf':[enum(*e['minimum_options']),{'type':'null'}]}
        add(key,key,props)
    for key in sorted(k for k,v in tasks.items() if v=='comparison'):
        cid=key.split(':',1)[1]
        states=evidence_states(_design_text(e,cid))
        props=dict(assignment=enum('randomized','observational','unresolved'),varied=array(TEXT),held_fixed=array(TEXT),
                   population_comparable=MAYBE,metric_comparable=MAYBE,window_comparable=MAYBE,
                   overlap=enum(states['overlap']),verification_open=enum(states['verification_open']))
        support=booking_support(e,cid)
        if support:
            props['booking_basis']=obj(**{batch:enum(*bases) for batch,bases in sorted(support.items())})
        add(key,key,props)
    for key in sorted(k for k,v in tasks.items() if v=='pool'):
        add(key,key,dict(method=enum(*pool_methods(e,key))))
    for key in sorted(k for k,v in tasks.items() if v=='reference'):
        add(key,key,dict(goal_matches=MAYBE,audience_matches=MAYBE,window_matches=MAYBE))
    if 'economics' in tasks:
        add('contribution','economics',dict(ad=OPTION,unit_contribution=operand_schema(e,'unit_contribution'),
            incentive=operand_schema(e,'incentive',nullable=True),incentive_already_included=BOOL),
            identity={'task':'contribution'},many=True)
    if 'check:shared' in tasks:
        add('shared','check:shared',dict(label=TEXT,group_id=TEXT,ad_ids=array(TEXT),cap_usd=operand_schema(e,'cap_usd'),effective_on=TEXT,reported_on=TEXT),
            identity={'task':'shared'},many=True)
    if 'check:creative' in tasks:
        ads=sorted({d['ad_id'] for d in e['inventory']['deliveries'].values() if d['eligible']})
        for ad in ads:
            add('creative:'+ad,'creative:'+ad,dict(render=enum('full_image_locked','top_fraction_crop'),
                retained_pct=operand_schema(e,'retained_pct',nullable=True),original_conforms=MAYBE),
                identity={'task':'creative','ad':ad})
    if 'check:bounded' in tasks:
        add('bounded','check:bounded',dict(batch=TEXT,failures=operand_schema(e,'failures'),unresolved=operand_schema(e,'unresolved')),
            identity={'task':'bounded'},many=True)
    if 'check:reservation' in tasks:
        add('reservation','check:reservation',dict(label=TEXT,exclusive_tags=array(TEXT),projection=enum('historical_floor','signed_fixed_counts'),
            package_price_usd=operand_schema(e,'package_price_usd',nullable=True),
            components=array(obj(group=TEXT,price_usd=operand_schema(e,'price_usd'),outcomes=operand_schema(e,'outcomes',nullable=True),
                                 secondary_numerator=operand_schema(e,'secondary_numerator',nullable=True),
                                 secondary_denominator=operand_schema(e,'secondary_denominator',nullable=True)))),
            identity={'task':'reservation'},many=True)
    if 'check:market_rate' in tasks:
        add('rate_rule','rate_rule',dict(label=TEXT,per_scope=BOOL,limit_pct=operand_schema(e,'limit_pct'),operator=enum('<=','>=')),
            identity={'task':'rate_rule'},many=True)
    if 'check:test' in tasks:
        add('test','check:test',dict(arms=array(obj(arm_id=TEXT,media_price_usd=operand_schema(e,'media_price_usd',nullable=True),pricing_basis=OPTION,
            required_sample=operand_schema(e,'required_sample',nullable=True),available_sample=operand_schema(e,'available_sample',nullable=True),
            sample_unit=OPTION,daily_throughput=operand_schema(e,'daily_throughput',nullable=True))),
            fees={'anyOf':[{'type':'null'},array(obj(fee_id=TEXT,amount_usd=operand_schema(e,'amount_usd'),charge_basis=TEXT,applies_to=array(TEXT)))]},
            price_schedule_complete=BOOL,throughput_mode=OPTION,shared_daily_throughput=operand_schema(e,'shared_daily_throughput',nullable=True),
            start_date=OPTION,review_days=operand_schema(e,'review_days',nullable=True),result_deadline=OPTION),identity={'task':'test'})
    chosen=[s for s in slots if _included(s,only)]
    names=[s.wire_name for s in chosen]
    if len(names)!=len(set(names)):raise DataError('Decision key collision')
    return chosen


def schema(e,only=None):
    slots=decision_slots(e,only)
    properties={s.wire_name:s.value_schema for s in slots}
    decisions=dict(type='object',properties=properties,required=list(properties),additionalProperties=False)
    root=obj(decisions=decisions,issues=array(obj(task=TEXT,state=enum('unresolved','conflicting'),reason=TEXT)))
    assert_provider_subset(root)
    return root
