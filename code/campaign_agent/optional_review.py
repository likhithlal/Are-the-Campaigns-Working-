"""Keep uncertainty explicit for a non-binding benchmark or assignment claim."""
import re
from .semantic_extraction import construct,process_response,_wire_from_rules


def review_optional(repo,pack,report,retained,origin):
    issues=report['issues']
    if len(issues)!=1:return None,report
    issue=issues[0]
    e=construct(pack)
    request=e['records'][e['case_id']]['fields']
    question=request['question']
    reason=issue.get('reason','')
    task=issue.get('task') or issue.get('invalid_value') or ''
    if not isinstance(task,str):return None,report
    wire=_wire_from_rules(e,retained)
    if task.startswith(('reference:','reference_delivery_')):
        did=task.replace('reference:','').removeprefix('reference_')
        reference=next((r for r in pack['reference_deliveries'] if r['delivery_id']==did and r['status']=='visible'),None)
        if not reference or not re.search(r'usable benchmark|engagement target',question,re.I):return None,report
        if re.search(r'only fund|provided that|must match|if the reference|conditional on|fund only',question,re.I):return None,report
        reports=[s['fields'] for s in pack['sources'] if s['table']=='outcome_reports'
                 and s['fields']['delivery_id']==did and s['fields']['stage']=='outcome'
                 and s['fields']['reported_on']<=pack['as_of']]
        if reference['ad_source']=='campaign':
            scope=e['records'][reference['served_scope_id']]['fields']
            if reports or scope['eligible']!='0' or 'benchmark' not in reason.lower():return None,report
        elif reference['ad_source']=='peer':
            if not reports or any(r['event']==request['success_event'] for r in reports):return None,report
        else:return None,report
        # An absent reference outcome cannot establish a mismatch. The compiler
        # independently records a different, observed peer outcome where present.
        wire['decisions']['reference_'+did]=dict(goal_matches=None,audience_matches=None,window_matches=None)
    elif task.startswith(('comparison:','comparison_')) and issue.get('state')=='unresolved':
        cid=task.replace('comparison:','').removeprefix('comparison_')
        choice=wire['decisions'].get('comparison_'+cid,{})
        if choice.get('assignment')!='unresolved':return None,report
        if not (re.search('random',reason,re.I) and re.search('assignment',reason,re.I)
                and re.search(r'not (?:explicitly )?(?:confirmed|resolve)|cannot be resolved',reason,re.I)):return None,report
        if re.search('overlap|eligibility|approval|roster|contaminat|window|funding|outcome|metric|verification',reason,re.I):return None,report
        if not e['comparisons'].get(cid) or any(re.search('random',e['records'][k]['fields']['assignment_method'],re.I) for k in e['comparisons'][cid]):return None,report
    else:return None,report
    doc,check,_=process_response(wire,pack,repo.root,dict(origin,optional_uncertainty=issue))
    return (doc,check) if doc else (None,report)
