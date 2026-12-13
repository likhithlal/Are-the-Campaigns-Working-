"""Phase 3 preflight measurement on scored sources and explicitly authored reviews."""
import argparse
import csv
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
from campaign_agent.batch import save,read
from campaign_agent.config import load_config
from campaign_agent.loaders import Repository
from campaign_agent.source_packs import SourcePackBuilder
from campaign_agent.ledger_validation import validate_extraction
from campaign_agent.extraction_review import process_response
from campaign_agent.preflight_wire import encode_response,decode_response,render
from campaign_agent.stage_policy import activate,EXTRACTION,SYNTHESIS,measure
from campaign_agent.exact_json import dumps
from campaign_agent.token_fit import load_offline_tokenizer
from campaign_agent.row_validation import row_context,validate_row
from campaign_agent.output_rows import assemble,HEADER
from campaign_agent.synthesis import synthesis_material
from tests.phase3_fixtures import write_review,review_response
from tests.replay_phase2 import sample_checks
from tests.calibration import sample_plans


def run(dest,vocabulary):
    r=Repository();b=SourcePackBuilder(r);root=r.root
    if root/'work/phase3'!=dest and root/'work/phase3' not in dest.parents:raise ValueError('Phase 3 scratch only')
    config=activate(load_config(root))
    enc=load_offline_tokenizer(vocabulary)
    previous=read(root/'work/phase2/report.json')
    result={'extraction':{},'synthesis':{},'equivalence':{},'cases':{},'smoke':{}}
    smoke={'case_01','case_12','case_164','case_638','case_641'}
    for q in r.requests:
        if q.source.table!='marketing_requests.csv' and q.case_id not in smoke:continue
        pack=b.build(q)
        fit=measure(render(config,root,EXTRACTION,pack),config,EXTRACTION,enc)
        if q.source.table=='marketing_requests.csv':
            result['extraction'][q.case_id]={'before':previous['extraction_fit'][q.case_id],'after':fit}
        if q.case_id in smoke:result['smoke'][q.case_id]={'extraction':fit,'namespace':q.source.table}
    dest.mkdir(parents=True,exist_ok=True)
    for path in sorted((root/'code/tests/fixtures/m4a').glob('*.response.json')):
        raw=read(path);q=r.request(raw['case_id']);pack=b.build(q)
        wire=encode_response(raw,pack);decoded=decode_response(wire,pack,root)
        old,ov=validate_extraction(raw,pack,root);new,nv=validate_extraction(decoded,pack,root)
        assert raw==decoded and dumps(ov)==dumps(nv) and dumps(old)==dumps(new)
        result['equivalence'][q.case_id]={'before_bytes':len(dumps(raw).encode()),'after_bytes':len(dumps(wire).encode()),
            'before_tokens':len(enc.encode_ordinary(dumps(raw))),'after_tokens':len(enc.encode_ordinary(dumps(wire))),
            'canonical_equal':True,'validation':nv['status']}
    rows=[];samples=sample_plans(r.dataset)
    for original in previous['reviewed']:
        cid=original['case_id'];q=r.request(cid);pack=b.build(q);path=dest/'ledgers'/(cid+'.json')
        write_review(r,q,pack,path)
        auth=root/'work/m2/ledgers/case_01.json' if cid=='case_01' else None
        plan,_,catalog=row_context(r,q,path,auth,b)
        raw=review_response(pack,read(path))
        if auth:
            # Keep the physical capacity unresolved. Only the separate user
            # authority may authorize a conditional plan for this fixture.
            original_capacity=read(root/'code/tests/fixtures/m4a'/(cid+'.response.json'))
            raw['entries'].extend(e for e in original_capacity['entries'] if e['kind']=='capacity')
        compact=encode_response(raw,pack)
        restored=decode_response(compact,pack,root)
        assert restored==raw
        doc,validation,_=process_response(compact,pack,root,{'mode':'replay','fixture':'authored full review'})
        assert doc is not None and (validation['planning_bindings_ready'] or auth),(cid,validation['issues'])
        typed_path=dest/'extracted_replays'/(cid+'.json')
        save(typed_path,doc)
        replay_plan,_,replay_catalog=row_context(r,q,typed_path,auth,b)
        assert (replay_plan['status'],replay_plan['allocations'])==(plan['status'],plan['allocations'])
        path=typed_path
        plan,catalog=replay_plan,replay_catalog
        result.setdefault('full_reviews',{})[cid]={'tokens':len(enc.encode_ordinary(dumps(compact))),
            'utf8_bytes':len(dumps(compact).encode()),'same_decision':True,'validation':validation['status']}
        if cid in {'case_58','case_596','case_638','case_639'}:
            result.setdefault('additional_completed_fixtures',{})[cid]=result['full_reviews'][cid]
        issue=plan['issues']
        case=result['cases'][cid]={'status':plan['status'],'issues':issue,'allocations':plan['allocations'],'unused':plan['unallocated_budget_usd']}
        if cid in {'case_58','case_596','case_638','case_639'}:
            save(dest/'case_reviews'/(cid+'.json'),{'question':q.question,'designs':catalog['comparisons'],
                'permissions':catalog['permissions'],'decision':case,'limits':pack['limit_selections'],
                'creative_sources':[s for s in pack['sources'] if s['table']=='ad_limits' or
                (s['table']=='creative_observations' and 'MAHANAGAR' in str(s['fields']).upper())]})
        if plan['status']=='blocked':continue
        saved=root/'work/phase2'/(cid+'.selection.json')
        if saved.is_file():sel=read(saved)
        else:sel={'case_id':cid,'comparison_ids':list(catalog['comparisons']),'test_design_ids':list(catalog['designs']),
                  'rationale_facts':['budget']+[k for k in catalog['facts'] if '/' in k]+['unused'],'creative':[]}
        for alloc in plan['allocations']:
            ad=alloc['ad_variant_id'];permission=catalog['permissions'].get(ad,{})
            if permission.get('mode')=='crop_only' and not any(s['action']=='apply_authorized_crop' and s['ad_id']==ad for s in sel['creative']):
                sel['creative'].append({'ad_id':ad,'observation_id':permission['crop_observation_ids'][0],'action':'apply_authorized_crop'})
        fit=measure(render(config,root,SYNTHESIS,catalog),config,SYNTHESIS,enc)
        result['synthesis'][cid]={'before':previous['synthesis_fit'].get(cid),'after':fit,'authored_output_tokens':len(enc.encode_ordinary(dumps(sel)))}
        if cid in smoke:result['smoke'][cid]['synthesis']=fit
        row=assemble(q,plan,catalog,sel,synthesis_material(root)[1])
        check=validate_row(row,r,q,path,sel,auth)
        assert check['status'] in ('conditional','passed'),(cid,check)
        case.update(validation=check['status'],matches_previous_allocations=original['allocations']==plan['allocations'] if original['row_status']!='blocked' else None)
        if cid in samples:
            comp=sample_checks(row,samples[cid]);case['sample']={k:v for k,v in comp.items() if k!='metrics'}
        rows.append(row)
    with (dest/'preview_rows.csv').open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=HEADER);w.writeheader();w.writerows(rows)
    assert len(result['extraction'])==500
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--report-dir',type=Path,required=True)
    parser.add_argument('--vocabulary',type=Path,required=True)
    args=parser.parse_args()
    with patch('socket.create_connection',side_effect=AssertionError('offline')) as a,patch('socket.socket.connect',side_effect=AssertionError('offline')) as b:
        result=run(args.report_dir.resolve(),args.vocabulary)
        assert a.call_count+b.call_count==0
        result['provider_requests']=0
        save(args.report_dir/'measurements.json',result)
    print(len(result['extraction']),'scored extractions;',len(result['synthesis']),'reviewed rows;',len(result['equivalence']),'lossless response fixtures')
