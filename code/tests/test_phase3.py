"""Offline wire, guard and restart integration. Fake bills always use temporary state."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sqlite3
from tempfile import TemporaryDirectory
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from contextlib import ExitStack
from unittest import TestCase
from unittest.mock import patch

from campaign_agent.batch import Batch, save, read, publish_checked
from campaign_agent.config import load_config
from campaign_agent.api_budget import ApiBudget
from campaign_agent.exact_json import dumps
from campaign_agent.preflight_wire import encode_response, decode_response, model_sources, render
from campaign_agent.stage_policy import activate, measure, reservation, EXTRACTION, SYNTHESIS
from campaign_agent.providers.openai_responses import OpenAIResponsesAdapter, ReplayTransport, ProviderError
from campaign_agent.loaders import Repository
from campaign_agent.source_packs import SourcePackBuilder,content_hash
from campaign_agent.models import DataError


class CountingFixture:
    def encode_ordinary(self,text):
        return range(len(text.encode())//4)


class RecordedTransport(ReplayTransport):
    def __init__(self,responses):
        self.responses=iter(responses)
        self.calls=0
    def send(self,payload,**kwargs):
        self.calls+=1
        answer=next(self.responses)
        if isinstance(answer,BaseException):raise answer
        if 'status' in answer:return answer
        return {'id':'offline-'+str(self.calls),'status':'completed',
                'usage':{'input_tokens':8000,'output_tokens':1000,'input_tokens_details':{'cached_tokens':0}},
                'output':[{'type':'message','content':[{'type':'output_text','text':dumps(answer)}]}]}


class PhaseThree(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo=Repository()
        cls.pack=SourcePackBuilder(cls.repo).build(cls.repo.request('case_164'))
        cls.raw=read(cls.repo.root/'code/tests/fixtures/m4a/case_164.response.json')
        cls.wire=encode_response(cls.raw,cls.pack)
        cls.selection=read(cls.repo.root/'work/phase2/case_164.selection.json')

    def setUp(self):
        stack=self.enterContext(ExitStack())
        tmp=Path(stack.enter_context(TemporaryDirectory()))
        self.state=Path(stack.enter_context(TemporaryDirectory(dir=self.repo.root/'work')))
        self.wallet=tmp/'isolated.sqlite'
        base=load_config(self.repo.root,self.repo.root/'.env.example',environ={})
        self.base=base
        self.config=activate(replace(base,semantic_v5=False,allow_paid_calls=True,api_key='isolated-test',budget_state_path=self.wallet))
        self.connect=stack.enter_context(patch('socket.socket.connect',side_effect=AssertionError('offline')))
        self.connect2=stack.enter_context(patch('socket.create_connection',side_effect=AssertionError('offline')))
        stack.enter_context(patch('campaign_agent.token_fit.load_offline_tokenizer',return_value=CountingFixture()))

    def tearDown(self):
        self.assertEqual(self.connect.call_count+self.connect2.call_count,0)

    def runner(self,responses):
        t=RecordedTransport(responses);a=OpenAIResponsesAdapter(self.config,t,ApiBudget(self.config,isolated=True),mode='replay',vocabulary='simulated')
        return t,Batch(self.repo,self.config,self.state,a)

    def test_manifest_keeps_scored_set_and_restart_does_not_dispatch(self):
        t,b=self.runner([self.wire,self.selection])
        m=b.run(['case_164'],execute=True,explicit=True)
        self.assertEqual(len(set(m['scored_ids'])),500)
        state=m['cases']['case_164']
        self.assertEqual(state['status'],'passed',state.get('reason'))
        self.assertEqual(set(state['stages']),{'sources','extraction','validation','planning','synthesis','row'})
        self.assertEqual(t.calls,2)
        t,b=self.runner([])
        self.assertEqual(b.run(['case_164'],execute=True,explicit=True)['cases']['case_164'],state)
        self.assertEqual(t.calls,0)
        with self.assertRaises(DataError):b.publish(self.state/'never.csv')

    def test_resume_after_planning_checkpoint(self):
        from campaign_agent import batch
        original=batch.save
        def crash(path,obj):
            original(path,obj)
            if path.name=='manifest.json' and obj['cases']['case_164']['status']=='checkpointed' and 'planning' in obj['cases']['case_164']['stages']:
                raise KeyboardInterrupt
        t,b=self.runner([self.wire])
        with patch.object(batch,'save',side_effect=crash),self.assertRaises(KeyboardInterrupt):
            b.run(['case_164'],execute=True,explicit=True)
        self.assertEqual(t.calls,1)
        t,b=self.runner([self.selection])
        self.assertEqual(b.run(['case_164'],execute=True,explicit=True)['cases']['case_164']['status'],'passed')
        self.assertEqual(t.calls,1)

    def test_no_repeat_after_uncertain_bill(self):
        t,b=self.runner([ProviderError('timeout','uncertain')])
        m=b.run(['case_164','case_82'],execute=True,explicit=True)
        self.assertEqual(m['cases']['case_164']['status'],'accounting_hold')
        self.assertEqual(m['cases']['case_82']['status'],'not_started')
        with self.assertRaisesRegex(DataError,'hold'):b.run(['case_164'],execute=True,explicit=True)
        self.assertEqual(t.calls,1)

    def test_crash_after_dispatch_cannot_repeat(self):
        t,b=self.runner([KeyboardInterrupt()])
        with self.assertRaises(KeyboardInterrupt):b.run(['case_164'],execute=True,explicit=True)
        self.assertEqual(read(self.state/'manifest.json')['cases']['case_164']['status'],'in_flight')
        with self.assertRaisesRegex(DataError,'hold'):b.run(['case_164'],execute=True,explicit=True)
        self.assertEqual(t.calls,1)

    def test_settled_spend_and_exhaustion_preserve_completed_row(self):
        self.config=replace(self.config,max_budget_usd=Decimal('.36'))
        t,b=self.runner([self.wire,self.selection])
        m=b.run(['case_164','case_82'],execute=True,explicit=True)
        self.assertEqual(m['cases']['case_164']['status'],'passed')
        self.assertEqual(m['cases']['case_82']['status'],'accounting_hold')
        self.assertEqual(t.calls,2)
        with sqlite3.connect(self.wallet) as db:
            rows=db.execute('SELECT reserved_usd,reported_cost_usd FROM api_attempts ORDER BY attempt_id').fetchall()
        self.assertEqual([Decimal(v[0]) for v in rows],[reservation(self.config,s) for s in (EXTRACTION,SYNTHESIS)])
        self.assertEqual(sum(Decimal(v[1]) for v in rows),Decimal('.021'))

    def test_incomplete_retained_and_no_repair(self):
        t,b=self.runner([{'status':'incomplete','usage':{'input_tokens':4,'output_tokens':2,'input_tokens_details':{'cached_tokens':0}}}])
        m=b.run(['case_164'],execute=True,explicit=True)
        self.assertEqual(m['cases']['case_164']['status'],'blocked')
        self.assertIn('incomplete',m['cases']['case_164']['reason'])
        self.assertEqual(t.calls,1)

    def test_bounded_repair_and_digest_mismatch(self):
        t,b=self.runner([{},self.wire,self.selection])
        state=b.run(['case_164'],execute=True,explicit=True)['cases']['case_164']
        self.assertEqual(state['status'],'passed',state.get('reason'))
        self.assertEqual(t.calls,3)
        path=self.state/'cases/case_164/row.json'
        path.write_text('{}')
        with self.assertRaisesRegex(DataError,'Corrupt checkpoint'):b.run(['case_164'],execute=True,explicit=True)

    def test_seal_precedes_dispatch_and_wallet(self):
        a=OpenAIResponsesAdapter(self.config,vocabulary='simulated')
        with self.assertRaisesRegex(ProviderError,'authorization'):a.dispatch('case_164',{},explicit_final_run=True)
        self.assertFalse(self.wallet.exists())
        self.assertEqual(a.transport.network_attempts,0)

    def test_stage_fit_counts_complete_messages_and_separate_bytes(self):
        wire=render(self.config,self.repo.root,EXTRACTION,self.pack)
        self.assertTrue(measure(wire,self.config,EXTRACTION,CountingFixture())['fits'])
        mismatch=dict(wire,max_output_tokens=1024)
        self.assertFalse(measure(mismatch,self.config,EXTRACTION,CountingFixture())['fits'])
        long=dict(wire,input='A'*150000)
        result=measure(long,self.config,EXTRACTION,CountingFixture())
        self.assertFalse(result['transport_fit']);self.assertFalse(result['application_input_fit'])
        self.assertTrue(result['estimated_model_fit'])
        with self.assertRaisesRegex(DataError,'Custom legacy'):activate(replace(self.base,max_input_tokens=20))

    def test_all_fields_reconstructed_including_alternatives(self):
        sources={(r['table'],r['source_id']):r for r in self.pack['sources']}
        for table in model_sources(self.pack)['source_tables']:
            for values in table['rows']:
                record=dict(zip(table['columns'],values))|table.get('constant_fields',{})
                record.update({k:record[v] for k,v in table.get('column_aliases',{}).items()})
                source=sources.pop((table['table'],record['source_id']))
                if table['table']=='task_contract':
                    ranges=table['source_ranges']['text']
                    self.assertEqual(record['text'],'\n'.join(source['fields']['text'][a:b] for a,b in ranges))
                    self.assertIn('Leave unsupported spending unallocated',record['text'])
                    self.assertIn('evidence_refs_json',record['text'])
                else:self.assertEqual({k:record[k] for k in source['fields']},source['fields'])
        self.assertFalse(sources)
        self.assertEqual(decode_response(self.wire,self.pack,self.repo.root),self.raw)
        broken=deepcopy(self.wire);broken['entries'][0]['sources']=[-1]
        with self.assertRaisesRegex(DataError,'citation index'):decode_response(broken,self.pack,self.repo.root)

    def test_reserved_payload_cannot_be_exchanged(self):
        t,b=self.runner([])
        wallet=b.adapter.budget
        receipt=wallet.reserve_attempt('a',explicit_final_run=True,stage=EXTRACTION,mode='replay',payload_digest=content_hash('reviewed'))
        with self.assertRaisesRegex(DataError,'Invalid'):wallet.claim_dispatch(receipt,content_hash('different'))
        with self.assertRaisesRegex(DataError,'Unresolved'):wallet.reserve_attempt('b',explicit_final_run=True,stage=EXTRACTION,mode='replay',payload_digest='a'*64)

    def test_atomic_publication_refuses_incomplete_or_duplicate_without_touching_destination(self):
        path=self.state/'preview.csv';path.write_text('previous')
        for ids,rows in [(['id']*500,[]),([str(i) for i in range(500)],[])]:
            with self.assertRaises(DataError):publish_checked(path,ids,rows)
            self.assertEqual(path.read_text(),'previous')

    def test_four_reviewed_cases_validate_through_compact_extraction(self):
        from tests.phase3_fixtures import write_review,review_response
        from campaign_agent.ledger_validation import validate_extraction
        from campaign_agent.row_validation import row_context,validate_row
        from campaign_agent.synthesis import synthesis_material
        from campaign_agent.output_rows import assemble
        b=SourcePackBuilder(self.repo)
        for n,expected,status in [('58',120,'optimal'),('638',150,'qualified'),('639',0,'optimal'),('596',160,'qualified')]:
            with self.subTest(case=n):
                q=self.repo.request('case_'+n);pack=b.build(q);path=self.state/(q.case_id+'.json')
                write_review(self.repo,q,pack,path)
                raw=review_response(pack,read(path))
                doc,validation=validate_extraction(decode_response(encode_response(raw,pack),pack,self.repo.root),pack,self.repo.root,{'mode':'replay'})
                self.assertEqual(validation['status'],'valid',validation['issues'])
                save(path,doc)
                plan,_,cat=row_context(self.repo,q,path,None,b)
                self.assertEqual(plan['status'],status)
                self.assertEqual(sum(a['allocation_usd'] for a in plan['allocations']),expected)
                sel={'case_id':q.case_id,'rationale_facts':['budget','unused'],'test_design_ids':list(cat['designs']),
                     'comparison_ids':list(cat['comparisons']),'creative':[]}
                for alloc in plan['allocations']:
                    ad=alloc['ad_variant_id']
                    if cat['permissions'].get(ad,{}).get('mode')=='crop_only':
                        sel['creative'].append({'action':'apply_authorized_crop','observation_id':cat['permissions'][ad]['crop_observation_ids'][0],'ad_id':ad})
                row=assemble(q,plan,cat,sel,synthesis_material(self.repo.root)[1])
                self.assertEqual(validate_row(row,self.repo,q,path,sel)['status'],'passed')
                if n=='596':
                    self.assertIsNone(cat['comparisons']['ab-test_596']['arm_results'][1]['qualifying_outcomes'])
                    self.assertEqual(len(sel['test_design_ids']),1)
                if n=='638':
                    sel['creative']=[]
                    with self.assertRaisesRegex(DataError,'crop'):assemble(q,plan,cat,sel,synthesis_material(self.repo.root)[1])

    def test_incomplete_booking_review_cannot_authorize_incumbent(self):
        from tests.phase3_fixtures import write_review,review_response
        from campaign_agent.ledger_validation import validate_extraction
        q=self.repo.request('case_596');pack=SourcePackBuilder(self.repo).build(q);path=self.state/'review.json'
        write_review(self.repo,q,pack,path);review=read(path)
        design=next(f for k,f in review['facts'].items() if k.startswith('comparison:'))
        design['value']['booking_basis'].pop('delivery_579')
        _,validation=validate_extraction(review_response(pack,review),pack,self.repo.root)
        self.assertEqual(validation['status'],'invalid')

    def test_restart_after_settlement_and_cache_write_uses_only_validated_cache(self):
        from campaign_agent import batch
        real=batch.extract_ledger
        def after_cache(*args,**kwargs):
            real(*args,**kwargs)
            raise KeyboardInterrupt
        t,b=self.runner([self.wire])
        with patch.object(batch,'extract_ledger',side_effect=after_cache),self.assertRaises(KeyboardInterrupt):
            b.run(['case_164'],execute=True,explicit=True)
        self.assertEqual(t.calls,1)
        t,b=self.runner([self.selection])
        state=b.run(['case_164'],execute=True,explicit=True)['cases']['case_164']
        self.assertEqual(state['status'],'passed',state.get('reason'))
        self.assertEqual(state['stages']['extraction']['execution'],'cache')
        self.assertEqual(t.calls,1)

    def test_non_text_payload_cannot_obtain_pricing_reservation(self):
        t,b=self.runner([])
        payload=render(self.config,self.repo.root,EXTRACTION,self.pack)
        payload['tools']=[{'type':'file_search'}]
        with self.assertRaisesRegex(DataError,'pricing policy'):
            b.adapter.dispatch('case_164',payload,explicit_final_run=True)
        self.assertEqual(t.calls,0)
        self.assertFalse(self.wallet.exists())

    def test_registered_patch_through_adapter_preserves_ledger(self):
        first=deepcopy(self.wire)
        first['entries'][0]['applies_to']['ad_id']='unrelated'
        patch_wire=encode_response({**self.raw,'entries':self.raw['entries'][:1]},self.pack)
        transport,batch=self.runner([first,patch_wire,self.selection])
        state=batch.run(['case_164'],execute=True,explicit=True)['cases']['case_164']
        self.assertEqual(state['status'],'passed',state.get('reason'))
        self.assertEqual(transport.calls,3)
        result=read(self.state/'cases/case_164/extraction.json')['raw_extraction']
        self.assertEqual(result['entries'],self.raw['entries'][1:]+self.raw['entries'][:1])
