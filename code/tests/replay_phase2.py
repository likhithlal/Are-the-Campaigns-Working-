"""Offline authored fixtures only. The production planner never imports this runner."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dataclasses import replace
from decimal import Decimal
import argparse, tempfile,csv
from unittest.mock import patch
from campaign_agent.api_budget import ApiBudget
from campaign_agent.config import load_config
from campaign_agent.loaders import Repository
from campaign_agent.exact_json import dumps
from campaign_agent.models import DataError
from campaign_agent.ledger_validation import strict_loads
from campaign_agent.output_rows import assemble,write_previews
from campaign_agent.row_validation import row_context,validate_row
from campaign_agent.source_packs import SourcePackBuilder
from campaign_agent.comparison_analysis import reference_identity
from campaign_agent.synthesis import synthesis_material,synthesize
from campaign_agent.providers.openai_responses import request_payload,OpenAIResponsesAdapter
from campaign_agent.token_fit import load_offline_tokenizer,measured_fit
from campaign_agent.ledger_extraction import extraction_material
from tests.replay_m4a import FixtureTransport
from tests.phase2_fixtures import REVIEWED,POOLS,write_fixture
from tests.calibration import sample_plans


def sample_checks(row,sample):
    def alloc_key(a):return (a['scope']['scope_id'],a['ad_variant_id'])
    by_key={alloc_key(m):m for m in strict_loads(row['decision_metrics_json'])}
    checks=[]
    for item in sample['decision_metrics_json']:
        if alloc_key(item) not in by_key:
            checks.append({'key':alloc_key(item),'field':'metric','match':False,'issue':'missing candidate metric'});continue
        m=by_key[alloc_key(item)]
        for k in ('primary','secondary'):
            for f in ('name','status','value','operator','limit','meets_limit','numerator','denominator'):
                if f not in item[k]:continue
                actual=m[k].get(f);expect=item[k][f]
                match=actual==expect
                if f=='value' and actual is not None and expect is not None:
                    match=abs(Decimal(actual)-Decimal(expect))<=Decimal('.005')
                checks.append({'key':alloc_key(item),'field':k+'.'+f,'actual':actual,'sample':expect,'match':match})
    actual=sorted((alloc_key(a),a['allocation_usd']) for a in strict_loads(row['allocations_json']))
    expect=sorted((alloc_key(a),a['allocation_usd']) for a in sample['allocations_json'])
    return {'allocation_match':actual==expect,'unused_match':Decimal(row['unallocated_budget_usd'])==sample['unallocated_budget_usd'],
            'metrics':checks,'mismatches':[c for c in checks if not c['match']]}


def run(report_dir,vocabulary):
    r=Repository();b=SourcePackBuilder(r);root=r.root;dest=report_dir.resolve()
    if root/'work/phase2'!=dest and root/'work/phase2' not in dest.parents:raise ValueError('Phase 2 scratch only')
    dest.mkdir(parents=True,exist_ok=True);base=load_config(root,root/'.env.example',environ={})
    rows=[];reviews=[];fits={};schema=synthesis_material(root)[1];fake=0
    samples=sample_plans(r.dataset)
    with tempfile.TemporaryDirectory() as t,patch('socket.socket.connect',side_effect=AssertionError('Offline only')) as network,patch('socket.create_connection',side_effect=AssertionError('Offline only')) as connect:
        enc=load_offline_tokenizer(vocabulary)
        config=replace(base,api_key='isolated-fixture',allow_paid_calls=True,budget_state_path=Path(t)/'isolated.sqlite')
        for n in dict.fromkeys(REVIEWED+POOLS+('596','640','641','190','193')):
            q=r.request('case_'+n);pack=b.build(q);path=dest/'ledgers'/(q.case_id+'.json');write_fixture(r,q,pack,path)
            authority=root/'work/m2/ledgers/case_01.json' if n=='01' else None
            plan,_,catalog=row_context(r,q,path,authority,b)
            pools=[{'key':c.key,'ids':c.operands['delivery_ids'],'primary':c.operands['cpa'],'secondary':c.operands['secondary'],
                    'contributors':[{'delivery_id':m['delivery_id'],'cpa':m['operands']['cpa'],'secondary':m['operands']['secondary']} for m in c.operands['contributors']],
                    'rule':c.operands['pooling_rule']} for c in plan['candidates'] if 'delivery_ids' in c.operands]
            result={'case_id':q.case_id,'execution':'authored offline replay','plan_status':plan['status'],'issues':plan['issues'],
                    'allocations':plan['allocations'],'unused':plan['unallocated_budget_usd'],'pools':pools,'designs':catalog['comparisons'],'permissions':catalog['permissions']}
            reviews.append(result)
            if plan['status']=='blocked':
                result['row_status']='blocked';result['reason']='Unresolved combined treatment evidence' if n!='596' else 'Contaminated household assignment and unresolved transport to the rollout.'
                continue
            selection={'case_id':q.case_id,'rationale_facts':['budget']+[k for k in catalog['facts'] if '/' in k]+['unused'],
                       'creative':[],'comparison_ids':list(catalog['comparisons']),'test_design_ids':list(catalog['designs'])}
            if 'test_shortfall' in catalog['facts']:selection['rationale_facts'].append('test_shortfall')
            if n=='34':
                selection['rationale_facts'] += ['segment:video-segment_443','segment:video-segment_473']
            if n in ('01','34'):
                window=[3000,4000] if n=='01' else [4000,7800]
                oid=next(k for k,v in catalog['observations'].items() if v['window']==window)
                selection['creative'].append({'ad_id':'ad_13','observation_id':oid,'action':'test_as_opening'})
            if n in ('190','193'):
                selection['rationale_facts'].extend(k for k in catalog['facts'] if k.startswith('reference:'))
                oid=next(i for i,v in catalog['observations'].items() if 'ad_105' in v['ads'])
                selection['creative'].append({'ad_id':'ad_105','observation_id':oid,'action':'adapt_peer_composition'})
            if n=='32':
                for a in plan['allocations']:
                    oid=next(k for k,v in catalog['observations'].items() if a['ad_variant_id'] in v['ads'] and v['coverage']=='image_overview')
                    selection['creative'].append({'ad_id':a['ad_variant_id'],'observation_id':oid,'action':'test_framing'})
            for a in plan['allocations']:
                perm=catalog['permissions'].get(a['ad_variant_id'],{})
                if perm.get('mode')=='crop_only':selection['creative'].append({'ad_id':a['ad_variant_id'],'observation_id':perm['crop_observation_ids'][0],'action':'apply_authorized_crop'})
            payload=request_payload(config,*synthesis_material(root),catalog);payload['text']['format']['name']='campaign_recommendation_synthesis'
            fits[q.case_id]=measured_fit(payload,config.max_input_tokens,enc)
            fits[q.case_id]['authored_response_tokens']=len(enc.encode_ordinary(dumps(selection)))
            (dest/(q.case_id+'.selection.json')).write_text(dumps(selection)+'\n')
            transport=FixtureTransport(selection)
            adapter=OpenAIResponsesAdapter(config,transport,ApiBudget(config,isolated=True),mode='replay',token_counter=lambda _:1000)
            args=dict(adapter=adapter,explicit_final_run=True,cache_dir=dest/'cache',trace_dir=dest/'traces')
            selected=synthesize(r,catalog,config,**args);assert selected==synthesize(r,catalog,config,**args)
            fake+=transport.calls
            row=assemble(q,plan,catalog,selected,schema);verdict=validate_row(row,r,q,path,selection,authority)
            result['validation']=verdict
            if verdict['status']=='failed':raise ValueError((q.case_id,verdict))
            rows.append(row);result['row_status']=verdict['status']
            if q.case_id in samples:result['sample']=sample_checks(row,samples[q.case_id])
            if n in ('190','193'):
                selection['rationale_facts'].extend(k for k in catalog['facts'] if k.startswith('reference:'))
                oid=next(i for i,v in catalog['observations'].items() if 'ad_105' in v['ads'])
                selection['creative'].append({'ad_id':'ad_105','observation_id':oid,'action':'adapt_peer_composition'})
            if n=='32':(dest/'offline_response.json').write_text(dumps({'execution':'replay','authored_selection':selected,'validation':verdict})+'\n')
        write_previews(dest/'preview_rows.csv',rows,root)
        assert list(csv.DictReader((dest/'preview_rows.csv').open()))==rows
        extraction={}
        prompt,eschema,_=extraction_material(root)
        for q in r.requests:
            if q.source.table!='marketing_requests.csv':continue
            pack=b.build(q);payload=request_payload(config,prompt,eschema,pack)
            extraction[q.case_id]=measured_fit(payload,config.max_input_tokens,enc)
        refs={q.case_id:[reference_identity(pack,v['delivery_id']) for v in pack['reference_deliveries']] for q in
              (r.request('case_190'),r.request('case_193')) for pack in [b.build(q)]}
        assert network.call_count+connect.call_count==0
        output_fit={p.name.split('.')[0]:len(enc.encode_ordinary(dumps(strict_loads(p.read_text()))))
                    for p in sorted((root/'code/tests/fixtures/m4a').glob('*.response.json'))}
        report={'extraction_fixture_output_tokens':output_fit,'reviewed':reviews,'references':refs,'preview_rows':len(rows),'fake_dispatches':fake,'real_socket_attempts':0,'real_provider_requests':0,
                'synthesis_fit':fits,'extraction_fit':extraction,'actual_live_quality':'untested'}
        (dest/'report.json').write_text(dumps(report)+'\n')
        print('Preview rows',len(rows),'reviewed',len(reviews),'fake dispatches',fake,'real sockets',network.call_count+connect.call_count)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--report-dir',type=Path,required=True);parser.add_argument('--vocabulary',type=Path,required=True)
    args=parser.parse_args();run(args.report_dir,args.vocabulary)
