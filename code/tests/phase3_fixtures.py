"""Reviewed, test-only standalone booking and individual-only reporting interpretations."""
from campaign_agent.batch import read,save
from tests.phase2_fixtures import write_fixture
from tests.m4a_fixtures import make_entry,quote
from campaign_agent.constraints import ConstraintKind


def write_review(r,q,pack,path):
    cid=q.case_id
    write_fixture(r,q,pack,path)
    if cid=='case_596':
        obj=read(path);fact=obj['facts']['comparison:ab-test_596']
        fact['value']['booking_basis']={'delivery_577':'standalone_incumbent','delivery_578':'selected_subpopulation','delivery_579':'ineligible_scope'}
        for identifier,field in [('scope_162','eligible'),('outcome-report_1210','count')]:
            src=next(s for s in pack['sources'] if s['source_id']==identifier);text=src['fields'][field]
            fact['sources'].append(dict(path=src['path'],source_id=identifier,field=field,quote=text,start=0,end=len(text)))
        fact['reason']='Use the main control on its own eligible scope and confirmed report. Exclude the opt-in-only first treatment and the ineligible refill. No within-household reconciliation or transferable treatment lift is implied.'
        # The request specifically calls for the design of a rerun.
        obj['facts']['proposed_design:household_rerun']={'value':{'arms':['incumbent opening','challenger opening'],
           'varied':['opening sentence'],'held_fixed':['eligible California household roster','offer','CTA','media','spend','return window'],
           'decision_rule':'Randomize unique eligible households before opt-in and suppress repeat devices and refill exposures. Switch only after retained eligible orders settle if the challenger lowers cost per kept order and meets the return limit.'},
           'sources':[s for s in fact['sources'] if s['field'] in ('question','assignment_method','held_fixed')],'reason':'Proposed household-level rerun grounded in the reported refill overlap and opt-in selection.','resolution':'resolved'}
        save(path,obj)
    if cid=='case_638':
        # Reviewed finding, supplied solely to this offline regression.
        obj=read(path);key='pool:scope_1453/ad_188'
        ids=['delivery_2469','delivery_2470']
        sources=[]
        for src in pack['sources']:
            field='question' if src['source_id']==cid else 'assignment_method' if src['source_id'].split('/')[-1] in ids and src['table']=='ab_tests' else 'text' if src['source_id']=='problem_statement.md' else None
            if field is None:continue
            field_text=src['fields'][field]
            quote='Leave unsupported spending unallocated and explain what would change the plan.' if src['table']=='task_contract' else field_text
            start=field_text.index(quote)
            sources.append(dict(path=src['path'],source_id=src['source_id'],field=field,quote=quote,start=start,end=start+len(quote)))
            if field=='assignment_method':
                identifier=src['fields']['delivery_id']
                sources.append(dict(path=src['path'],source_id=src['source_id'],field='delivery_id',quote=identifier,start=0,end=len(identifier)))
        obj['facts'][key]={'value':{'reporting':'individual_only','delivery_ids':ids},'sources':sources,
            'resolution':'resolved','reason':'Each campaign code counts once. Assignment identifies batches but supplies no cross-batch receipt/code reconciliation. Exclude this group from efficiency ranking and retain both individual readings.'}
        save(path,obj)


def review_response(pack,review):
    kinds={'review':ConstraintKind.OBJECTIVE,'delivery':ConstraintKind.MEASUREMENT_DEFINITION,
           'pool':ConstraintKind.AGGREGATION_LEVEL,'comparison':ConstraintKind.COMPARISON_DESIGN,
           'creative':ConstraintKind.CROP,'proposed_design':ConstraintKind.TEST_DESIGN,
           'contribution':ConstraintKind.CONTRIBUTION,'shared':ConstraintKind.SHARED_CAP,
           'reservation':ConstraintKind.RESERVATION,'rate_rule':ConstraintKind.SECONDARY_THRESHOLD,
           'bounded':ConstraintKind.BOUNDED_AUDIT,'test':ConstraintKind.TEST_DESIGN,
           'reference':ConstraintKind.REFERENCE_COHORT}
    entries=[]
    for key,fact in review['facts'].items():
        prefix,_,identifier=key.partition(':')
        kind=kinds[prefix]
        app={'case_id':pack['case_id'],'scope_id':None,'ad_id':None,'group_id':None}
        if prefix=='creative':
            app['ad_id']=identifier
            if fact['value'].get('requires_full_image'):kind=ConstraintKind.PRODUCTION_LOCK
        spans=[quote(s['source_id'],s['field'],s['quote']) for s in fact['sources']]
        entries.append(make_entry(kind.value,key,fact['value'],spans,pack,explanation=fact['reason'],app=app))
    return {'case_id':pack['case_id'],'binding_rules_complete':True,'entries':entries,'creative_requirements':[],'unresolved_issues':[]}
