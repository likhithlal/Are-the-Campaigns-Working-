"""Offline Phase 3 reproducibility and workload report. No calls, cache writes or wallet mutations."""
import csv
import sys
import math
import sqlite3
from collections import Counter
from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path
from statistics import median,mean
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from campaign_agent.batch import read,save,file_hash
from campaign_agent.loaders import Repository
from campaign_agent.config import load_config
from campaign_agent.exact_json import dumps
from campaign_agent.source_packs import SourcePackBuilder
from campaign_agent.evidence_construction import construct
from campaign_agent.semantic_schema import schema,VERSION
from campaign_agent.semantic_extraction import process_response
from campaign_agent.preflight_wire import render,encode_response
from campaign_agent.citation_registry import diagnose_legacy
from campaign_agent.extraction_review import process_response as v4
from campaign_agent.providers.openai_responses import parse_response
from campaign_agent.stage_policy import activate,measure,EXTRACTION,SYNTHESIS
from campaign_agent.token_fit import load_offline_tokenizer
from campaign_agent.row_validation import row_context,validate_row
from campaign_agent.output_rows import HEADER,assemble
from campaign_agent.synthesis import synthesis_material
from tests.semantic_fixtures import selections
from tests.replay_phase2 import sample_checks
from tests.calibration import sample_plans


def fields(x):
    if isinstance(x,list):return sum(map(fields,x))
    if isinstance(x,dict):return len(x)+sum(map(fields,x.values()))
    return 0


def distribution(xs):
    xs=list(xs)
    return dict(median=str(median(xs)),maximum=max(xs),mean=str(round(mean(xs),3)))


def audit(vocab):
    r=Repository();b=SourcePackBuilder(r);base=r.root/'work/phase3';dest=base/'semantic_v5'
    c=activate(load_config(r.root,environ={}))
    assert not c.allow_paid_calls
    assert file_hash(c.budget_state_path)==(dest/'wallet.sha').read_text().split()[0]
    assert read(base/'inputs_before.json')=={str(p.relative_to(r.root)):file_hash(p) for p in r.dataset.rglob('*') if p.is_file()}
    with sqlite3.connect(c.budget_state_path.as_uri()+'?mode=ro',uri=True) as db:
        bills=db.execute('select accounting_status,reported_cost_usd from api_attempts').fetchall()
    assert len(bills)==3 and all(v=='reported' for v,_ in bills)
    spent=sum(D(s) for _,s in bills);assert spent==D('0.0631518')
    tok=load_offline_tokenizer(vocab)
    def count(obj):return len(tok.encode_ordinary(obj if isinstance(obj,str) else dumps(obj)))
    def fit(pack,stage,config=c):
        wire=render(config,r.root,stage,pack)
        return dict(measure(wire,config,stage,tok),schema=count(wire['text']['format']['schema']),
                    prompt=count(wire['input'][0]['content'][0]['text']))
    prior=read(base/'citations/measurements.json')
    legacy=replace(c,semantic_v5=False)
    failures=[]
    for directory in ('live','corrected'):
        for path in sorted((base/directory/'traces').rglob('*.live.*.json')):
            trace=read(path);wire=parse_response(trace['raw_response'])
            p=b.build(r.request(trace['case_id']))
            if directory=='live':
                diagnostic=diagnose_legacy(wire,p)
                assert diagnostic['issues']==read(base/'citations'/('failure_'+str(trace['attempt'])+'.json'))['issues']
            else:
                _,diagnostic,_=v4(wire,p,r.root,{})
                assert diagnostic['issues']==trace['validation']['issues']
            doc,report,_=process_response(wire,p,r.root,{})
            assert not doc and not report['schema_valid']
            failures.append(dict(file=str(path.relative_to(base)),sha256=file_hash(path),prior=diagnostic,v5=report))
    assert len(failures)==3
    save(dest/'archived_failures.json',failures)
    samples=sample_plans(r.dataset);reviews={};rows=[];old=base/'citations'
    for cid,previous in prior['cases'].items():
        q=r.request(cid);p=b.build(q);e=construct(p)
        w=selections(p,read(old/'ledgers'/(cid+'.json')))
        w4=encode_response(read(old/'extracted_replays'/(cid+'.json'))['raw_extraction'],p)
        save(dest/'synthetic'/(cid+'.json'),w)
        if cid=='case_01':
            save(dest/'case_01.evidence.json',e)
            save(dest/'case_01.schema.json',schema(e))
            save(dest/'case_01.request.json',render(c,r.root,EXTRACTION,p))
        doc,report,_=process_response(w,p,r.root,dict(mode='replay',version=VERSION))
        assert doc,(cid,report)
        path=dest/'ledgers'/(cid+'.json')
        save(path,doc)
        auth=base/'capacity_authority.json' if cid=='case_01' else None
        plan,_,catalog=row_context(r,q,path,auth,b)
        assert plan['status']==previous['status'] and plan['allocations']==previous['allocations'] and plan['unallocated_budget_usd']==previous['unused'],cid
        path_sel=r.root/'work/phase2'/(cid+'.selection.json')
        sel=read(path_sel) if path_sel.exists() else dict(case_id=cid,comparison_ids=list(catalog['comparisons']),
             test_design_ids=list(catalog['designs']),rationale_facts=['budget']+[k for k in catalog['facts'] if '/' in k]+['unused'],creative=[])
        sel['test_design_ids']=list(catalog['designs'])
        removed=[x for x in sel['rationale_facts'] if x not in catalog['facts']]
        for key in removed:
            assert any(not d['eligible'] and key.split(':')[-1]==d['scope_id']+'/'+d['ad_id'] for d in e['inventory']['deliveries'].values()),key
            sel['rationale_facts'].remove(key)
        for a in plan['allocations']:
            ad=a['ad_variant_id'];perm=catalog['permissions'].get(ad,{})
            if perm.get('mode')=='crop_only' and not any(t['action']=='apply_authorized_crop' and t['ad_id']==ad for t in sel['creative']):
                sel['creative'].append(dict(ad_id=ad,action='apply_authorized_crop',observation_id=perm['crop_observation_ids'][0]))
        row=assemble(q,plan,catalog,sel,synthesis_material(r.root)[1])
        check=validate_row(row,r,q,path,sel,auth)
        assert check['status'] in ('passed','conditional'),(cid,check)
        rows.append(row)
        reviews[cid]=dict(removed_ineligible_rationale=removed,status=plan['status'],allocations=plan['allocations'],unused=plan['unallocated_budget_usd'],
            validation=check['status'],comparison=catalog['comparisons'],extraction=fit(p,EXTRACTION),
            synthesis=fit(catalog,SYNTHESIS),synthesis_output=count(sel),v4_tokens=count(w4),v5_tokens=count(w),
            v4_fields=fields(w4),v5_fields=fields(w),namespace=q.source.table)
        if cid in samples:
            comp=sample_checks(row,samples[cid]);reviews[cid]['sample']=comp
            assert comp['allocation_match'] and comp['unused_match'] and not comp['mismatches'],(cid,comp['mismatches'])
        if cid=='case_164':
            assert any(x.operands.get('qualifying_outcomes')==23 for x in plan['candidates'])
        if cid in ('case_640','case_641'):
            assert ('CTA' in next(v for k,v in plan['ledger']['facts'].items() if k.startswith('comparison:')).value['varied'])==(cid=='case_641')
    assert len(reviews)==28
    with (dest/'preview_rows.csv').open('w',newline='',encoding='utf8') as f:
        writer=csv.DictWriter(f,fieldnames=HEADER);writer.writeheader();writer.writerows(rows)
    save(dest/'reviews.json',reviews)
    output=math.ceil(mean(v['v5_tokens'] for v in reviews.values())*1.25)
    syn=math.ceil(mean(v['synthesis_output'] for v in reviews.values())*1.25)
    complexity={};flags=Counter();cats=Counter()
    for q in r.requests:
        if q.source.table!='marketing_requests.csv':continue
        assert q.case_id not in complexity
        p=b.build(q);e=construct(p);tasks=e['tasks']
        counts=Counter(tasks.values());cats.update(counts.keys())
        reasons=list(e["hazards"])
        if any(a['state']=='unresolved' for a in e['capacities'].values()):reasons.append('unknown_capacity_units')
        if any(len(s['definitions'])>1 for s in e['streams'].values()):reasons.append('multiple_definitions')
        if any(len(s['secondary_days'])>1 for s in e['streams'].values()):reasons.append('multiple_secondary_windows')
        if any(not s['definitions'] or not s['secondary_days'] for i,s in e['streams'].items() if 'delivery:'+i in tasks):reasons.append('missing_stream')
        if p['missing_evidence']:reasons.append('missing_evidence')
        if e['visual_approval']:
            reasons.append('visual_approval_review')
        if any(s['fields']['count'] is None for s in p['sources'] if s['table']=='outcome_reports' and
               s['fields']['delivery_id'] in e['inventory']['deliveries']):reasons.append('pending_primary_in_history')
        if any(s['fields']['numerator'] is None for s in p['sources'] if s['table']=='secondary_reports' and
               s['fields']['delivery_id'] in e['inventory']['deliveries']):reasons.append('pending_secondary_in_history')
        flags.update(reasons)
        complexity[q.case_id]=dict(pack_hash=p['pack_hash'],tasks=tasks,categories=counts,
            facts_by_table=Counter(x['table'] for x in e['records'].values()),active_limits=e['active_limits'],
            source_pack='work/phase3/citations/coverage/source_packs/'+q.case_id+'.json',
            capacities=e['capacities'],groups=e['groups'],designs=e['comparisons'],flags=reasons,
            unresolved=e['hazards'],interpretation='unassessed',requires_call=bool(tasks),v4=fit(p,EXTRACTION,legacy),
            v5=fit(p,EXTRACTION),fixture_projection_output=output)
    assert len(complexity)==500
    save(dest/'complexity.json',complexity)
    summary=dict(scored=len(complexity),no_call=sum(not x['requires_call'] for x in complexity.values()),
                 flags=flags,cases_by_category=cats,spend_history=spent,live_requests=0,
                 statuses=Counter(v['status'] for v in reviews.values()))
    for version in ('v4','v5'):
        summary[version]={k:distribution(v[version][k] for v in complexity.values())
                          for k in ('prompt','schema','estimated_input_tokens','utf8_bytes')}
        for k in ('tokens','fields'):summary[version][k]=distribution(v[version+'_'+k] for v in reviews.values())
        summary[version]['fit']=sum(v[version]['fits'] for v in complexity.values())
    summary['synthesis_fit']=sum(v['synthesis']['fits'] for v in reviews.values())
    summary['synthesis_input']=distribution(v['synthesis']['estimated_input_tokens'] for v in reviews.values())
    def cost(i,o):return (D(str(i))*c.input_price_per_million+o*c.output_price_per_million)/D(1000000)
    extract=cost(sum(v['v5']['estimated_input_tokens'] for v in complexity.values()),output*500)
    synthesis=cost(sum(D(v['synthesis']['estimated_input_tokens']) for v in reviews.values())*500/28,syn*500)
    extra=sum(cost(v['extraction']['estimated_input_tokens']+v['synthesis']['estimated_input_tokens'],output+syn)
              for key,v in reviews.items() if key in prior['smoke'] and v['namespace']!='marketing_requests.csv')
    future=extract+synthesis+extra
    summary.update(extraction=extract,synthesis=synthesis,extra_samples=extra,repairs=future*D('.05'),
                   forecast_total=spent+future*D('1.05'),output_allowance_forecast=[output,syn])
    save(dest/'summary.json',summary)
    print(dumps(summary))


if __name__=='__main__':
    with patch('socket.socket.connect',side_effect=AssertionError('offline')) as network:
        audit(sys.argv[1])
        network.assert_not_called()
