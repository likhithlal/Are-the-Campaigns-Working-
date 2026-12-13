"""Explicit offline fixture runner; never imported or substituted by production."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dataclasses import replace
from unittest.mock import patch
import argparse
import tempfile
from campaign_agent.api_budget import ApiBudget
from campaign_agent.config import load_config
from campaign_agent.exact_json import dumps
from campaign_agent.ledger_extraction import extract_ledger
from campaign_agent.ledger_validation import strict_loads,plain_value
from campaign_agent.loaders import Repository
from campaign_agent.models import DataError
from campaign_agent.planning import plan_case
from campaign_agent.providers.openai_responses import OpenAIResponsesAdapter,ReplayTransport
from campaign_agent.source_packs import SourcePackBuilder
from tests.m4a_fixtures import CASES,CREATIVE_CASES,write_ledgers,reviewed_response,creative_response


class FixtureTransport(ReplayTransport):
    def __init__(self,raw):self.raw=raw;self.calls=0;self.network_attempts=0
    def send(self,payload,**kwargs):
        self.calls+=1
        return {'id':'offline_fixture_response','status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':dumps(self.raw)}]}],
                'usage':None}


def run(report_dir):
    repo=Repository();builder=SourcePackBuilder(repo);report_dir=Path(report_dir).resolve();report_dir.mkdir(parents=True,exist_ok=True)
    oracle_dir=report_dir/'reviewed_oracles';write_ledgers(repo,oracle_dir)
    fixture_dir=repo.root/'code/tests/fixtures/m4a';fixture_dir.mkdir(parents=True,exist_ok=True)
    cases=[];proof={'real_provider_requests':0,'socket_connect_attempts':0,'real_budget_touched':False,'fake_transport_calls':0}
    # The actual user .env is never used in this explicit runner.
    base=load_config(repo.root,repo.root/'.env.example',environ={})
    with tempfile.TemporaryDirectory(prefix='m4a_replay_') as temporary:
        isolated=Path(temporary)
        config=replace(base,api_key='OFFLINE_REPLAY_MARKER_ONLY',allow_paid_calls=True,budget_state_path=isolated/'api_budget.sqlite')
        with patch('socket.create_connection',side_effect=AssertionError('No real network permitted')) as connect,patch('socket.socket.connect',side_effect=AssertionError('No real network permitted')) as socket_connect:
            for cid in CASES+CREATIVE_CASES:
                pack=builder.build(repo.request(cid))
                raw=reviewed_response(pack,strict_loads((oracle_dir/(cid+'.json')).read_text())) if cid in CASES else creative_response(pack)
                (fixture_dir/(cid+'.response.json')).write_text(dumps(raw)+'\n',encoding='utf-8')
                (report_dir/(cid+'.sources.json')).write_text(dumps(pack)+'\n',encoding='utf-8')
                transport=FixtureTransport(raw)
                adapter=OpenAIResponsesAdapter(config,transport,ApiBudget(config,isolated=True),mode='replay',token_counter=lambda payload:1000)
                document,report=extract_ledger(repo,pack,config,adapter=adapter,cache_dir=report_dir/'cache',trace_dir=report_dir/'traces',explicit_final_run=True)
                path=report_dir/(cid+'.ledger.json')
                if document is not None:path.write_text(dumps(document)+'\n',encoding='utf-8')
                (report_dir/(cid+'.validation.json')).write_text(dumps(report['validation'])+'\n',encoding='utf-8')
                cached,repeat=extract_ledger(repo,pack,config,adapter=adapter,cache_dir=report_dir/'cache',trace_dir=report_dir/'traces',explicit_final_run=True)
                assert dumps(cached)==dumps(document),'Canonical cache read changed the ledger'
                row={'case_id':cid,'execution':'replay','validation':report['validation']['status'],
                     'source_supported':report['validation']['source_supported'],'cache_hit_equal':repeat['execution']=='cache',
                     'actual_extraction_quality':'not tested; authored fixtures verify processing only',
                     'response_size_utf8_bytes':len(dumps(raw).encode('utf-8')),'future_output_token_fit':'not verified by replay token counter'}
                if cid in CASES:
                    expected=plan_case(repo,repo.request(cid),oracle_dir/(cid+'.json'))
                    conditional=oracle_dir/(cid+'.json') if any(k.startswith('conditional:') for k in strict_loads((oracle_dir/(cid+'.json')).read_text())['facts']) else None
                    generated=plan_case(repo,repo.request(cid),path,conditional)
                    (report_dir/(cid+'.plan.json')).write_text(dumps(generated)+'\n',encoding='utf-8')
                    row.update(plan_status=generated['status'],reviewed_plan_status=expected['status'],
                               allocation_match=generated['allocations']==expected['allocations'],
                               unallocated_match=generated['unallocated_budget_usd']==expected['unallocated_budget_usd'],
                               scoped_conditional_input=conditional is not None,
                               exact_metric_operands_match=dumps([c.operands for c in generated['candidates']])==dumps([c.operands for c in expected['candidates']]))
                    if conditional is not None:
                        try:
                            no_exception=plan_case(repo,repo.request(cid),path)
                            without_status=no_exception['status']
                        except DataError:
                            without_status='blocked'
                        row['without_separate_authority']=without_status
                        assert generated['status']=='conditional' and without_status=='blocked'
                    assert row['allocation_match'] and row['unallocated_match'] and row['exact_metric_operands_match']
                else:
                    value=plain_value(document['entries'][0].value)
                    row['source_backed_interpretation']=value
                    row['planning_status']='blocked; creative/design-only fixture does not assert full funding semantics'
                cases.append(row);proof['fake_transport_calls']+=transport.calls
            proof['socket_connect_attempts']=connect.call_count+socket_connect.call_count
            assert proof['socket_connect_attempts']==0
        import sqlite3
        from contextlib import closing
        if config.budget_state_path.is_file():
            with closing(sqlite3.connect(config.budget_state_path)) as db:
                proof['isolated_attempt_rows']=db.execute('SELECT COUNT(*) FROM api_attempts').fetchone()[0]
                proof['isolated_unknown_usage_rows']=db.execute("SELECT COUNT(*) FROM api_attempts WHERE accounting_status='uncertain'").fetchone()[0]
        else:
            proof['isolated_attempt_rows']=0;proof['isolated_unknown_usage_rows']=0
    report={'execution':'offline replay','cases':cases,'network_proof':proof,
            'live_extraction_quality':'untested','token_count_method':'synthetic fixture counter, not evidence of real model input/output fit',
            'source_disagreements':['The reviewed numeric value two unresolved checkouts is spelled as a word in cases 642/643. Narrow word-number support now proves it directly instead of borrowing the unrelated 2% threshold.',
                                    'Cases 638/639 and 640/641 fixtures supply creative/design facts only. Missing funding interpretation stays unresolved; these are not generated allocation successes.'],
            'live_smoke_test':'Live extraction testing pending explicit user authorization and manual API-key configuration.'}
    (report_dir/'replay_report.json').write_text(dumps(report)+'\n',encoding='utf-8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--report-dir',type=Path,required=True)
    args=parser.parse_args();result=run(args.report_dir)
    print(dumps({'replayed_cases':len(result['cases']),'network_proof':result['network_proof']}))
