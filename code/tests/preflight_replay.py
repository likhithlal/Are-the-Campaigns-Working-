"""Demonstrate the checkpoint and real local tokenizer with an explicitly simulated bill."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from dataclasses import replace
import argparse
import sqlite3
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from campaign_agent.api_budget import ApiBudget
from campaign_agent.batch import Batch,read,save
from campaign_agent.config import load_config
from campaign_agent.loaders import Repository
from campaign_agent.preflight_wire import encode_response
from campaign_agent.providers.openai_responses import OpenAIResponsesAdapter
from campaign_agent.source_packs import SourcePackBuilder
from campaign_agent.stage_policy import activate
from tests.test_phase3 import RecordedTransport


def demonstrate(vocab):
    repo=Repository()
    base=load_config(repo.root,repo.root/'.env.example',environ={})
    cid='case_82'
    pack=SourcePackBuilder(repo).build(repo.request(cid))
    raw=read(repo.root/'code/tests/fixtures/m4a'/(cid+'.response.json'))
    sel=read(repo.root/'work/phase2'/(cid+'.selection.json'))
    with TemporaryDirectory() as account, TemporaryDirectory(dir=repo.root/'work') as stages,patch('socket.socket.connect',side_effect=AssertionError('offline')) as sock,patch('socket.create_connection',side_effect=AssertionError('offline')) as net:
        config=activate(replace(base,allow_paid_calls=True,api_key='offline-placeholder',budget_state_path=Path(account)/'wallet.sqlite'))
        attempts=[]
        for responses in ([encode_response(raw,pack),sel],[]):
            fake=RecordedTransport(responses)
            adapter=OpenAIResponsesAdapter(config,fake,ApiBudget(config,isolated=True),mode='replay',vocabulary=vocab)
            manifest=Batch(repo,config,stages,adapter).run([cid],execute=True,explicit=True)
            status=manifest['cases'][cid]['status']
            assert status=='passed',(status,manifest['cases'][cid].get('reason'))
            attempts.append(fake.calls)
        with sqlite3.connect(config.budget_state_path) as db:
            db.row_factory=sqlite3.Row
            bills=[dict(row) for row in db.execute('SELECT attempt_id,stage,reserved_usd,reported_cost_usd,accounting_status FROM api_attempts ORDER BY attempt_id')]
        assert attempts==[2,0] and sock.call_count+net.call_count==0
        return {'case_id':cid,'execution':'authored replay with simulated complete bills and a verified local tokenizer',
                'scored_manifest_count':len(manifest['scored_ids']),'case':manifest['cases'][cid],
                'fake_attempts_initial_and_restart':attempts,'isolated_simulated_accounting':bills,
                'provider_requests':0,'socket_connect_attempts':sock.call_count+net.call_count}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--vocabulary',type=Path,required=True);args=parser.parse_args()
    save(Path(__file__).resolve().parents[2]/'work/phase3/fake_resume.json',demonstrate(args.vocabulary))
