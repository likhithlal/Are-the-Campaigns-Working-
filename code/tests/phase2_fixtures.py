"""Reviewed Phase 2 interpretations, with original source spans. No allocation answers."""
from collections import defaultdict
from pathlib import Path
from campaign_agent.exact_json import dumps
from campaign_agent.ledger_validation import strict_loads

POOLS=('58','107','161','355','412','449','457','565','638','639')
DEDUP={'107','161','355','412','449','457','565'}
REVIEWED=('01','12','32','34','637','164','82','54','59','293','442','642','643')
WINDOW={'58':3,'107':7,'161':7,'355':3,'412':7,'449':7,'457':3,'565':3,'638':3,'639':3,'596':7}
TESTS={
 '01':(['current opening','phone shot first'],['opening shot'],['copy','CTA','offer','Seattle audience','placement']),
 '34':(['current opening','pickup selector first'],['opening shot'],['copy','CTA','offer','Seattle audience','placement']),
 '32':(['current cup arrangement','single-cup framing'],['cup composition'],['featured flavor','caption','audience','placement','spend']),
 '637':(['current workflow copy','verification message'],['verification message'],['offer','CTA','audience','placement','spend'])}


def write_fixture(repo,q,pack,path):
    n=q.case_id.partition('_')[2]
    bundle=repo.case_records(q)
    sources={s['source_id']:s for s in pack['sources']}
    def span(i,field):
        s=sources[i];t=s['fields'][field]
        return {'path':s['path'],'source_id':i,'field':field,'quote':t,'start':0,'end':len(t)}
    question=span(q.case_id,'question');brief=span(q.campaign_id,'text')
    def fact(value,refs,reason):
        return {'value':value,'sources':refs,'resolution':'resolved','reason':reason}
    if n in REVIEWED:
        doc=strict_loads((repo.root/'work/m2/ledgers'/(q.case_id+'.json')).read_text())
        doc['facts']={k:v for k,v in doc['facts'].items() if not k.startswith('conditional:')}
    else:
        doc={'case_id':q.case_id,'supplemental_sources':[],'facts':{'review':fact(
            {'binding_rules_complete':True,'fill_policy':'historical_efficiency','secondary_level':'placement','fixed_only':False},
            [question,brief,span(q.case_id,'objective')],'Reviewed placement-level decision using eligible historical evidence.')}}
    facts=doc['facts']
    records=[a for a in bundle['ab_tests'] if a.reported_on<=q.as_of]
    design_spans=[span(a.source.source_id,f) for a in records for f in ('assignment_method','changed_element','held_fixed','delivery_id')]
    groups=defaultdict(list)
    if n not in REVIEWED:
        for d in bundle['deliveries']:
            rows=[s for s in bundle['secondary_reports'] if s.delivery_id==d.delivery_id and s.metric==q.secondary_metric and s.reported_on<=q.as_of]
            if not rows and n in ('190','193'):
                assert not next(s.eligible for s in bundle['scopes'] if s.scope_id==d.scope_id)
                continue
            days=WINDOW.get(n,rows[0].window_days)
            if days not in [s.window_days for s in rows]:raise ValueError('Reviewed secondary window mismatch')
            out=[s for s in bundle['outcome_reports'] if s.delivery_id==d.delivery_id and s.stage=='outcome' and s.event==q.success_event and s.reported_on<=q.as_of]
            defs=[None]
            if n=='161' and d.delivery_id=='delivery_649':defs.append('Signed return reconciliation. Seven of the 90 originally credited orders were returned and removed from the retained-order total.')
            if n=='58' and d.delivery_id in ('delivery_698','delivery_699'):defs=['First verified campaign publication per eligible marketer. Migration reconciliation pending.']
            assert all(f in {s.measurement_definition for s in out} for f in defs)
            rule={'cohort_scope_id':d.scope_id,'compatible_audience':True,'event':q.success_event,'stage':'outcome','definitions':defs,
                  'outcome_window_resolution':bundle['brief'].text,'secondary_window_days':days,'approved':n!='639','minimum_outcomes':None}
            refs=[question,brief,span(d.delivery_id,'scope_id'),span(d.delivery_id,'ad_id'),span(q.case_id,'success_event'),
                  span(rows[0].source.source_id,'window_days')]+[span(s.source.source_id,'measurement_definition') for s in out if s.measurement_definition]
            facts['delivery:'+d.delivery_id]=fact(rule,refs,'Reviewed qualifying event and attribution under the case brief, served placement and cutoff. Creative lock/crop is separately binding.')
            groups[(d.scope_id,d.ad_id)].append(d)
        for (scope,ad),members in groups.items():
            if len(members)>1 and n in DEDUP:
                rule=facts['delivery:'+members[0].delivery_id]['value'];refs=design_spans+[question,brief,span(members[0].delivery_id,'scope_id')]
                sid=next(s.report_id for s in bundle['secondary_reports'] if s.delivery_id==members[0].delivery_id and s.window_days==rule['secondary_window_days'])
                facts['pool:'+scope+'/'+ad]=fact({'delivery_ids':[m.delivery_id for m in members],'scope_id':scope,'disjoint':True,'compatible_audience':True,
                    'definitions_equivalent':True,'event':q.success_event,'stage':'outcome','attribution_rule':q.question,'cohort_rule':records[0].assignment_method,
                    'outcome_window_resolution':rule['outcome_window_resolution'],'secondary_window_days':rule['secondary_window_days'],
                    'secondary_aggregation':'pooled','minimum_outcomes':None},refs+[span(sid,'window_days')],'Roster reconciliation and matched audit window permit combined assigned-arm operands.')
    if records:
        varied={'01':['attachment'],'32':['cup composition','featured flavor'],'641':['copy language','CTA']}.get(n,
              ['copy language'] if n in ('638','639','640','642','643') else ['opening sentence'])
        held=['audience','placement','total arm spend'] if n in ('01','32','638','639','640','641','642','643') else ['offer','media','body copy','market','channel','delivery dates','audit window']
        if n not in ('32','641'):held+=['CTA']
        assignment='randomized' if n in ('01','32','638','639','640','641','642','643') else 'unresolved'
        cid=records[0].comparison_id
        facts['comparison:'+cid]=fact({'comparison_id':cid,'assignment':assignment,'varied':varied,'held_fixed':held,
            'population_comparable':n!='596','window_comparable':True,'metric_comparable':n!='58','overlap':True if n=='596' else None if n in ('638','639') else False,
            'verification_open':n=='58'},design_spans+[question,brief],'Reviewed recorded assignment, controlled elements, and exact treatment differences. Roster reconciliation alone does not establish randomization.')
    if n in ('638','639','457'):
        for key,members in groups.items():
            if not any(d.delivery_id in {a.delivery_id for a in records} for d in members):continue
            ad=key[1];refs=[question,span(ad,'ad_copy')]
            refs+=[span(l.limit_id,'reason') for l in bundle['ad_limits'] if l.ad_id==ad and l.reported_on<=q.as_of]
            obs=[o for o in pack['creative_observations'] if ad in o['referencing_ad_ids'] and o['coverage']['type'] in ('image_region','crop_view')]
            refs += [span(o['observation_id'],'content') for o in obs]
            rule={'requires_full_image':True,'original_conforms':False} if n=='639' else {'allowed_transform':'top_fraction_crop','retained_pct':76,'copy_unchanged':True,'cta_unchanged':True}
            facts['creative:'+ad]=fact(rule,refs,'Reviewed address, applicable production terms and actual viewed transform.')
    if n in ('190','193'):
        ref=pack['reference_deliveries'][0];identifier=ref['delivery_id']
        clicks=[s for s in pack['sources'] if s['table']=='outcome_reports' and s['fields']['event']=='outbound_click']
        facts['reference:'+identifier]=fact({'delivery_id':identifier,'ad_source':ref['ad_source'],'goal_matches':True,
            'audience_matches':False if n=='190' else None,'window_matches':False},[question,span(identifier,'ad_id'),
            span(ref['served_ad_id'],'ad_source')]+[span(s['source_id'],'measurement_definition') for s in clicks],
            'The named client click extract covers a different week. Its identity cannot establish a Gong cha engagement benchmark.')
    if n in TESTS:
        arms,varied,held=TESTS[n]
        facts['proposed_design:followup']=fact({'arms':arms,'varied':varied,'held_fixed':held,
          'decision_rule':'Switch after both arms settle if the edited arm lowers cost per qualifying outcome and meets the request’s secondary limit.'},
          [question,brief],'Proposed single-change hypothesis and controls grounded in the requested follow-up.')
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(dumps(doc)+'\n')
