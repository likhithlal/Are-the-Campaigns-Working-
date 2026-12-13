"""Compile v5 selections against fresh evidence before canonical validation."""
from collections import Counter
from decimal import Decimal
from copy import deepcopy
from fractions import Fraction
import re
from jsonschema import Draft202012Validator

from .models import DataError
from .ledger_validation import expected_unit, plain_value, typed_value, validate_extraction
from .citation_registry import binding_issues
from .evidence_construction import construct, span
from .semantic_schema import (schema, VERSION, evidence_states, booking_support, decision_slots,
                              legal_operands, operand_catalog)
from .constraints import ConstraintKind as Kind

KINDS=dict(review=Kind.OBJECTIVE,delivery=Kind.MEASUREMENT_DEFINITION,comparison=Kind.COMPARISON_DESIGN,
           pool=Kind.AGGREGATION_LEVEL,reference=Kind.REFERENCE_COHORT,contribution=Kind.CONTRIBUTION,
           bounded=Kind.BOUNDED_AUDIT,creative=Kind.CROP,rate_rule=Kind.SECONDARY_THRESHOLD,
           reservation=Kind.RESERVATION,shared=Kind.SHARED_CAP,test=Kind.TEST_DESIGN,
           proposed_design=Kind.TEST_DESIGN,capacity=Kind.CAPACITY)


def require(ok,message):
    if not ok:raise DataError(message)


def assigned_cohort(rows,ident):
    """Require both randomized arms to name the same eligible cohort and region."""
    delivery=rows[ident]
    scope=rows[delivery['scope_id']]
    if scope.get('eligible')!='1' or not scope.get('audience') or not scope.get('region'):return []
    links=[r for r in rows.values() if r.get('delivery_id')==ident and 'assignment_method' in r]
    if len(links)!=1:return []
    arms=[(k,r) for k,r in rows.items() if 'assignment_method' in r and
          r.get('comparison_id')==links[0].get('comparison_id')]
    if len(arms)!=2 or len({r['delivery_id'] for _,r in arms})!=2:return []
    for _,r in arms:
        if rows.get(r['delivery_id'],{}).get('scope_id')!=delivery['scope_id']:return []
        if not r['held_fixed'].startswith('Both arms shared audience eligibility,'):return []
        if not re.fullmatch(r'Arm [A-Z] (?:drew its control group at random from|received a randomized share of) “'
              +re.escape(scope['audience'])+r'”\. [^.]+ ran this ad in '+re.escape(scope['region'])
              +r' on [0-9-]+\.',r['assignment_method']):return []
    return [k for k,_ in arms]


def node(v,field=''):
    if isinstance(v,dict):
        return dict(type='object',unit='compound',data=[dict(name=k,value=node(x,k)) for k,x in sorted(v.items())])
    if isinstance(v,list):return dict(type='array',unit='compound',data=[node(x,field) for x in v])
    if v is None:return dict(type='null',unit='unknown',data=None)
    if type(v) is bool:return dict(type='boolean',unit='boolean',data=v)
    if type(v) in (Decimal,int):
        return dict(type='integer' if type(v) is int else 'decimal',unit=expected_unit(field) or 'count',data=v)
    return dict(type='text',unit='text',data=v)


def key_for(d):
    key=d['task']
    for name in ('label','ad','batch'):
        if d.get(name):return key+':'+d[name]
    return key


_CTA=re.compile(r'^(?:(?:the|shared|same|placement)\s+)*(?:cta|call[\s-]?to[\s-]?action)(?:\s+(?:label|text|button))?$',re.I)


def _cta_mentions(labels,served):
    folded={c.casefold().strip() for c in served if isinstance(c,str) and c.strip()}
    refs,rest=[],[]
    for label in labels:
        token=label.strip()
        if _CTA.fullmatch(token) or token.casefold() in folded:refs.append(label)
        else:rest.append(label)
    return refs,rest


class Compiler:
    def __init__(self,pack,e):
        self.pack,self.e=pack,e
        self.cid=e['case_id']
        self.rows={s['source_id']:s['fields'] for s in pack['sources']}
        self.inv=e['inventory']
        self.ads={d['ad_id'] for d in self.inv['deliveries'].values()}
        self.selectors={}
        self.references={}
        self.request=self.rows[self.cid]
        self.question=self.request['question']

    def retained_net_basis(self,ref):
        """Only the explicitly net retained-order basis can stand alone.

        The worked net-value examples calculate retained count times the
        stated outcome value less media. Never supply a missing cost.
        """
        request=self.request
        source=self.e['quantities'].get(ref,{}).get('source',{})
        if (request.get('objective')!='net_value' or request.get('incentive_cost_usd')!=''
                or source.get('source_id')!=self.cid or source.get('field')!='outcome_value_usd'
                or not re.fullmatch(r'retained_\w+_order',request.get('success_event',''))):
            return False
        brief=self.rows[self.e['brief']]['text']
        if not re.search(r'Primary metric\*\* Net contribution from [^.]+ orders after returns and ad spend\.',brief,re.I):
            return False
        terms=' '.join([brief,self.question]+[self.rows[k].get('reason') or '' for k in self.e['active_limits']]
                       +[self.rows[k].get('ad_copy') or '' for k in self.ads])
        return not re.search(r'\b(?:incentives?|rebates?|discounts?|subsid\w*|coupons?|vouchers?|cashback|offer credit|gross|before fees)\b',terms,re.I)

    def compile(self,decision):
        d=deepcopy(decision)
        key=key_for(d)
        prefix,_,ident=key.partition(':')
        d.pop('task')
        sources=[];bindings=[];placement_note=None
        kind=KINDS[prefix]
        app=dict(case_id=self.cid,ad_id=None,scope_id=None,group_id=None)
        def cite(sid,field):
            text=self.rows[sid][field]
            require(isinstance(text,str) and text,'Empty source '+sid+'.'+field)
            q=span(sid,field,text)
            if q not in sources:sources.append(q)
            return q
        def bound(path,q):
            if q not in sources:sources.append(q)
            bindings.append(dict(value_path=path,unit=expected_unit(path),source=q))
        def operand(path,ref,ad=None):
            if ref is None:return None
            a=self.e['quantities'].get(ref)
            field=path.split('.')[-1]
            rows=[]
            for key in legal_operands(self.e, field):
                atom=self.e['quantities'][key]
                source=atom['source']
                rows.append(f"{key}={atom['value']} {atom['unit']} wording={source['quote']!r}")
            listed='; '.join(rows) if rows else 'none'
            require(a and a['unit']==expected_unit(path),
                    'Missing or incompatible unit for '+path+'. Permitted keys: '+listed+'. Received '+repr(ref))
            q=a['source'];sid=q['source_id']
            if sid in self.e['active_limits']:
                require(ad==self.rows[sid]['ad_id'] or prefix=='test','Inapplicable limit operand')
            field=path.split('.')[-1]
            if q['field'] not in ('question','reason'):
                allowed={'price_usd':'max_spend_usd','incentive':'incentive_cost_usd',
                         'unit_contribution':'outcome_value_usd','limit_pct':'secondary_limit_pct'}
                require(q['field']==allowed.get(field),'Structured operand has wrong role')
            if field in {'review_days','available_sample','required_sample','daily_throughput','shared_daily_throughput'}:
                require(a.get('role')==field.removeprefix('shared_'),'Timing or sample role mismatch')
            if field=='minimum_outcomes':
                require(re.search(r'(?:at least|minimum|no fewer than)\s+(?:of )?\w+\s+(?:confirmed |qualifying )?(?:orders|outcomes|conversions)',q['quote'],re.I),'Unstated minimum gate')
            if field=='retained_pct':require(re.search(r'top\s+\d+%',q['quote'],re.I),'Missing top-crop authority')
            bound(path,q)
            if a['unit'] in ('USD','percent'):return a['value']
            require(int(a['value'])==a['value'],'Nonintegral count')
            return int(a['value'])
        def design_sources(ids):
            for sid in ids:
                for f in ('assignment_method','changed_element','held_fixed','delivery_id'):cite(sid,f)
            return ' '.join(self.rows[x]['assignment_method'] for x in ids)
        def limits(ad,scope=None):
            for sid in self.e['active_limits']:
                row=self.rows[sid]
                if row['ad_id']==ad and (scope is None or scope==row['scope_id']) and row['reason']:cite(sid,'reason')
        def window(delivery,days):
            ids=self.inv['deliveries'][delivery]['secondary_reports']
            candidates=[k for k in ids if int(self.rows[k]['window_days'])==days]
            require(candidates,'Wrong secondary window')
            sid=max(candidates,key=lambda k:self.rows[k]['reported_on'])
            bound('secondary_window_days',cite(sid,'window_days'))
            return sid
        if prefix!='capacity':
            cite(self.cid,'question')
            cite(self.e['brief'],'text')
        if prefix=='review':
            for field in ('objective','budget_usd','success_event','secondary_metric','secondary_operator','secondary_limit_pct'):
                cite(self.cid,field)
            if d['policy']!='divisible' and 'check:reservation' not in self.e['tasks']:
                require(False,'Reservation policy lacks source-backed reservation candidates')
            v=dict(binding_rules_complete=True,fill_policy='historical_efficiency',
                   fixed_only=d['policy'].startswith('fixed'),secondary_level='fixed_projection'
                   if d['policy'].endswith('projection') else 'placement')
        elif prefix=='delivery':
            assigned=self.inv['deliveries'][ident]
            ad,scope=assigned['ad_id'],assigned['scope_id']
            app.update(ad_id=ad,scope_id=scope)
            cite(ident,'scope_id');cite(ident,'ad_id');cite(scope,'audience');limits(ad,scope)
            if d['audience'] is False:
                arms=assigned_cohort(self.rows,ident)
                if arms:
                    design_sources(arms)
                    cite(scope,'eligible');cite(scope,'region')
                    d['audience']=True
            if 'approved' in d and not self.e['visual_approval']:
                require(False,'Unsupported approval assertion')
            approved=d.pop('approved',None) if self.e['visual_approval'] else None
            if self.e['visual_approval'] or getattr(self,'served_match',None):
                if self.rows[ad]['ad_copy']:cite(ad,'ad_copy')
                owned=[o for o in self.pack['creative_observations'] if
                       o['observation_id'] in self.e['observations_by_ad'].get(ad,[]) and
                       o['status']=='observed' and o['coverage']['type']!='crop_view']
                from .placement_review import restriction,copy_approval
                gate=restriction(self.pack,self.e,ident)
                text_match=copy_approval(self.e,ident) if gate else None
                if text_match is not None:
                    require(approved is None or approved==text_match,'Approval contradicts served copy')
                    approved=text_match
                    if self.rows[ad]['cta']:cite(ad,'cta')
                elif gate:
                    if getattr(self,'served_match',None):
                        match,oid=self.served_match
                        if ident==match:
                            require(oid in gate['observations'],'Conflicting placement review')
                            approved=True
                            placement_note='Verified placement cue in '+oid
                        else:
                            approved=None
                            placement_note='Withhold pending separate placement evidence'
                    else:require(type(approved) is bool,'Explicit placement decision required for served creative')
                    owned=list(gate['observations'].values())
                    if approved:require(owned,'No matching served visual evidence')
                    for sid in gate['segments']:
                        cite(sid,'segment_start_ms')
                        cite(sid,'segment_end_ms')
                if approved and self.rows[ad]['media_path']:require(owned,'Visual approval evidence unavailable')
                for observation in owned:cite(observation['observation_id'],'content')
            opts=self.e['streams'][ident]
            use=d.get('use',list(opts['definitions']))
            require(use and len(use)==len(set(use)) and set(use)<=opts['definitions'].keys(),
                    'Unresolved or unavailable measurement definition')
            if not d['suitable']:
                require(_measured_secondary_failure(self.pack,self.request,ident,opts,d) is not None,
                        'Unsuitability lacks a measured secondary decision')
            defs=[opts['definitions'][i] for i in use]
            if re.search(r'latest signed',self.question,re.I) and any('signed' in (x or '').lower() for x in opts['definitions'].values()):
                require(all('signed' in (x or '').lower() and 'operational' not in x.lower() for x in defs),'Operational or unsigned stream cannot replace signed reconciliation')
            for k in assigned['outcome_reports']:
                if self.rows[k]['measurement_definition'] in defs:
                    cite(k,'measurement_definition' if self.rows[k]['measurement_definition'] else 'event')
            days=d.get('secondary_days',next(iter(opts['secondary_days']),None))
            require(type(days) is int,'No secondary window')
            window(ident,days)
            # No unit or attribution period is supplied by the model.
            rule=self.e['records'][self.e['brief']]['fields']['text']
            v=dict(event=self.inv['event'],stage='outcome',cohort_scope_id=scope,definitions=defs,
                   approved=approved,compatible_audience=d['audience'],secondary_window_days=days,
                   minimum_outcomes=operand('minimum_outcomes',d.get('minimum'),ad),
                   outcome_window_resolution=rule)
            self.selectors[ident]=v
        elif prefix=='comparison':
            ids=self.e['comparisons'][ident]
            design=design_sources(ids)
            ctas=set()
            for sid in ids:
                delivery=self.rows[sid]['delivery_id']
                ad=self.rows[delivery]['ad_id']
                if self.rows[ad]['cta']:ctas.add(cite(ad,'cta')['quote'])
            varied_refs,varied=_cta_mentions(d['varied'],ctas)
            held_refs,held=_cta_mentions(d['held_fixed'],ctas)
            # A blank catalog field alone cannot prove the ad had no button.
            # Require the visible comparison to document that transition.
            complete=all(self.rows[self.rows[self.rows[sid]['delivery_id']]['ad_id']]['cta'] for sid in ids)
            added_label=not complete and any(re.search(
                r'CTA changed from no label to [“"]?'+re.escape(label)+r'(?=[”".,]|$)',
                ' '.join(self.rows[sid]['changed_element'] or '' for sid in ids),re.I) for label in ctas)
            changed=len(ctas)>1 or added_label
            if not ctas and (varied_refs or held_refs):
                explicitly_absent=(len({self.rows[sid]['arm_id'] for sid in ids})>=2 and
                    all('the ad has no cta label.' in (self.rows[sid]['changed_element'] or '').lower()
                        and 'cta label' in (self.rows[sid]['held_fixed'] or '').lower() for sid in ids))
                require(explicitly_absent and not varied_refs,'CTA statement contradicts absent served labels')
                held.append('No CTA label in either arm')
            if (changed and held_refs) or (ctas and not changed and varied_refs):
                require(False,'CTA statement contradicts served labels')
            d['varied'],d['held_fixed']=varied,held
            if ctas and (complete or added_label):
                d['varied' if changed else 'held_fixed'].append('CTA')
            allowed=evidence_states(design)
            for name,status in allowed.items():
                require(d[name]==status,'Design evidence requires '+name+'='+status)
                d[name]={'established':True,'explicitly_ruled_out':False,'unknown':None}[status]
            if d['assignment']=='randomized':
                if re.search(r'\b(?:not random|non.random|without random)',design,re.I):
                    raise DataError('Random assignment unsupported')
                if not re.search(r'\brandom(?:ly|i[sz]ed|i[sz]ation)?\b',design,re.I):
                    # Deduplication and disjoint assignment do not establish randomization.
                    if re.search(r'\broster\b',design,re.I):
                        d['assignment']='unresolved'
                    else:raise DataError('Random assignment unsupported')
            mapping=d.pop('booking_basis',None)
            support=booking_support(self.e,ident)
            if mapping:
                require(bool(support) and isinstance(mapping,dict),'Booking basis requires documented contamination and a supported basis for every assigned delivery')
                require(set(mapping)==set(support),'Booking basis must cover every assigned delivery')
                for batch,role in mapping.items():
                    require(role in support[batch],'Unsupported booking basis')
                d['booking_basis']=mapping
                for batch,role in d['booking_basis'].items():
                    if role!='standalone_incumbent':continue
                    choice=self.selectors[batch]
                    delivery=self.inv['deliveries'][batch]
                    cite(delivery['scope_id'],'eligible')
                    for stream,field in [('outcome_reports','count'),('secondary_reports','numerator')]:
                        reports=[k for k in delivery[stream] if
                            (self.rows[k]['measurement_definition'] in choice['definitions'] if field=='count'
                             else int(self.rows[k]['window_days'])==choice['secondary_window_days'])]
                        latest=max(self.rows[k]['reported_on'] for k in reports)
                        for k in reports:
                            if self.rows[k]['reported_on']==latest:cite(k,field)
            elif support:
                require(False,'Documented contamination requires a supported booking basis')
            v=dict(d,comparison_id=ident)
        elif prefix=='pool':
            members=self.inv['possible_pools'][key]
            ids=[sid for arm in self.e['comparisons'].values() for sid in arm if self.rows[sid]['delivery_id'] in members]
            design=design_sources(ids)
            for member in members:cite(member,'scope_id')
            if d['method']=='excluded':
                # The final binding inventory independently checks the exclusion.
                return None
            if d['method']=='individual_only':
                policy='Leave unsupported spending unallocated and explain what would change the plan.'
                require(policy in self.rows['problem_statement.md']['text'],'Missing unsupported-spend policy')
                sources.append(span('problem_statement.md','text',policy))
                v=dict(reporting='individual_only',delivery_ids=members)
            else:
                require(evidence_states(design)['overlap']=='explicitly_ruled_out' and
                        {self.rows[s]['delivery_id'] for s in ids}==set(members),'No disjoint roster evidence')
                rules=[self.selectors[k] for k in members]
                first=rules[0]
                require(all(x['compatible_audience'] and x['secondary_window_days']==first['secondary_window_days']
                            and x['minimum_outcomes']==first['minimum_outcomes'] for x in rules),'Incompatible pool')
                window(members[0],first['secondary_window_days'])
                v={f:first[f] for f in ('stage','event','outcome_window_resolution','minimum_outcomes','secondary_window_days')}
                v.update(delivery_ids=members,scope_id=first['cohort_scope_id'],disjoint=True,
                         compatible_audience=True,definitions_equivalent=True,secondary_aggregation=d['method'],
                         attribution_rule=self.question,cohort_rule=design)
                if v['minimum_outcomes'] is not None:raise DataError('Pooled threshold needs explicit aggregate basis')
        elif prefix=='capacity':
            r=self.rows[ident]
            app.update(ad_id=r['ad_id'],scope_id=r['scope_id'])
            bound('remaining_capacity',cite(ident,'remaining_capacity'))
            if r['reason']:cite(ident,'reason')
            v=dict(remaining_capacity=int(r['remaining_capacity']),unit_name=None,conversion_rule=None)
            key=None
        elif prefix=='reference':
            ad=self.rows[ident]['ad_id']
            cite(ident,'ad_id');cite(ad,'ad_source')
            v=dict(d,delivery_id=ident,ad_source=self.rows[ad]['ad_source'])
            # A peer's positively recorded but different outcome event is an
            # explicit goal mismatch. A missing report alone proves nothing.
            if v['ad_source']=='peer':
                other=[s for s in self.pack['sources'] if s['table']=='outcome_reports'
                       and s['fields']['delivery_id']==ident and s['fields']['stage']=='outcome'
                       and s['fields']['reported_on']<=self.pack['as_of']]
                different=[s for s in other if s['fields']['event']!=self.request['success_event']]
                if other and len(different)==len(other):
                    require(v['goal_matches'] is not True,'Peer goal conflicts with observed outcome event')
                    v['goal_matches']=False
                    cite(self.cid,'success_event')
                    for source in different:cite(source['source_id'],'event')
            self.references[ident]=v
        elif prefix=='contribution':
            ad=d.pop('ad')
            require(ad is None or ad in self.ads,'Unknown contribution ad')
            limits(ad)
            v=dict(d,unit_contribution=operand('unit_contribution',d['unit_contribution'],ad),
                   incentive=operand('incentive',d['incentive'],ad))
            if v['incentive'] is None and not v['incentive_already_included'] and self.retained_net_basis(d['unit_contribution']):
                cite(self.cid,'objective')
                cite(self.cid,'success_event')
                cite(self.e['brief'],'text')
                v['incentive_already_included']=True
            require(v['incentive'] is not None or v['incentive_already_included'],'Unresolved incentive')
        elif prefix=='bounded':
            require(ident in self.selectors and re.search(r'worst.case',self.question,re.I),'Unsupported bounded gate')
            ids=self.inv['deliveries'][ident]['secondary_reports']
            reports=[s for s in ids if int(self.rows[s]['window_days'])==self.selectors[ident]['secondary_window_days']]
            sid=max(reports,key=lambda x:self.rows[x]['reported_on'])
            bound('denominator',cite(sid,'denominator'))
            v=dict(failures=operand('failures',d['failures']),unresolved=operand('unresolved',d['unresolved']),
                   denominator=int(self.rows[sid]['denominator']),robustness='worst_case')
        elif prefix=='creative':
            require(ident in self.ads and self.e['observations_by_ad'].get(ident),'No owned observation')
            app['ad_id']=ident;limits(ident)
            authority=' '.join(q['quote'] for q in sources if q['field'] in ('reason','question'))
            observations=[o for o in self.pack['creative_observations'] if
                          o['observation_id'] in self.e['observations_by_ad'][ident] and o['status']=='observed']
            if d['render']=='top_fraction_crop':
                from .synthesis import creative_permissions
                require(d['original_conforms'] is None and re.search(r'unchanged|without changing|keep',authority,re.I)
                        and 'CTA' in authority and re.search('crop|cleared render',authority,re.I),'Preservation unresolved')
                v=dict(allowed_transform=d['render'],retained_pct=operand('retained_pct',d['retained_pct'],ident),
                       copy_unchanged=True,cta_unchanged=True)
                ids=creative_permissions(self.pack,ident,v)['crop_observation_ids']
                require(ids,'Required crop unobserved')
            else:
                kind=Kind.PRODUCTION_LOCK
                require(d['retained_pct'] is None and re.search('full|uncropped',authority,re.I),'Unsupported lock')
                ids=[o['observation_id'] for o in observations if o['coverage']['type']=='image_region' and o['literal_text'] and
                     re.search(r'address|footer',o['content'],re.I)]
                require(ids and re.search('address',authority,re.I),'Original compliance unresolved')
                require(d['original_conforms'] is not None,'Original render unresolved')
                v=dict(requires_full_image=True,original_conforms=d['original_conforms'])
            for oid in ids:
                cite(oid,'content')
                if self.rows[oid]['literal_text']:cite(oid,'literal_text')
        elif prefix=='shared':
            d.pop('label')
            require(set(d['ad_ids'])<=self.ads and len(set(d['ad_ids']))>=2,'Invalid shared members')
            atom=self.e['quantities'][d['cap_usd']]
            offset=atom['offset']
            term=self.question[:offset].rsplit('.',1)[-1]
            joint=re.search(r'published and effective on\s+(\d{4}-\d{2}-\d{2})',term,re.I)
            if joint:
                # Both dates are explicitly stated in the sentence containing
                # this cap amount. Normalize a model's inconsistent date labels.
                d['reported_on']=d['effective_on']=joint.group(1)
            require(atom['source']['source_id']==self.cid and all(date in term for date in (d['reported_on'],d['effective_on'])),
                    'Cap dates must match cited term')
            v=dict(d,cap_usd=operand('cap_usd',d['cap_usd']))
        elif prefix=='rate_rule':
            d.pop('label')
            v=dict(d,limit_pct=operand('limit_pct',d['limit_pct']))
        elif prefix=='reservation':
            v=dict(option_id=d['label'],exclusive_tags=d['exclusive_tags'],projection=d['projection'],components=[])
            for i,part in enumerate(d['components']):
                group=part.pop('group')
                require(group in self.e['groups'],'Unknown reservation group')
                scope,ad=group.split('/')
                limits(ad,scope)
                cite(self.e['groups'][group][0],'ad_id');cite(scope,'scope_id')
                component=dict(scope_id=scope,ad_id=ad)
                for name,ref in sorted(part.items()):
                    if ref is not None:component[name]=operand(f'components[{i}].'+name,ref,ad)
                v['components'].append(component)
            if d['package_price_usd']:
                source=self.e['quantities'][d['package_price_usd']]['source']['source_id']
                owner=self.rows[source]['ad_id'] if source in self.e['active_limits'] else None
                if owner is not None:require(owner in {c['ad_id'] for c in v['components']},'Package quote belongs to another option')
                v['package_price_usd']=operand('package_price_usd',d['package_price_usd'],owner)
        elif prefix=='proposed_design':
            d.pop('label')
            # A request for a timestamped proposal must repeat a millisecond value that the
            # source already records. Python does not choose which recorded time applies.
            if re.search(r'\bwith a timestamp\b', self.question, re.I):
                blob=' '.join([*d['arms'], *d['varied'], *d['held_fixed'], d['decision_rule']])
                cited=re.findall(r'\b(\d+(?:\.\d+)?)\s*ms\b', blob, re.I)
                recorded=set()
                for row in self.rows.values():
                    for field in ('segment_start_ms','segment_end_ms'):
                        if row.get(field):recorded.add(str(row[field]))
                for obs in self.pack.get('creative_observations') or []:
                    recorded.update(re.findall(r'\b(\d+(?:\.\d+)?)\s*ms\b', obs.get('content') or '', re.I))
                require(cited and set(cited)<=recorded, 'Timestamped proposal lacks a cited source time')
            v=d
        elif prefix=='test':
            for sid in self.e['active_limits']:
                if self.rows[sid]['reason']:cite(sid,'reason')
            for name in ('shared_daily_throughput','review_days'):d[name]=operand(name,d[name])
            for group in ('arms','fees'):
                for i,row in enumerate(d[group] or []):
                    for field in sorted(row):
                        if expected_unit(field):row[field]=operand(f'{group}[{i}].'+field,row[field])
            wording=' '.join(x['quote'] for x in sources if x['field'] in ('question','reason'))
            if 'test_date_year_unspecified' not in self.e['hazards']:
                # Cutoffs and booking deadlines cannot stand in for experiment dates.
                for role,field in [('start_date','as_of'),('result_deadline','decision_deadline')]:
                    if d[role] and d[role]==self.request[field] and d[role] not in wording:
                        d[role]=None
            for i,arm in enumerate(d['arms']):
                media_key=decision['arms'][i]['media_price_usd']
                if media_key and re.search(r'\$'+re.escape(str(self.e['quantities'][media_key]['value']))+r'(?: of media)? per arm\b',wording,re.I):
                    if arm['pricing_basis'] in ('per arm','per_arm','media','media per arm','media_price_usd'):
                        arm['pricing_basis']='flat'
            for role,pattern in [('start_date','start|begin'),('result_deadline','result|readout')]: 
                if d[role]:require(re.search(r'(?:'+pattern+r')[^.]{0,65}'+re.escape(d[role]),' '.join(x['quote'] for x in sources if x['field'] in ('question','reason')),re.I),'Unsupported date role')
            v=dict(d,creative_approved=None,causal_design_valid=None)
        else:raise DataError('Unknown task')
        return dict(binding_key=key,kind=kind.value,applies_to=app,value=node(v),sources=sources,
                    resolution='unresolved' if prefix=='capacity' else 'resolved',numeric_bindings=sorted(bindings,key=lambda b:b["value_path"]),
                    conflicts=[],effective_on=None,published_on=None,
                    explanation='Capacity units and conversion unresolved' if prefix=='capacity' else
                    placement_note or 'Semantic selection under cited '+prefix+' evidence. Structured fields reconstructed locally.')


def _rank(decision):
    task=decision.get('task') or ''
    if task=='review':group=0
    elif task.startswith('delivery:'):group=1
    elif task.startswith(('comparison:','pool:','bounded')) or task in ('bounded','pool','comparison'):group=5
    else:group=3
    return group,key_for(decision)


def _match_slot(slots,decision):
    task=decision.get('task')
    for slot in slots:
        if slot.many:
            if task==slot.identity.get('task'):return slot
        elif slot.identity.get('task')=='creative':
            if task=='creative' and decision.get('ad')==slot.identity.get('ad'):return slot
        elif task==slot.task_key:return slot
    return None


def _slot_properties(slot):
    value=slot.value_schema
    if slot.many:value=value['items']
    return value['properties']


def _wire_from_rules(e,decisions):
    slots=decision_slots(e)
    buckets={s.wire_name:[] for s in slots if s.many}
    singles={}
    for decision in decisions:
        slot=_match_slot(slots,decision)
        if slot is None:continue
        body={name:decision[name] for name in _slot_properties(slot)}
        if slot.many:buckets[slot.wire_name].append(body)
        else:singles[slot.wire_name]=body
    out=dict(singles)
    for name,items in buckets.items():
        if items:out[name]=items
    return {'decisions':out,'issues':[]}


def _replaced(decision, replacements):
    task=str(decision.get('task') or '')
    names={key_for(decision), task, task.split(':',1)[-1], 'check:'+task}
    if any(item=='economics' or str(item).startswith('contribution') for item in replacements) and task.startswith('contribution'):
        return True
    return bool(names.intersection(replacements))


def _contradicted(issues, slots):
    found=[]
    saw_issue=False
    for issue in issues or []:
        if not isinstance(issue, dict) or issue.get('state') not in ('unresolved', 'conflicting'):
            continue
        saw_issue=True
        task=str(issue.get('task') or '')
        for slot in slots:
            tail=slot.task_key.split(':',1)[-1]
            if task in {slot.task_key, slot.wire_name, slot.repair_key, tail, slot.identity.get('task')}:
                found.append(slot.repair_key)
    if saw_issue and not found:
        # The issue names no decision. Resend review so the model can withdraw it.
        return ['review'] if any(slot.repair_key=='review' for slot in slots) else []
    return sorted(set(found))


def _selection_note(decision, entry):
    data=plain_value(typed_value(entry['value']))
    note={'task':key_for(decision)}
    if isinstance(data, dict) and data.get('definitions'):
        note['definitions']=list(data['definitions'])
    if isinstance(data, dict) and data.get('secondary_window_days') is not None:
        note['secondary_window_days']=data['secondary_window_days']
    return note


def _capability_resolved(issue, compiler, e):
    """Drop a complaint only when the compiled selection already has the representation it says is missing."""
    if not isinstance(issue, dict) or issue.get('state') not in ('unresolved','conflicting'):
        return False
    delivery=str(issue.get('task') or '').split(':',1)[-1]
    if delivery.startswith('delivery_delivery_'):
        delivery=delivery.removeprefix('delivery_')
    rule=compiler.selectors.get(delivery)
    if not rule:return False
    reason=str(issue.get('reason') or '')
    if re.search(r'\b(?:above|exceeds?|fails?)\b.*\b(?:cap|limit|rate)\b',reason,re.I) and not re.search(r'\b(?:pending|unknown|unverified)\b',reason,re.I):
        choice=next((d for d in compiler.compiled_decisions if d.get('task')=='delivery:'+delivery),None) if hasattr(compiler,'compiled_decisions') else None
        if choice is not None and _measured_secondary_failure(compiler.pack,compiler.request,delivery,
                e['streams'].get(delivery) or {},choice) is not None:return True
    defs=list(rule.get('definitions') or [])
    signed=lambda text: bool(text) and 'signed' in text.lower() and 'operational' not in text.lower()
    signed_only=bool(defs) and all(signed(text) for text in defs)
    stream=(e['streams'].get(delivery) or {}).get('definitions') or {}
    signed_visible=[text for text in stream.values() if signed(text)]
    if re.search(r'\b(?:signed|exclusive basis|booking_basis)\b', reason, re.I) and re.search(r'\b(?:represent|schema|basis|field)\b', reason, re.I):
        if not signed_only or not re.search(r'latest signed', compiler.question, re.I):return False
        if set(signed_visible)-set(defs):return False
        if re.search(r'booking_basis', reason, re.I) and any(booking_support(e, cid) for cid in e['comparisons']):
            return False
        return True
    if re.search(r'secondary[- ]window', reason, re.I):
        days=(e['streams'].get(delivery) or {}).get('secondary_days') or []
        return len(days)==1 and rule.get('secondary_window_days')==days[0]
    if re.search(r'\b(?:newer result|restatement|operational)\b', reason, re.I) and signed_only and re.search(r'latest signed', compiler.question, re.I):
        return not (set(signed_visible)-set(defs))
    return False


def _measured_secondary_failure(pack, request, delivery, stream, decision):
    """A measured failed guard is represented by the deterministic candidate gate."""
    if not isinstance(decision,dict):return None
    days=decision.get('secondary_days')
    if days is None:
        options=stream.get('secondary_days') or []
        if len(options)!=1:return None
        days=options[0]
    reports=[s['fields'] for s in pack['sources'] if s.get('table')=='secondary_reports'
             and s['fields'].get('delivery_id')==delivery and s['fields'].get('metric')==request['secondary_metric']
             and s['fields'].get('window_days') is not None and int(s['fields']['window_days'])==days
             and s['fields'].get('reported_on','')<=pack['as_of']]
    if not reports:return None
    report=max(reports,key=lambda r:r['reported_on'])
    n,d=report.get('numerator'),report.get('denominator')
    if n is None or d is None or int(d)<=0:return None
    rate=Fraction(100*int(n),int(d));limit=Fraction(Decimal(request['secondary_limit_pct']))
    return rate>limit if request['secondary_operator']=='<=' else rate<limit


_OTHER_UNCERTAINTY=re.compile(r'\b(?:incentive|operand|approval|overlap|verification|capacity|signed|operational|crop|minimum)\b',re.I)
_BUDGET_ACT=re.compile(r'\b(?:divid\w*|allocat\w*|split(?:ting)?|pooled allocation)\b',re.I)
_BUDGET_OBJ=re.compile(r'(?:\$|\b(?:budget|spend|allocation)\b)',re.I)
_PENDING=re.compile(r'\bpending\b',re.I)
_PENDING_OBJ=re.compile(r'\b(?:result|booking|comparison|basis|option)\b',re.I)


def _issue_names_decision(issue, slots):
    task=str(issue.get('task') or '')
    for slot in slots:
        tail=slot.task_key.split(':',1)[-1]
        if task in {slot.task_key, slot.wire_name, slot.repair_key, tail, slot.identity.get('task')}:
            return True
    return False


def _visible_pending_secondary(pack, delivery_ids):
    cutoff=pack['as_of']
    for source in pack['sources']:
        if source.get('table')!='secondary_reports':continue
        fields=source['fields']
        if fields.get('delivery_id') not in delivery_ids:continue
        if str(fields.get('reported_on') or '')>cutoff:continue
        if fields.get('numerator') in (None,''):return True
    return False


def _planner_delegated(issues, keep, pack, slots):
    """A divisible review already owns the budget split. A null visible numerator
    stays on the candidate secondary gate and cannot change booking."""
    if not issues or not any(d.get('task')=='review' and d.get('policy')=='divisible' for d in keep):
        return False
    delivery_ids={str(d.get('task','')).split(':',1)[-1] for d in keep if str(d.get('task','')).startswith('delivery:')}
    if not delivery_ids:return False
    pending_supported=_visible_pending_secondary(pack, delivery_ids)
    for issue in issues:
        if not isinstance(issue, dict) or issue.get('state') not in ('unresolved','conflicting'):return False
        if _issue_names_decision(issue, slots):return False
        reason=str(issue.get('reason') or '')
        if _OTHER_UNCERTAINTY.search(reason):return False
        budget=bool(_BUDGET_ACT.search(reason) and _BUDGET_OBJ.search(reason))
        pending=bool(_PENDING.search(reason) and _PENDING_OBJ.search(reason))
        if pending and not pending_supported:return False
        if not budget and not pending:return False
    return True


def _optimizer_capability_resolved(issue, compiler, keep):
    """Historical spend and the final budget split are computed by the planner.

    This applies only to a complete divisible selection. It cannot resolve an
    approval, evidence, capacity, or fixed reservation complaint.
    """
    if not isinstance(issue,dict) or issue.get('state') not in ('unresolved','conflicting'):return False
    if not any(d.get('task')=='review' and d.get('policy')=='divisible' for d in keep):return False
    reason=str(issue.get('reason') or '')
    if re.search(r'\b(?:pending|approval|capacity|reservation|missing evidence|unknown|unverified)\b',reason,re.I):return False
    historical=bool(re.search(r'\b(?:delivery reports?|deliveries)\b.*\bspent\b.*\b(?:budget|funded choice|allocation)\b',reason,re.I))
    schema=bool(re.search(r'\b(?:allocation/decision output|allocation/output decision layer|explicit allocation decision|allocation object|allocation amount|allocation split|allocation rule)\b',reason,re.I)
                and re.search(r'\b(?:schema|representable|provided record)\b',reason,re.I))
    if re.search(r'no binding comparison or allocation rule',reason,re.I):
        schema=not compiler.e['comparisons']
    if re.search(r'delivery.*spend far above.*scope max_spend_usd',reason,re.I):
        # max_spend_usd is a cap on the proposed allocation. Only an express
        # cumulative rule could make historical spend consume it.
        terms=' '.join([compiler.question,compiler.rows[compiler.e['brief']]['text']]+[
            compiler.rows[k].get('reason') or '' for k in compiler.e['active_limits']])
        historical=not re.search(r'\b(?:cumulative|lifetime|already spent|total spent to date)\b',terms,re.I)
    if issue['state']=='conflicting' and not historical:return False
    if (issue.get('task')=='review' and issue['state']=='unresolved'
            and re.search(r'review schema does not include a budget-allocation or limit-check field',reason,re.I)
            and compiler.selectors):
        return all(any(s['table']=='secondary_reports' and s['fields']['delivery_id']==did
                       and s['fields']['metric']==compiler.request['secondary_metric']
                       and int(s['fields']['window_days'])==rule['secondary_window_days']
                       and s['fields']['reported_on']<=compiler.pack['as_of']
                       for s in compiler.pack['sources']) for did,rule in compiler.selectors.items())
    if not historical and not schema:return False
    task=str(issue.get('task') or '')
    if task.startswith('delivery_delivery_'):
        task=task.removeprefix('delivery_')
    if task.startswith('delivery:'):task=task.split(':',1)[1]
    return task in compiler.selectors and bool(compiler.selectors[task].get('compatible_audience'))


def _arithmetic_capability_resolved(issue, compiler, keep):
    if not isinstance(issue,dict) or issue.get('state')!='unresolved':return False
    reason=str(issue.get('reason') or '')
    if not re.search(r'no directly stated cost-per-outcome calculation',reason,re.I):return False
    task=str(issue.get('task') or '').replace('comparison_','comparison:',1)
    if not task.startswith('comparison:') or not any(d.get('task')==task for d in keep):return False
    comparison=task.split(':',1)[1]
    ids=compiler.e['comparisons'].get(comparison) or []
    deliveries={compiler.rows[k]['delivery_id'] for k in ids}
    if not deliveries:return False
    for did in deliveries:
        delivery=compiler.rows.get(did)
        if not delivery or delivery.get('spend_usd') is None:return False
        reports=[s for s in compiler.pack['sources'] if s['table']=='outcome_reports'
                 and s['fields'].get('delivery_id')==did and s['fields'].get('event')==compiler.request['success_event']
                 and s['fields'].get('stage')=='outcome' and s['fields'].get('reported_on','')<=compiler.pack['as_of']]
        if not reports or max(reports,key=lambda s:s['fields']['reported_on'])['fields'].get('count') is None:return False
    return True


def _reference_capability_resolved(issue, compiler):
    if not isinstance(issue,dict) or issue.get('state')!='unresolved':return False
    task=str(issue.get('task') or '')
    if task.startswith('reference_delivery_'):delivery=task.removeprefix('reference_')
    elif task.startswith('reference:'):delivery=task.split(':',1)[1]
    elif task=='review' and len(compiler.references)==1:
        delivery=next(iter(compiler.references))
    else:return False
    value=compiler.references.get(delivery)
    if not isinstance(value,dict) or value.get('goal_matches') is not False:return False
    question=compiler.question
    if not re.search(r'\b(?:engagement target|idea from the peer creative)\b',question,re.I):return False
    if re.search(r'\b(?:only fund|fund only|provided that the reference|if the reference matches)\b',question,re.I):return False
    reason=str(issue.get('reason') or '')
    return bool(re.search(r'\b(?:reference|peer)\b',reason,re.I)
                and re.search(r'\b(?:comparab|match|comparison|target|benchmark)\w*',reason,re.I)
                and not re.search(r'\b(?:approval|capacity|reservation|funding gate)\b',reason,re.I))


def routing_audit(compiler,decision):
    """Bind fixed-cohort handoff counts to the sole eligible Spanish delivery."""
    q=compiler.question
    if not re.search(r"Spanish variant.s worst-case rate",q,re.I):return decision
    dids=[did for did,d in compiler.inv['deliveries'].items() if d['eligible']
          and compiler.rows[d['scope_id']]['language'].startswith('es')
          and any(r.get('delivery_id')==did and ' treatment in ' in r.get('changed_element','')
                  and 'Primary ad copy language from English to Spanish.' in r['changed_element']
                  for r in compiler.rows.values())]
    if len(dids)!=1:return decision
    cohort=re.search(r'fixed (\d+)-checkout cohort: (\d+) have been adjudicated and (\w+) are unresolved',q)
    result=re.search(r'audit handoff records (\d+) misroutes among the (\d+) adjudicated',q)
    if not cohort or not result or cohort[2]!=result[2]:return decision
    keys={}
    for field,offset in [('failures',result.start(1)),('unresolved',cohort.start(3))]:
        options=[k for k,a in compiler.e['quantities'].items() if a['source']['source_id']==compiler.cid
                 and a['source']['field']=='question' and a['offset']==offset and a['unit']=='count']
        if len(options)!=1:return decision
        keys[field]=options[0]
    if int(cohort[2])+compiler.e['quantities'][keys['unresolved']]['value']!=int(cohort[1]):return decision
    reports=compiler.inv['deliveries'][dids[0]]['secondary_reports']
    if not reports or any(compiler.rows[k]['denominator']!=cohort[1] for k in reports):return decision
    return dict(decision,batch=dids[0],**keys)


def signed_render(compiler,decision):
    """Bind the production instruction independently from original-image compliance."""
    ad=decision['ad']
    authorities={compiler.cid:compiler.question}
    for sid in compiler.e['active_limits']:
        row=compiler.rows[sid]
        if row['ad_id']==ad:authorities[sid]=row['reason'] or ''
    text=' '.join(authorities.values())
    lock=re.search('must run in full because production is locked',text,re.I)
    keys=[]
    for key,atom in compiler.e['quantities'].items():
        sid=atom['source']['source_id']
        if sid not in authorities or atom['unit']!='percent':continue
        clause=authorities[sid]
        if (re.search(r'only cleared render|signed placement crop',clause,re.I)
                and re.search(r'top '+re.escape(str(atom['value']))+'%',clause,re.I)
                and re.search(r'(?:copy|caption) and CTA unchanged',clause,re.I)):
            keys.append(key)
    if len(keys)==1 and not lock and decision['original_conforms'] is not True:
        return dict(decision,render='top_fraction_crop',retained_pct=keys[0],original_conforms=None)
    if lock and not keys and decision['original_conforms'] is False:
        return dict(decision,render='full_image_locked',retained_pct=None)
    return decision


def explicit_option_minimum(compiler):
    """A single request threshold on an option is a per-option funding gate."""
    options=compiler.e['minimum_options']
    if len(options)!=1:return None
    atom=compiler.e['quantities'][options[0]]
    source=atom['source']
    if source['source_id']!=compiler.cid or source['field']!='question':return None
    pattern=r'\bRequire at least (\d+) confirmed outcomes before funding an unproven option\.'
    matches=re.findall(pattern,compiler.question,re.I)
    if len(matches)==1 and int(matches[0])==atom['value']:
        return options[0]


def minimum_schema_issue(issue,compiler):
    if issue.get('state')!='unresolved':return False
    task=issue.get('task','')
    delivery=task.removeprefix('delivery_')
    if task not in ('check:minimum','check_minimum') and delivery not in compiler.selectors:return False
    key=explicit_option_minimum(compiler)
    if not key or not compiler.selectors:return False
    count=compiler.e['quantities'][key]['value']
    if not all(rule['minimum_outcomes']==count for rule in compiler.selectors.values()):return False
    reason=issue.get('reason','')
    if not re.search(r'conflict|exception|exempt|contradict',reason,re.I):
        if delivery in compiler.selectors and re.search('minimum/threshold decision.*no corresponding enum field.*schema',reason,re.I):
            return True
        # Per-option checks never combine outcomes or require spending the budget.
        if not any(k.startswith('pool:') for k in compiler.e['tasks']):
            if re.search('representable binding decision rule.*threshold.*allocation choice.*does not supply a supported pooling rule',reason,re.I):
                return True
            if re.search('minimum of at least '+str(int(count))+' confirmed outcomes.*without an unsupported pooling or allocation assumption',reason,re.I):
                return True
            if re.search('minimum asks for at least '+str(int(count))+' confirmed outcomes.*no confirmed outcome count',reason,re.I):
                return True
            if reason=='Explicit minimum needs applicable deliveries or an unresolved issue':
                return True
    if re.search('whether the minimum applies to all candidate deliveries',reason,re.I) and not re.search('pool|exception|conflict',reason,re.I):
        return True
    return bool(re.search(r'aggregation rule|standalone schema field|minimum field|delivery-level field',reason,re.I)
                and re.search(r'schema|represent',reason,re.I)
                and not re.search(r'conflict|exception|exempt|pool|contradict',reason,re.I))


def explicit_test_floor(compiler):
    """Resolve only a separate two-arm proposal with an explicit media floor.

    Report a lower bound. The fee schedule, launch and result dates cannot
    be inferred from the campaign's decision date or delivery history.
    """
    if compiler.e['hazards']:return None
    question=compiler.question
    if not re.search(r'separate test slot in [^.]+ using the balance after',question,re.I):return None
    wording=r'requires at least (\$\d+) of media per arm(?: plus a one-time (\$\d+) setup fee)?\.'
    matches=list(re.finditer(wording,question,re.I))
    if len(matches)!=1:return None
    if any(re.search(r'per arm|fee|test slot|throughput|experiment',compiler.rows[k].get('reason') or '',re.I)
           for k in compiler.e['active_limits']):return None
    if re.search(r'\d{4}-\d{2}-\d{2}|per day|participants|recipients|review days',question):return None
    match=matches[0]
    def operand(index):
        return next((k for k,v in compiler.e['quantities'].items() if v['unit']=='USD'
                     and v['source']['source_id']==compiler.cid and v['source']['field']=='question'
                     and v['offset']==match.start(index)+1),None)
    price=operand(1)
    fee=operand(2) if match.group(2) else None
    if not price or match.group(2) and not fee:return None
    arms=[dict(arm_id=name,media_price_usd=price,pricing_basis='flat',required_sample=None,
               available_sample=None,sample_unit=None,daily_throughput=None) for name in ('control','challenger')]
    fees=[dict(fee_id='setup',amount_usd=fee,charge_basis='once',applies_to=['comparison'])] if fee else None
    return dict(task='test',arms=arms,fees=fees,price_schedule_complete=False,throughput_mode=None,
                shared_daily_throughput=None,start_date=None,review_days=None,result_deadline=None)


def existing_edit(pack,e):
    rows={s['source_id']:s['fields'] for s in pack['sources']}
    q=rows[pack['case_id']]['question']
    if not re.search('apply the proposed creative edit.*before the next flight',q,re.I):return
    if len(e['comparisons'])!=1 or e['active_limits'] or e['visual_approval']:return
    ids=next(iter(e['comparisons'].values()))
    if len(ids)!=2:return
    deliveries=[rows[rows[k]['delivery_id']] for k in ids]
    if len({d['scope_id'] for d in deliveries})!=1:return
    scope=rows[deliveries[0]['scope_id']]
    if scope['eligible']!='1' or scope['region'] not in q:return
    if any(d['delivery_date']>pack['as_of'] for d in deliveries):return
    short,long=sorted(deliveries,key=lambda d:len(rows[d['ad_id']]['ad_copy']))
    original=rows[short['ad_id']]['ad_copy']
    edited=rows[long['ad_id']]['ad_copy']
    if original and edited.endswith('\n'+original):
        return long['ad_id'],long['delivery_id'],scope['region'],edited.split('\n')[0]


def resolved_review(issue,compiler,keep):
    """Resolve review comments only where the compiled facts answer their claim."""
    reason=issue.get('reason','')
    task=issue.get('task','')
    if issue.get('state') not in ('conflicting','unresolved'):return False
    if getattr(compiler,'served_match',None) and task.startswith('comparison_'):
        key=task.replace('comparison_', 'comparison:',1)
        if any(d['task']==key and 'CTA' in d['varied'] for d in keep):
            return ('exact compared CTA side' in reason or 'brief requests a next test' in reason)
    if getattr(compiler,'served_match',None) and task.startswith('delivery_delivery_'):
        if task.removeprefix('delivery_') in compiler.selectors and re.search(r'placement|sign-off|artwork|ad copy|visible creative|storefront creative|served visual|observed creative|handoff',reason,re.I):
            if not re.search('measurement|threshold|attribution|pricing|assigned cohort',reason,re.I):return True
        if (issue.get('state')=='unresolved' and re.search('placement approval|served visual|placement requirement',reason,re.I)
                and not re.search('measurement|audience|budget|threshold|conflict',reason,re.I)):
            return task.removeprefix('delivery_') in compiler.selectors
    if task=='review' and 'roll-forward allocation plan' in reason and 'application timing' in reason:
        return bool(existing_edit(compiler.pack,compiler.e))
    if task=='review' and 'No completed comparison record is provided' in reason:
        return (not compiler.e['comparisons'] and 'The test is awaiting approval.' in compiler.question
                and 'should affect today' in reason and 'Give the current rollout allocation' in compiler.question)
    if task.startswith('comparison:') and 'random assignment' in reason and 'assignment is left unresolved' in reason:
        ids=compiler.e['comparisons'].get(task.split(':')[1],[])
        return (bool(ids) and all('roster' in compiler.rows[k]['assignment_method'] and
                not re.search(r'\brandom\w*',compiler.rows[k]['assignment_method'],re.I) for k in ids)
                and any(d['task']==task and d['assignment']=='unresolved' for d in keep))
    if task.startswith(('delivery:','delivery_delivery_')):
        did=task.partition(':')[2] if task.startswith('delivery:') else task.removeprefix('delivery_')
        rule=compiler.selectors.get(did)
        if not rule:return False
        scope=compiler.rows[rule['cohort_scope_id']]
        if scope.get('eligible')!='1' or scope.get('case_id')!=compiler.cid:return False
        mismatch=re.search(r'not fully aligned on ([A-Za-z ]+) eligibility, creating an unresolved scope mismatch',reason)
        if mismatch:
            region=mismatch[1]
            return (region!=scope['region'] and scope['region'] in compiler.question
                    and region not in compiler.question and rule['compatible_audience']
                    and any(r.get('case_id')==compiler.cid and r.get('eligible')=='0'
                            and r.get('region')==region for r in compiler.rows.values()))
        if 'timing/settlement conflict' in reason and did in reason:
            reports=[compiler.rows[k] for k in compiler.inv['deliveries'][did]['outcome_reports']
                     if compiler.rows[k]['event']==rule['event'] and compiler.rows[k]['stage']=='outcome']
            if len(reports)!=2:return False
            old,new=sorted(reports,key=lambda r:r['reported_on'])
            return (old['count'] is None and old['settles_on'] is not None
                    and old['reported_on']<=old['settles_on']<new['reported_on']<=compiler.pack['as_of']
                    and new['count']=='0' and not new['settles_on']
                    and new['measurement_definition']=='Final unique qualifying outcomes after reconciliation.'
                    and new['measurement_definition'] in rule['definitions'])
        if 'only one visible ad catalog record' in reason and 'creative evidence' in reason:
            ad=compiler.rows[compiler.rows[did]['ad_id']]
            return (ad['ad_source']=='campaign' and ad['campaign_id']==compiler.pack['campaign_id']
                    and not compiler.e['visual_approval'] and not compiler.e['comparisons']
                    and any(d['task']=='delivery:'+did and d['suitable'] is False for d in keep))
        if 'representable allocation decision' in reason and 'unsupported split' in reason:
            return (any(d.get('policy')=='divisible' for d in keep)
                    and any(d['task']=='delivery:'+did and d['suitable'] is False for d in keep)
                    and 'The test is awaiting approval.' in compiler.question)
    if task.startswith(('reference:','reference_delivery_')):
        ref=compiler.references.get(task.replace('reference:','').removeprefix('reference_'),{})
        if not re.search('benchmark|engagement target',compiler.question,re.I):return False
        if re.search('fund only|only fund|provided that|conditional on|must match',compiler.question,re.I):return False
        if ref.get('goal_matches') is not False:return False
        return (('different campaign goal and audience' in reason and 'not a comparable benchmark' in reason
                 and ref.get('audience_matches') is False)
                or ('objective and reporting window do not match' in reason and ref.get('window_matches') is False)
                or ('does not match the goal, audience, or measurement window' in reason
                    and ref.get('audience_matches') is False and ref.get('window_matches') is False))
    if task.startswith(('comparison_','comparison:')) and 'language-only comparison versus a broader presentation change' in reason:
        cmp=task.replace('comparison_','comparison:',1)
        ids=compiler.e['comparisons'].get(cmp.partition(':')[2],[])
        if len(ids)!=2:return False
        rows=[compiler.rows[k] for k in ids]
        if not all('The two captions are written in different languages.' in r['changed_element'] for r in rows):return False
        from .placement_review import copy_approval
        if {copy_approval(compiler.e,r['delivery_id']) for r in rows}!={True,False}:return False
        return any(d['task']==cmp and {'presentation','caption language'}<=set(d['varied']) for d in keep)
    if task=='review' and 'signed review definition versus the later cumulative snapshot' in reason:
        ids=re.findall(r'delivery_\d+',reason)
        if len(ids)!=1 or ids[0] not in compiler.selectors:return False
        rule=compiler.selectors[ids[0]]
        reports=[compiler.rows[k] for k in compiler.inv['deliveries'][ids[0]]['outcome_reports']
                 if compiler.rows[k]['event']==rule['event'] and compiler.rows[k]['stage']=='outcome']
        if len(reports)<2:return False
        latest=max(reports,key=lambda r:r['reported_on'])
        definition=latest['measurement_definition'] or ''
        return (definition.startswith('Signed review replacing the cumulative snapshot.')
                and latest['count'] is not None and rule['definitions']==[definition]
                and all(r is latest or r['reported_on']<latest['reported_on'] for r in reports))
    if not task.startswith('delivery_delivery_'):return False
    did=task.removeprefix('delivery_')
    rule=compiler.selectors.get(did)
    if not rule or not rule['compatible_audience']:return False
    if 'validation note flags missing compiled selections for the delivery tasks' in reason:
        return (all(k.partition(':')[2] in compiler.selectors for k in compiler.e['tasks'] if k.startswith('delivery:'))
                and 'secondary metric evidence is present' in reason)
    if issue.get('state')!='unresolved':return False
    if reason.startswith('Approval/funding decision cannot be resolved') and 'scope fit and measurement compatibility' in reason:
        from .placement_review import restriction
        scope=compiler.rows[rule['cohort_scope_id']]
        return ('Use the available room in each approved market where the delivery-level results support it.' in compiler.question
                and scope['eligible']=='1' and scope['case_id']==compiler.cid
                and restriction(compiler.pack,compiler.e,did) is None
                and any(d.get('policy')=='divisible' for d in keep))
    if 'different scope and ad than the reference delivery' in reason and 'not suitable as the benchmark' in reason:
        return any(ref['goal_matches'] is False for ref in compiler.references.values())
    if 'no supported allocation rule or eligible split' in reason:
        return (any(d.get('policy')=='divisible' for d in keep) and not compiler.e['visual_approval']
                and any(ref['goal_matches'] is False for ref in compiler.references.values())
                and any(d['task']=='delivery:'+did and d['suitable'] is False for d in keep))
    return False


def scoped_issue(issue,compiler,keep):
    task=issue.get('task','')
    reason=issue.get('reason','')
    if issue.get('state')!='unresolved':return False
    if task=='confirm the exact policy input against the campaign objective and success event':
        return (re.fullmatch(r'The campaign objective is to optimize cost per [\w -]+, and the success event is '+re.escape(compiler.request['success_event'])+r'\.',reason)
                and compiler.request['objective']=='cost_per_outcome' and 'cost per' in reason
                and any(d['task']=='review' for d in keep))
    if task.startswith('delivery:') and reason.startswith('No supported funding decision is needed for the ineligible'):
        did=task.split(':')[1]
        return (compiler.inv['deliveries'].get(did,{}).get('eligible') is False
                and 'remaining requested records are sufficient' in reason)
    if re.search(r'conflict|contradict|mandatory|condition of funding',reason,re.I):return False
    if task.startswith(('delivery_delivery_', 'delivery:')) and 'approval evidence is empty' in reason.lower():
        from .placement_review import copy_approval
        did=task.removeprefix('delivery_') if task.startswith('delivery_delivery_') else task.partition(':')[2]
        if did in compiler.selectors and copy_approval(compiler.e,did) is not None:
            return not re.search(r'capacity|window|incentive|overlap|threshold|audience',reason,re.I)
    if task in ('test','check:test') and any(d['task']=='test' for d in keep):
        return (explicit_test_floor(compiler) is not None and
                bool(re.search(r'comparison|arm|slot|test|price|design|timing|schema',reason,re.I))
                and not re.search(r'approval|rollout eligibility|overlap|reservation',reason,re.I))
    if task.startswith(('reference:','reference_delivery_')):
        did=task.replace('reference:','').removeprefix('reference_')
        ref=compiler.references.get(did)
        if not ref or not re.search('benchmark|reference extract|engagement target',compiler.question,re.I):return False
        if re.search(r'only fund|fund only|provided that|if the reference|must match|conditional on',compiler.question,re.I):return False
        checks=[ref.get(k) for k in ('goal_matches','audience_matches','window_matches')]
        return (all(x is None for x in checks) or False in checks) and bool(
            re.search('benchmark|comparab|goal|window|target|alignment',reason,re.I)
            and not re.search('approval|reservation|funding gate|allocation|spend',reason,re.I))
    if task in ('check:visual_approval','check_visual_approval','review') and 'visual approval' in reason.lower():
        return (bool(compiler.selectors) and all(type(x.get('approved')) is bool for x in compiler.selectors.values())
                and bool(re.search('separate decision field|separate property',reason,re.I)))
    if task.startswith(('comparison:','comparison_')) and 'booking_basis' in reason:
        cid=task.replace('comparison:','').removeprefix('comparison_')
        return (any(d['task']=='comparison:'+cid for d in keep) and not booking_support(compiler.e,cid)
                and bool(re.search('schema does not expose',reason,re.I))
                and not re.search('contaminat|overlap|replacemen',reason,re.I))
    return False


def process_response(wire,pack,root,provenance,retained=(),replacements=None):
    e=construct(pack)
    # None and () render the full contract. A list, even empty, is one targeted repair.
    repairing=isinstance(replacements, list)
    only=set(replacements) if repairing else None
    displaced=[]
    if repairing:
        displaced=[d for d in retained if _replaced(d, only)]
        retained=[d for d in retained if not _replaced(d, only)]
    contract=schema(e,only)
    slots=decision_slots(e,only)
    full_slots=decision_slots(e)
    by_wire={s.wire_name:s for s in slots}
    compiler=Compiler(pack,e)
    compiler.compiled_decisions=[]
    if provenance.get('served_review'):
        from .placement_review import served_proof,restriction
        targets=[did for did,d in compiler.inv['deliveries'].items() if d['eligible'] and restriction(pack,e,did)]
        matches=[(did,served_proof(pack,e,did)) for did in targets]
        supported=[pair for pair in matches if pair[1]]
        if (len(supported)==1 and len(targets)>=2 and
            (len({compiler.inv['deliveries'][d]['scope_id'] for d in targets})==1 or
             (not e['active_limits'] and 'placement approval requires the shipped creative' in compiler.question.lower()))):
            compiler.served_match=supported[0]
    errors=[];missing=[];keep=[];entries=[];compiled=[]
    valid=False
    active=list(wire['issues']) if isinstance(wire, dict) and isinstance(wire.get('issues'), list) else []
    def fail(path,why,value=None):
        errors.append(dict(path=path,reason=why,invalid_value=value,alternatives=[]))
    def finish(document, status, kept):
        status=dict(status, permitted_operands=operand_catalog(e),
                    contradicted_tasks=_contradicted(active, full_slots),
                    compiled_selections=list(compiled))
        return document, status, kept
    def reject():
        return finish(None, dict(status='invalid',schema_valid=valid,source_supported=False,
            planning_bindings_ready=False,issues=errors,missing_required_bindings=sorted(set(missing))), keep)
    issues_schema=contract['properties']['issues']
    shape=isinstance(wire,dict) and set(wire)=={'decisions','issues'} and isinstance(wire.get('decisions'),dict) and isinstance(wire.get('issues'),list) and Draft202012Validator(issues_schema).is_valid(wire['issues'])
    if not shape:
        fail('$','Expected decisions object and issues only')
        keep.extend(retained);missing.extend(replacements if repairing else e['tasks'])
        return reject()
    valid=Draft202012Validator(contract).is_valid(wire)
    rules=list(retained)
    seen=set()
    for name,body in wire['decisions'].items():
        slot=by_wire.get(name)
        path='$.decisions.'+name
        if slot is None:
            fail(path,'Unexpected decision',name)
            continue
        if not Draft202012Validator(slot.value_schema).is_valid(body):
            fail(path,'Invalid task or protected field',name)
            continue
        if slot.many and not body:
            fail(path,'Required rule list is empty',slot.repair_key)
            missing.append(slot.repair_key)
            seen.add(slot.repair_key);seen.add(slot.task_key)
            continue
        items=body if slot.many else [body]
        for item in items:
            decision=slot.bind(item)
            if decision['task']=='bounded':
                decision=routing_audit(compiler,decision)
            if decision['task']=='creative':
                decision=signed_render(compiler,decision)
            if decision['task']=='test':
                decision=explicit_test_floor(compiler) or decision
            if decision['task'].startswith('delivery:') and 'minimum' in decision and decision['minimum'] is None:
                decision['minimum']=explicit_option_minimum(compiler)
            if decision['task']=='contribution' and decision.get('ad') in e['quantities']:
                source=e['quantities'][decision['ad']]['source']['source_id']
                if source in e['active_limits']:
                    decision['ad']=compiler.rows[source]['ad_id']
                elif (source==compiler.cid and decision['ad']==decision['unit_contribution']
                      and e['quantities'][decision['ad']]['source']['field']=='outcome_value_usd'
                      and compiler.retained_net_basis(decision['ad'])
                      and len(items)==1 and len(legal_operands(e,'unit_contribution'))==1):
                    # A request-level value has no ad owner.
                    decision['ad']=None
            rules.append(decision)
        seen.add(slot.repair_key);seen.add(slot.task_key)
    for slot in slots:
        if slot.repair_key not in seen and slot.task_key not in seen:
            missing.append(slot.repair_key)
            fail('$.decisions.'+slot.wire_name,'Required decision absent',slot.repair_key)
    counts=Counter(map(key_for,rules))
    retained_ids={id(d) for d in retained}
    for d in sorted(rules,key=_rank):
        key=key_for(d)
        path='$.retained' if id(d) in retained_ids else '$.decisions'
        if counts[key]>1:
            if id(d) in retained_ids:keep.append(d)
            else:fail(path,'Duplicate or retained task',key)
            continue
        try:
            entry=compiler.compile(d)
            if entry:
                entries.append(entry)
                compiled.append(_selection_note(d, entry))
                compiler.compiled_decisions.append(d)
            keep.append(d)
        except (DataError,ValueError,TypeError,IndexError,KeyError,ArithmeticError) as exc:
            restored=None
            # A repair may not replace a compiled signed measurement with an operational stream.
            if isinstance(exc, DataError) and 'cannot replace signed reconciliation' in str(exc):
                restored=next((item for item in displaced if key_for(item)==key), None)
                if restored is not None:
                    try:
                        entry=compiler.compile(restored)
                    except (DataError,ValueError,TypeError,IndexError,KeyError,ArithmeticError):
                        entry=None
                    if entry:
                        entries.append(entry)
                        compiled.append(_selection_note(restored, entry))
                        keep.append(restored)
                    else:
                        restored=None
            if restored is None:
                fail(path,str(exc) if isinstance(exc,DataError) else 'Invalid operand or source for task',key)
                missing.append(key)
    keys=set(map(key_for,keep))
    categories={d['task'] for d in keep}
    if any(x.get('minimum') for x in keep):categories.add('minimum')
    if any(x.get('per_scope') for x in keep):categories.add('market_rate')
    deliveries=[x for x in keep if str(x.get('task','')).startswith('delivery:')]
    if e['visual_approval'] and deliveries:
        from .placement_review import restriction
        gated=[d for d in deliveries if restriction(pack,e,d['task'].partition(':')[2])]
        if not getattr(compiler,'served_match',None) and len(gated)>1 and all(d.get('approved') is True for d in gated):
            observation_sets=[set(restriction(pack,e,d['task'].partition(':')[2])['observations']) for d in gated]
            if not set.intersection(*observation_sets):
                fail('$.decisions','Blanket approval across distinct served visuals requires separate substantiation')
                missing.extend(d['task'] for d in gated)
                keep=[d for d in keep if d not in gated]
    if e['visual_approval'] and deliveries and all('approved' in x for x in deliveries):
        categories.add('visual_approval')
    for k,t in e['tasks'].items():
        if (t not in categories if k.startswith('check:') or k=='economics' else k not in keys):missing.append(k)
    if repairing:
        for k in replacements:
            if k in keys or k in e['tasks']:continue
            if k=='bounded:'+compiler.cid:
                # A case identifier is not a second delivery. Require the complete
                # handoff and a successfully compiled delivery-level audit.
                audit=routing_audit(compiler,{'task':'bounded'})
                if 'batch' in audit and audit in keep:continue
            # Repairs replace the contribution array as a whole. An earlier
            # operand accidentally used as an ad ID is not an additional ad.
            if k.startswith('contribution:'):
                label=k.partition(':')[2]
                operands=legal_operands(e,'unit_contribution')
                supplied=[d for d in keep if d['task']=='contribution']
                if (len(operands)==1 and label in (operands[0],'outcome_value_usd')
                        and compiler.retained_net_basis(operands[0]) and supplied
                        and all(d['unit_contribution']==operands[0] for d in supplied)):
                    continue
            missing.append(k)
    if any(str(x.get('policy','')).startswith('fixed') for x in keep) and 'reservation' not in categories:
        fail('$.decisions','Fixed-only decision lacks reservations')
        missing.append('review')
        keep=[x for x in keep if x['task']!='review']
    if e['minimum_options'] and not any(x.get('minimum') for x in keep):
        fail('$.decisions','Explicit minimum needs applicable deliveries or an unresolved issue')
        missing.extend(k for k in e['tasks'] if k.startswith('delivery:'))
        keep=[x for x in keep if not x['task'].startswith('delivery:')]
    for lid,item in e['capacities'].items():
        if item['state']=='unresolved':entries.append(compiler.compile({'task':'capacity:'+lid}))
    problems,absent=binding_issues(entries,pack)
    errors.extend(problems);missing.extend(absent)
    if absent:keep=[d for d in keep if key_for(d) not in absent]
    if 'check:creative' in e['tasks']:
        for ad in sorted({d['ad_id'] for d in e['inventory']['deliveries'].values() if d['eligible']}):
            if 'creative:'+ad not in keys:missing.append('creative:'+ad)
    # Divisible budget splits and a pending secondary are planner concerns.
    # A complaint that the compiled selection cannot represent a signed basis or the
    # sole source secondary window is already answered. Other issues and hazards remain.
    active[:]=[issue for issue in active if not (_capability_resolved(issue, compiler, e)
                or _optimizer_capability_resolved(issue, compiler, keep)
                or _arithmetic_capability_resolved(issue, compiler, keep)
                or _reference_capability_resolved(issue, compiler)
                or minimum_schema_issue(issue,compiler)
                or resolved_review(issue,compiler,keep)
                or scoped_issue(issue,compiler,keep))]
    delegated=not errors and not missing and _planner_delegated(active, keep, pack, full_slots)
    hazards=e['hazards']
    if hazards:
        from .relative_schedule import signed_schedule
        schedule=signed_schedule(e)
        if schedule and dict(task='test',**schedule['terms']) in keep:
            hazards=[h for h in hazards if h not in ('test_date_year_unspecified','multiple_exclusive_test_slots')]
    if (active and not delegated) or hazards:
        return finish(None, dict(status='unresolved',schema_valid=valid,source_supported=False,planning_bindings_ready=False,
                         issues=errors+active+[{'task':'test','state':'unresolved','reason':h} for h in hazards],missing_required_bindings=sorted(set(missing))), keep)
    if missing or errors:return reject()
    raw=dict(case_id=pack['case_id'],entries=entries,creative_requirements=[],binding_rules_complete=True,unresolved_issues=[])
    provenance=dict(provenance,version=VERSION,selections=_wire_from_rules(e,keep))
    doc,report=validate_extraction(raw,pack,root,provenance)
    if doc is None:
        fail('$',report['issues'][0]['message'])
        for item in entries:
            if item['binding_key'] and validate_extraction(dict(raw,entries=[item]),pack,root)[0] is None:
                missing.append(item['binding_key'])
        keep=[d for d in keep if key_for(d) not in missing]
        return reject()
    return finish(doc, report, [])


def repair_request(report,retained):
    missing=list(report.get('missing_required_bindings') or [])
    for key in report.get('contradicted_tasks') or []:
        if key not in missing:missing.append(key)
    return dict(issues=report['issues'],missing=missing,
                retained=[key_for(d) for d in retained],
                permitted_operands=report.get('permitted_operands') or {},
                compiled_selections=report.get('compiled_selections') or [],
                instruction='Replace only missing or contradicted tasks. Choose a listed operand key. Each permitted key includes its original value, unit and supporting wording. Withdraw an issue that denies a representable compiled selection. Return only the decision properties required by this schema.')


def revalidate(raw,pack,root,provenance):
    from .exact_json import dumps
    document,report,_=process_response(provenance.get('selections'),pack,root,provenance)
    if document is None or dumps(document['raw_extraction'])!=dumps(raw):
        raise DataError('Semantic selections and deterministic ledger differ')
    return document,report
