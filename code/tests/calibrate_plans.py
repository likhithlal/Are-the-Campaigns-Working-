"""Offline test-only generated-plan/oracle comparison and additional real-case report."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import argparse
from decimal import Decimal
import json
from campaign_agent.exact_json import dumps
from campaign_agent.loaders import Repository
from campaign_agent.planning import plan_case
from tests.calibration import sample_plans
from tests.m2_fixtures import CASES, write_ledgers


def run(case_ids, report_dir, include_additional=False):
    repo=Repository()
    report_dir=Path(report_dir).resolve()
    if report_dir==repo.dataset or repo.dataset in report_dir.parents:
        raise ValueError('Reports must be outside dataset/')
    write_ledgers(repo,report_dir/'ledgers')
    ids=list(dict.fromkeys(case_ids + (list(CASES) if include_additional else [])))
    plans={}
    for cid in ids:
        plan=plan_case(repo,repo.request(cid),report_dir/'ledgers'/(cid+'.json'))
        plans[cid]=plan
        (report_dir/(cid+'.plan.json')).write_text(dumps(plan)+'\n',encoding='utf-8')
    # All production planning has finished before opening the oracle.
    oracle=sample_plans(repo.dataset)
    comparisons=[]
    for cid in case_ids:
        plan=plans[cid];expected=oracle[cid]
        generated=sorted((a['scope_id'],a['ad_variant_id'],a['allocation_usd']) for a in plan['allocations'])
        sample=sorted((a['scope']['scope_id'],a['ad_variant_id'],Decimal(str(a['allocation_usd']))) for a in expected['allocations_json'])
        matches = generated==sample and plan['unallocated_budget_usd']==expected['unallocated_budget_usd']
        status='blocked' if plan['status']=='blocked' else 'conditional' if matches and plan['validation']['status']=='conditional' else 'passed' if matches and plan['validation']['status']=='passed' else 'failed'
        comparisons.append({'case_id':cid,'status':status,'generated':generated,'sample':sample,
                            'unallocated_budget_usd':plan['unallocated_budget_usd'],
                            'sample_unallocated_budget_usd':expected['unallocated_budget_usd'],
                            'validation':plan['validation'],'issues':plan['issues']})
    statuses=[c['status'] for c in comparisons]
    report={'status':'failed' if 'failed' in statuses else 'blocked' if 'blocked' in statuses else 'conditional' if 'conditional' in statuses else 'passed',
            'comparisons':comparisons,
            'counts':{s:statuses.count(s) for s in ['passed','conditional','failed','blocked']},
            'additional':{cid:{'status':p['status'],'allocations':p['allocations'],'unused':p['unallocated_budget_usd'],
                                'objective':p['objective_value_exact'],'fixed_options':p['fixed_options'],
                                'resources':p['resources'],'candidates':p['candidates']} for cid,p in plans.items() if cid not in case_ids},
            'source_issues':['case_01 is conditional under the user-authorized explicit-cap-only assumption. The affected positive-capacity check is unresolved, not passed.',
                             'case_637 supplies a $25 media minimum per arm; a complete fee schedule is absent. '
                             'Known media is $50 against $30 available, so fits_budget=false, with full total unresolved.']}
    (report_dir/'plan_calibration.json').write_text(dumps(report)+'\n',encoding='utf-8')
    lines=['# M2 generated-plan calibration','','Status '+report['status'],'',
           '| Case | Status | Generated allocation USD | Unallocated USD | Validation |',
           '| --- | --- | --- | --- | --- |']
    for row in comparisons:
        lines.append(f"| {row['case_id']} | {row['status']} | {row['generated']} | {row['unallocated_budget_usd']} | {row['validation']['status']} |")
    lines.extend(['','## Source issues','']+['- '+s for s in report['source_issues']])
    lines.extend(['','See individual plan JSON files for raw operands, selected/excluded reports, source-linked ledgers and feasibility checks.',''])
    (report_dir/'plan_calibration.md').write_text('\n'.join(lines),encoding='utf-8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case-ids',nargs='+',required=True)
    parser.add_argument('--report-dir',type=Path,required=True)
    parser.add_argument('--include-additional',action='store_true')
    args=parser.parse_args()
    report=run(args.case_ids,args.report_dir,args.include_additional)
    print(dumps(report))
    raise SystemExit(0 if report['status']=='passed' else 1)
