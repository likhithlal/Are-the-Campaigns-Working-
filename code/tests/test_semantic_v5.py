"""Self-contained Phase 3 semantic regression cases. No live wallet or provider."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from campaign_agent.api_budget import ApiBudget
from campaign_agent.config import load_config
from campaign_agent.evidence_construction import construct,projection,durations,quantities
from campaign_agent.ledger_extraction import extract_ledger
from campaign_agent.ledger_validation import plain_value,typed_value
from campaign_agent.loaders import Repository
from campaign_agent.models import DataError
from campaign_agent.providers.openai_responses import OpenAIResponsesAdapter
from campaign_agent.semantic_extraction import Compiler,process_response,repair_request,revalidate,evidence_states
from campaign_agent.semantic_schema import booking_support,schema,wire_name
from campaign_agent.source_packs import SourcePackBuilder,content_hash
from campaign_agent.stage_policy import activate
from tests.test_phase3 import CountingFixture,RecordedTransport


def delivery_body():
    return dict(suitable=True,audience=True)


class CaptureTransport(RecordedTransport):
    def __init__(self,responses):
        super().__init__(responses)
        self.payloads=[]
    def send(self,payload,**kwargs):
        self.payloads.append(payload)
        return super().send(payload,**kwargs)


class Semantic(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo=Repository()
        cls.root=cls.repo.root
        cls.builder=SourcePackBuilder(cls.repo)
        cls.pack=cls.builder.build(cls.repo.request('case_01'))
        cls.e=construct(cls.pack)

    def setUp(self):
        from campaign_agent.semantic_schema import decision_slots
        decisions={}
        for slot in decision_slots(self.e):
            if slot.task_key=='review':body={'policy':'divisible'}
            elif slot.task_key.startswith('delivery:'):body=delivery_body()
            elif slot.task_key.startswith('comparison:'):
                cid=slot.task_key.split(':',1)[1]
                states=evidence_states(' '.join(self.e['records'][sid]['fields']['assignment_method'] for sid in self.e['comparisons'][cid]))
                body=dict(assignment='randomized',varied=['attachment'],held_fixed=['body copy','CTA label'],
                          metric_comparable=True,population_comparable=True,window_comparable=True,
                          overlap=states['overlap'],verification_open=states['verification_open'])
            else:raise AssertionError(slot.task_key)
            decisions[slot.wire_name]=body
        self.wire=dict(decisions=decisions,issues=[])
        self.network=self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline')))

    def tearDown(self):
        self.network.assert_not_called()

    def run_wire(self,w=None):
        return process_response(w or self.wire,self.pack,self.root,dict(mode='replay'))

    def test_exact_budget_and_protected_selector(self):
        doc,report,_=self.run_wire()
        self.assertEqual(report['status'],'unresolved')
        r=doc['raw_extraction']['entries']
        q=next(s for s in r[0]['sources'] if s['field']=='budget_usd')
        self.assertEqual(q['quote'],'180.0')
        self.assertEqual(r[1]['applies_to']['ad_id'],'ad_13')
        self.assertIsNone(plain_value(typed_value(r[1]['value']))['minimum_outcomes'])
        self.assertEqual(self.e['records']['ad-limit_01']['fields']['max_spend_usd'],'55.0')
        self.assertEqual(self.e['capacities']['ad-limit_01']['remaining_capacity'],12)
        self.assertEqual([x['resolution'] for x in r if x['kind']=='capacity'],['unresolved'])

    def test_serialized_quote_and_wrong_ownership(self):
        for field,v in [('quote','"budget_usd":"180.0"'),('ad_id','ad_12'),('conditional_authorization',True),
                        ('observation_ids',['S018']),('minimum',1),('outcome_window_resolution','48 days')]:
            w=deepcopy(self.wire);w['decisions']['delivery_delivery_01'][field]=v
            self.assertIsNone(self.run_wire(w)[0],field)

    def test_temporal_units_and_rates(self):
        text='Within 48 hours, seven-day audit, 14 days for delivery, 120 recipients per day.'
        self.assertEqual([(v['amount'],v['unit']) for v in durations(text)],[(48,'hour'),(7,'day'),(14,'day')])
        self.assertEqual([v['unit'] for v in quantities('s','question',text)],['hours','days','days','recipients/day'])
        self.assertFalse(any(d['unit']=='day' and d['amount']==48 for d in self.e['periods']['campaign_03']))

    def test_proposal_wording_is_not_required_before_planning(self):
        from campaign_agent.checkpoint_io import save
        from campaign_agent.output_rows import assemble
        from campaign_agent.planning import plan_case
        from campaign_agent.synthesis import make_catalog,synthesis_material
        doc,report,_=self.run_wire()
        self.assertIsNotNone(doc)
        self.assertNotIn('check:proposed_design',self.e['tasks'])
        self.assertFalse(any((item.get('binding_key') or '').startswith('proposed_design:') for item in doc['raw_extraction']['entries']))
        path=Path(self.enterContext(TemporaryDirectory(dir=self.root/'work')))/'case_01.json'
        save(path,doc)
        request=self.repo.request('case_01')
        plan=plan_case(self.repo,request,path,self.root/'work/phase3/capacity_authority.json')
        self.assertIn(plan['status'],('optimal','conditional','qualified'))
        for candidate in plan['candidates']:
            self.assertFalse(any(gate.reason=='Reviewed creative approval' for gate in candidate.gates))
            self.assertTrue(any(gate.code=='secondary_gate' for gate in candidate.gates))
        pending=next(c for c in plan['candidates'] if c.delivery_id=='delivery_04')
        secondary=next(g for g in pending.gates if g.code=='secondary_gate')
        self.assertIsNot(secondary.passed,True)
        catalog=make_catalog(plan,self.pack,request,[])
        self.assertTrue(catalog['proposal_note'])
        self.assertNotIn('proposal_note',catalog['facts'])
        observation=next(iter(catalog['observations'].values()))
        segment=next(iter(catalog['segment_metrics'].values()))
        self.assertIn('original_ms',observation);self.assertNotIn('original_window_ms',observation)
        self.assertIn('original_window_ms',segment);self.assertNotIn('original_ms',segment)
        self.assertEqual(len(segment['original_window_ms']),2)
        selection={'case_id':request.case_id,'rationale_facts':['budget','unused'],'test_design_ids':[],
                   'comparison_ids':list(catalog['comparisons']),'creative':[]}
        row=assemble(request,plan,catalog,selection,synthesis_material(self.root)[1])
        self.assertIn(catalog['proposal_note'],row['rationale'])

    def test_unstated_overlap_and_verification(self):
        for name in ('overlap','verification_open'):
            for status in ('established','explicitly_ruled_out'):
                w=deepcopy(self.wire);w['decisions']['comparison_ab-test_01'][name]=status
                self.assertIsNone(self.run_wire(w)[0])
        self.assertEqual(evidence_states('Treatment verification is pending.')['verification_open'],'established')
        self.assertEqual(evidence_states('Two batches, pending uninstall rate.')['verification_open'],'unknown')

    def test_wrong_asset_and_unrelated_coverage(self):
        p=deepcopy(self.pack)
        self.assertNotIn('approval_evidence',projection(p,self.e))
        card=next(m for m in p['media'] if m.get('observation_ids'))
        card['ad_id']='ad_12'
        p['pack_hash']=content_hash({k:v for k,v in p.items() if k!='pack_hash'})
        with self.assertRaisesRegex(DataError,'Wrong-ad'):construct(p)

    def test_duplicate_and_singleton(self):
        with self.assertRaisesRegex(DataError,'Duplicate JSON object key'):
            from campaign_agent.ledger_validation import strict_loads
            strict_loads('{"decisions":{"review":{"policy":"divisible"},"review":{"policy":"divisible"}},"issues":[]}')
        w=deepcopy(self.wire);w['decisions']['pool_scope_29_ad_13']={'method':'pooled'}
        self.assertIsNone(self.run_wire(w)[0])

    def test_missing_seattle_and_preserved_repair(self):
        missing=self.wire['decisions'].pop(wire_name('delivery:delivery_04'))
        doc,v,kept=self.run_wire()
        self.assertIsNone(doc)
        self.assertEqual(v['status'],'invalid')
        self.assertIn('delivery:delivery_04',v['missing_required_bindings'])
        self.assertEqual(v['missing_required_bindings'],['delivery:delivery_04'])
        fix=repair_request(v,kept)
        self.assertEqual(len(fix['retained']),5)
        doc,v,_=process_response(dict(decisions={wire_name('delivery:delivery_04'):missing},issues=[]),self.pack,self.root,{},kept,fix['missing'])
        self.assertIsNotNone(doc)
        self.assertEqual(v['status'],'unresolved')

    def test_recompile_blocks_dropped_capacity(self):
        doc,_,_=self.run_wire()
        raw=doc['raw_extraction']
        raw['entries']=[i for i in raw['entries'] if i['kind']!='capacity']
        with self.assertRaises(DataError):revalidate(raw,self.pack,self.root,doc['extraction_provenance'])

    def test_conflict_is_not_a_repair(self):
        self.wire['issues']=[dict(task='review',state='conflicting',reason='incompatible restrictions')]
        doc,v,_=self.run_wire()
        self.assertIsNone(doc)
        self.assertEqual(v['status'],'unresolved')

    def test_scoped_minimum_gate(self):
        pack=self.builder.build(self.repo.request('case_43'));e=construct(pack)
        self.assertEqual(len(e['minimum_options']),1)
        k=e['minimum_options'][0]
        self.assertEqual(e['quantities'][k]['value'],9)
        self.assertNotIn('N1',e['minimum_options'])
        self.assertIn('minimum',str(schema(e)))

    def test_retained_net_basis_keeps_unknown_cost(self):
        pack=self.builder.build(self.repo.request('case_155'))
        compiler=Compiler(pack,construct(pack))
        key=next(k for k,a in compiler.e['quantities'].items() if a['source']['field']=='outcome_value_usd')
        decision=dict(task='contribution',ad=None,unit_contribution=key,incentive=None,incentive_already_included=False)
        value=plain_value(typed_value(compiler.compile(decision)['value']))
        self.assertIsNone(value['incentive'])
        self.assertIs(value['incentive_already_included'],True)
        compiler.question+=' Deduct a separate incentive.'
        with self.assertRaisesRegex(DataError,'Unresolved incentive'):compiler.compile(decision)
        compiler.question=compiler.request['question']
        compiler.request['incentive_cost_usd']='3'
        with self.assertRaisesRegex(DataError,'Unresolved incentive'):compiler.compile(decision)

    def test_option_minimum_requires_exact_request_scope(self):
        from campaign_agent.semantic_extraction import explicit_option_minimum,minimum_schema_issue
        pack=self.builder.build(self.repo.request('case_102'))
        compiler=Compiler(pack,construct(pack))
        self.assertEqual(explicit_option_minimum(compiler),compiler.e['minimum_options'][0])
        compiler.selectors={'delivery':{'minimum_outcomes':11}}
        issue=dict(task='check:minimum',state='unresolved',reason='No minimum field in schema')
        self.assertTrue(minimum_schema_issue(issue,compiler))
        self.assertFalse(minimum_schema_issue(dict(issue,state='conflicting'),compiler))
        compiler.question=compiler.question.replace('an unproven option','a pooled market')
        self.assertIsNone(explicit_option_minimum(compiler))
        self.assertFalse(minimum_schema_issue(issue,compiler))

    def test_documented_transition_from_no_cta(self):
        from campaign_agent.recover_saved import replay
        pack=self.builder.build(self.repo.request('case_123'))
        config=activate(load_config(self.root,self.root/'.env.example',environ={}))
        paths=(self.root/'work/final_run/traces').glob('*/case_123.live.*.json')
        doc=replay(self.repo,config,pack,paths)
        comparison=next(x for x in doc['raw_extraction']['entries'] if x['binding_key']=='comparison:ab-test_123')
        self.assertIn('CTA',plain_value(typed_value(comparison['value']))['varied'])

    def _replay(self, responses):
        state=Path(self.enterContext(TemporaryDirectory(dir=self.root/'work')))
        folder=Path(self.enterContext(TemporaryDirectory()))
        c=activate(replace(load_config(self.root,self.root/'.env.example',environ={}),allow_paid_calls=True,
                           api_key='isolated-test',budget_state_path=folder/'wallet.sqlite'))
        self.enterContext(patch('campaign_agent.token_fit.load_offline_tokenizer',return_value=CountingFixture()))
        transport=CaptureTransport(responses)
        adapter=OpenAIResponsesAdapter(c,transport,ApiBudget(c,isolated=True),mode='replay',vocabulary='mock')
        return state,c,transport,adapter

    def test_capacity_document_is_cached_without_repair(self):
        state,c,transport,adapter=self._replay([self.wire])
        for expected in ('replay','cache'):
            doc,v=extract_ledger(self.repo,self.pack,c,adapter=adapter,cache_dir=state/'cache',trace_dir=state/'traces',explicit_final_run=True)
            self.assertIsNotNone(doc)
            self.assertEqual(v['status'],'unresolved',v['validation'])
            self.assertEqual(v['execution'],expected)
            self.assertTrue(v['validation']['source_supported'])
        self.assertEqual(transport.calls,1)

    def test_unresolved_missing_tasks_repair_once(self):
        kept={k:v for k,v in self.wire['decisions'].items() if not k.startswith('delivery_')}
        missing={k:v for k,v in self.wire['decisions'].items() if k.startswith('delivery_')}
        first=dict(decisions=kept,issues=[dict(task='review',state='unresolved',reason='split not represented')])
        repaired=dict(decisions={**missing,'review':self.wire['decisions']['review']},issues=[])
        partial=dict(list(missing.items())[:3])
        still_missing=dict(decisions=partial,issues=[dict(task='delivery:delivery_04',state='unresolved',reason='still absent')])
        state,c,transport,adapter=self._replay([first,repaired,still_missing])
        doc,v=extract_ledger(self.repo,self.pack,c,adapter=adapter,cache_dir=state/'cache',trace_dir=state/'traces',explicit_final_run=True)
        self.assertIsNotNone(doc)
        self.assertEqual(len(v['attempts']),2)
        self.assertEqual([a['repair'] for a in v['attempts']],[False,True])
        self.assertIn('delivery:delivery_04',v['attempts'][1]['repair_feedback']['missing'])
        self.assertEqual(transport.calls,2)
        # A second rejected response cannot open another attempt.
        state2,c2,transport2,adapter2=self._replay([first,still_missing,repaired])
        doc2,v2=extract_ledger(self.repo,self.pack,c2,adapter=adapter2,cache_dir=state2/'cache',trace_dir=state2/'traces',explicit_final_run=True)
        self.assertIsNone(doc2)
        self.assertEqual(v2['status'],'unresolved')
        self.assertEqual(transport2.calls,2)
        self.assertIn('delivery:delivery_04',v2['validation']['missing_required_bindings'])
        with self.assertRaisesRegex(DataError,'Semantic repair already attempted'):
            extract_ledger(self.repo,self.pack,c2,adapter=adapter2,cache_dir=state2/'cache',trace_dir=state2/'traces',explicit_final_run=True)
        self.assertEqual(transport2.calls,2)

    def test_failed_initial_resumes_as_one_repair(self):
        kept={k:v for k,v in self.wire['decisions'].items() if not k.startswith('delivery_')}
        missing={k:v for k,v in self.wire['decisions'].items() if k.startswith('delivery_')}
        first=dict(decisions=kept,issues=[dict(task='review',state='unresolved',reason='split not represented')])
        state,c,transport,adapter=self._replay([first,dict(decisions={**missing,'review':self.wire['decisions']['review']},issues=[])])
        doc,v=extract_ledger(self.repo,self.pack,replace(c,max_attempts_per_case=1),adapter=adapter,
                             cache_dir=state/'cache',trace_dir=state/'traces',explicit_final_run=True)
        self.assertIsNone(doc)
        self.assertEqual(transport.calls,1)
        doc,v=extract_ledger(self.repo,self.pack,c,adapter=adapter,cache_dir=state/'cache',trace_dir=state/'traces',explicit_final_run=True)
        self.assertIsNotNone(doc)
        self.assertEqual(transport.calls,2)
        self.assertEqual([a['repair'] for a in v['attempts']],[True])
        text=transport.payloads[1]['input'][1]['content'][0]['text']
        self.assertIn('VALIDATION_ERRORS',text)
        self.assertIn('delivery:delivery_04',text)
        repair_schema=transport.payloads[1]['text']['format']['schema']
        required=set(repair_schema['properties']['decisions']['required'])
        self.assertIn('delivery_delivery_04',required)
        self.assertIn('review',required)
        full=transport.payloads[0]['text']['format']['schema']
        self.assertIn('review',full['properties']['decisions']['required'])

    def test_saved_budget_and_pending_issues_plan(self):
        import json
        from decimal import Decimal
        from campaign_agent.checkpoint_io import save
        from campaign_agent.planning import plan_case
        trace=json.loads((self.root/'work/phase3/v5_live/traces/1561a116d5224c2ca935ab2152a1c444/case_01.live.12.json').read_text())
        text=''.join(part.get('text') or '' for item in trace['raw_response']['output'] if item.get('type')=='message' for part in item.get('content') or [] if part.get('type')=='output_text')
        wire=json.loads(text)
        reasons=' '.join(issue['reason'] for issue in wire['issues'])
        self.assertIn('divide the $180', reasons)
        self.assertIn('pending', reasons)
        self.assertIn('booking', reasons)
        doc,report,_=self.run_wire(wire)
        self.assertIsNotNone(doc)
        self.assertEqual(report['status'],'unresolved')
        self.assertTrue(report['source_supported'])
        self.assertFalse(report['planning_bindings_ready'])
        self.assertEqual([x['resolution'] for x in doc['raw_extraction']['entries'] if x['kind']=='capacity'],['unresolved'])
        from tempfile import TemporaryDirectory
        folder=Path(self.enterContext(TemporaryDirectory(dir=self.root/'work')))
        save(folder/'extraction.json', doc)
        plan=plan_case(self.repo, self.repo.request('case_01'), folder/'extraction.json', self.root/'work/phase3/capacity_authority.json')
        self.assertEqual(plan['status'],'conditional')
        self.assertEqual(plan['validation']['status'],'conditional')
        alloc={(item['scope_id'], item['ad_variant_id']): item['allocation_usd'] for item in plan['allocations']}
        self.assertEqual(alloc, {('scope_110','ad_12'): Decimal('55.00'), ('scope_29','ad_13'): Decimal('110.00')})
        self.assertEqual(plan['unallocated_budget_usd'], Decimal('15.00'))
        pending=next(c for c in plan['candidates'] if c.delivery_id=='delivery_04')
        self.assertIsNot(next(g for g in pending.gates if g.code=='secondary_gate').passed, True)
        limited=next(c for c in plan['candidates'] if c.key=='scope_110/ad_12')
        self.assertFalse(limited.fundable)
        self.assertTrue(limited.conditionally_fundable)
        blocked=deepcopy(wire)
        blocked['issues']=[dict(task='case_01',state='unresolved',reason='booking implication unrepresentable')]
        self.assertIsNone(self.run_wire(blocked)[0])

    def test_unmatched_issue_repairs_review_once(self):
        flagged=deepcopy(self.wire)
        flagged['issues']=[dict(task='case_01',state='unresolved',reason='booking implication unrepresentable')]
        doc,validation,_=self.run_wire(flagged)
        self.assertIsNone(doc)
        self.assertEqual(validation['missing_required_bindings'],[])
        self.assertEqual(validation['contradicted_tasks'],['review'])
        cleared=dict(decisions={'review':self.wire['decisions']['review']},issues=[])
        state,c,transport,adapter=self._replay([flagged,cleared,flagged])
        doc,result=extract_ledger(self.repo,self.pack,c,adapter=adapter,cache_dir=state/'cache',trace_dir=state/'traces',explicit_final_run=True)
        self.assertIsNotNone(doc)
        self.assertEqual(transport.calls,2)
        required=set(transport.payloads[1]['text']['format']['schema']['properties']['decisions']['required'])
        self.assertEqual(required,{'review'})

    def test_contradictory_issue_repairs_once(self):
        flagged=deepcopy(self.wire)
        flagged['issues']=[dict(task='review',state='conflicting',reason='incompatible restrictions')]
        repeated=dict(decisions={'review':self.wire['decisions']['review']},
                      issues=[dict(task='review',state='conflicting',reason='still incompatible')])
        state,c,transport,adapter=self._replay([flagged,repeated,self.wire])
        doc,v=extract_ledger(self.repo,self.pack,c,adapter=adapter,cache_dir=state/'cache',trace_dir=state/'traces',explicit_final_run=True)
        self.assertIsNone(doc)
        self.assertEqual(v['status'],'unresolved')
        self.assertEqual(transport.calls,2)
        self.assertIn('review',v['attempts'][1]['repair_feedback']['missing'])
        cleared=dict(decisions={'review':self.wire['decisions']['review']},issues=[])
        state2,c2,transport2,adapter2=self._replay([flagged,cleared,self.wire])
        doc2,v2=extract_ledger(self.repo,self.pack,c2,adapter=adapter2,cache_dir=state2/'cache',trace_dir=state2/'traces',explicit_final_run=True)
        self.assertIsNotNone(doc2)
        self.assertEqual(transport2.calls,2)

    def test_fake_provider_repair_and_cache(self):
        p=self.builder.build(self.repo.request('case_164'))
        wire=dict(decisions={'review':{'policy':'divisible'},'delivery_delivery_924':delivery_body()},issues=[])
        fix=dict(decisions={'delivery_delivery_923':dict(delivery_body(),use=['D0'])},issues=[])
        wrong=deepcopy(fix);wrong['decisions']['delivery_delivery_923']['use']=['D1']
        self.assertIsNone(process_response(dict(decisions={**wire['decisions'],**wrong['decisions']},issues=[]),p,self.root,{})[0])
        state=Path(self.enterContext(TemporaryDirectory(dir=self.root/'work')))
        folder=Path(self.enterContext(TemporaryDirectory()))
        c=activate(replace(load_config(self.root,self.root/'.env.example',environ={}),allow_paid_calls=True,
                           api_key='isolated-test',budget_state_path=folder/'wallet.sqlite'))
        self.enterContext(patch('campaign_agent.token_fit.load_offline_tokenizer',return_value=CountingFixture()))
        transport=RecordedTransport([wire,fix])
        adapter=OpenAIResponsesAdapter(c,transport,ApiBudget(c,isolated=True),mode='replay',vocabulary='mock')
        for expected in ('replay','cache'):
            doc,v=extract_ledger(self.repo,p,c,adapter=adapter,cache_dir=state/'cache',trace_dir=state/'traces',explicit_final_run=True)
            self.assertEqual(v['status'],'valid',v['validation'])
            self.assertEqual(v['execution'],expected)
        self.assertEqual(transport.calls,2)

    def test_review_and_delivery_roles_are_not_interchangeable(self):
        e=construct(self.builder.build(self.repo.request('case_88')))
        atoms={v.get('role'):v['value'] for v in e['quantities'].values()}
        self.assertEqual([atoms[k] for k in ('required_sample','available_sample','daily_throughput','review_days')],[15,34,18,2])
        self.assertIn('test_date_year_unspecified',e['hazards'])
        self.assertNotEqual(e['records']['case_88']['fields']['decision_deadline'],'2026-01-31')

    def test_conditional_crop_cannot_cover_another_eligible_ad(self):
        from tests.semantic_fixtures import selections
        from tests.phase3_fixtures import write_review
        from campaign_agent.batch import read
        q=self.repo.request('case_638')
        p=self.builder.build(q)
        temp=Path(self.enterContext(TemporaryDirectory(dir=self.root/'work')))/'fixture.json'
        write_review(self.repo,q,p,temp)
        w=selections(p,read(temp))
        del w['decisions'][wire_name('creative:ad_71')]
        doc,v,_=process_response(w,p,self.root,{})
        self.assertIsNone(doc)
        self.assertIn('creative:ad_71',v['missing_required_bindings'])

    def test_schema_rejects_unsupported_policy_booking_and_approval(self):
        from jsonschema import Draft202012Validator
        built=schema(self.e)
        Draft202012Validator.check_schema(built)
        review=built['properties']['decisions']['properties']['review']
        self.assertEqual(review['properties']['policy']['enum'],['divisible'])
        comparison=built['properties']['decisions']['properties']['comparison_ab-test_01']
        self.assertNotIn('booking_basis',comparison['properties'])
        self.assertEqual(comparison['properties']['overlap']['enum'],['unknown'])
        self.assertEqual(comparison['properties']['verification_open']['enum'],['unknown'])
        self.assertNotIn('approved',built['properties']['decisions']['properties']['delivery_delivery_01']['properties'])
        self.assertNotIn('proposed_design',''.join(built['properties']['decisions']['properties']))
        self.assertIsNone(booking_support(self.e,'ab-test_01'))
        compiler=Compiler(self.pack,self.e)
        with self.assertRaisesRegex(DataError,'Reservation policy'):
            compiler.compile({'task':'review','policy':'fixed_historical'})
        with self.assertRaisesRegex(DataError,'Unsupported approval'):
            compiler.compile({'task':'delivery:delivery_01','suitable':True,'audience':True,'approved':False})
        with self.assertRaisesRegex(DataError,'Booking basis'):
            compiler.compile({'task':'comparison:ab-test_01','assignment':'randomized','varied':['attachment'],
                              'held_fixed':['body copy'],'population_comparable':True,'metric_comparable':True,
                              'window_comparable':True,'overlap':'unknown','verification_open':'unknown',
                              'booking_basis':{'delivery_01':'standalone_incumbent','delivery_02':'standalone_incumbent'}})
        reserved=construct(self.builder.build(self.repo.request('case_293')))
        policies=schema(reserved)['properties']['decisions']['properties']['review']['properties']['policy']['enum']
        self.assertIn('divisible',policies)
        self.assertIn('fixed_historical',policies)
        overlap=construct(self.builder.build(self.repo.request('case_596')))
        support=booking_support(overlap,'ab-test_596')
        self.assertTrue(support)
        booking=schema(overlap)['properties']['decisions']['properties'][wire_name('comparison:ab-test_596')]['properties']['booking_basis']['properties']
        self.assertEqual(set(booking),set(support))
        for batch,bases in support.items():
            self.assertEqual(booking[batch]['enum'],bases)
            self.assertGreaterEqual(len(bases),1)

    def test_equivalent_cta_is_normalized_and_contradiction_is_rejected(self):
        doc,report,_=self.run_wire()
        comparison=next(item for item in doc['raw_extraction']['entries'] if item['binding_key']=='comparison:ab-test_01')
        held=plain_value(typed_value(comparison['value']))['held_fixed']
        varied=plain_value(typed_value(comparison['value']))['varied']
        self.assertEqual(held.count('CTA'),1)
        self.assertNotIn('CTA label',held)
        self.assertNotIn('CTA',varied)
        w=deepcopy(self.wire)
        w['decisions']['comparison_ab-test_01']['varied']=['attachment','CTA']
        rejected,validation,_=self.run_wire(w)
        self.assertIsNone(rejected)
        self.assertTrue(any('CTA' in issue['reason'] for issue in validation['issues']))

    def test_stored_attempts_are_not_replayed_as_success(self):
        import hashlib
        traces={
            '0e8fb5948fa74a8caaf9f87aad49cd17/case_01.live.4.json':'691952341285f7a74d4eb8c75b920f89c2a85083b77812d6283ce1079a67be5c',
            'b3e04d104de64d81912a9207abb75e27/case_01.live.5.json':'1fdca98fb1063250aa36d075f672daf9409aee449cd130f0c325d93e5b3c3b95'}
        root=self.root/'work/phase3/v5_live/traces'
        from campaign_agent.ledger_validation import strict_loads
        from campaign_agent.providers.openai_responses import parse_response
        for relative,digest in traces.items():
            raw=(root/relative).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(),digest)
            wire=parse_response(strict_loads(raw.decode())['raw_response'])
            self.assertIsInstance(wire['decisions'],list)
            self.assertIsNone(self.run_wire(wire)[0])

    def test_accounting_rows_remain_after_contract_change(self):
        import sqlite3
        path=self.root/'work/final_run/api_budget.sqlite'
        expected={1:'0.0187215',2:'0.0174993',3:'0.026931',4:'0.006204',5:'0.00236415'}
        with sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True) as db:
            rows=db.execute('SELECT attempt_id,case_id,reported_cost_usd,authorization_scope,accounting_status FROM api_attempts WHERE attempt_id<=5 ORDER BY attempt_id').fetchall()
        self.assertEqual([row[0] for row in rows],list(expected))
        for attempt,case,cost,scope,status in rows:
            self.assertEqual(case,'case_01')
            self.assertEqual(cost,expected[attempt])
            self.assertEqual(status,'reported')
            if attempt>=4:self.assertEqual(scope,'semantic-v5-continuation')

    def test_operand_enums_list_legal_keys(self):
        from decimal import Decimal
        from jsonschema import Draft202012Validator
        from campaign_agent.semantic_schema import assert_provider_subset, legal_operands, operand_catalog, operand_schema, pool_methods, schema
        for cid in ('case_01','case_12','case_164','case_638','case_641'):
            built=schema(construct(self.builder.build(self.repo.request(cid))))
            assert_provider_subset(built)
            Draft202012Validator.check_schema(built)
        pack=self.builder.build(self.repo.request('case_12'))
        evidence=construct(pack)
        self.assertEqual(legal_operands(evidence,'unit_contribution'),['N2'])
        self.assertEqual(evidence['quantities']['N2']['value'],Decimal('26.0'))
        self.assertEqual(operand_schema(evidence,'unit_contribution'),{'type':'string','enum':['N2']})
        self.assertEqual(operand_schema(evidence,'incentive'),{'type':'null'})
        self.assertNotIn('N1',legal_operands(evidence,'unit_contribution'))
        catalog=operand_catalog(evidence)['unit_contribution']
        self.assertEqual(catalog[0]['key'],'N2')
        self.assertEqual(catalog[0]['unit'],'USD')
        self.assertIn('26',catalog[0]['value'])
        self.assertTrue(catalog[0]['wording'])
        item=schema(evidence)['properties']['decisions']['properties']['contribution']['items']['properties']['unit_contribution']
        self.assertFalse(Draft202012Validator(item).is_valid('USD 0'))
        self.assertTrue(Draft202012Validator(item).is_valid('N2'))
        compiled=Compiler(pack,evidence).compile({'task':'contribution','ad':None,'unit_contribution':'N2','incentive':None,'incentive_already_included':True})
        self.assertEqual(plain_value(typed_value(compiled['value']))['unit_contribution'],Decimal('26.0'))
        with self.assertRaisesRegex(DataError,'Permitted keys'):
            Compiler(pack,evidence).compile({'task':'contribution','ad':None,'unit_contribution':'USD 0','incentive':None,'incentive_already_included':True})
        bad={'decisions':{'contribution':[{'ad':None,'unit_contribution':'USD 0','incentive':None,'incentive_already_included':False}]},'issues':[]}
        rejected,validation,_=process_response(bad,pack,self.root,{})
        self.assertIsNone(rejected)
        repair=repair_request(validation,[])
        self.assertEqual(repair['permitted_operands']['unit_contribution'][0]['unit'],'USD')
        self.assertEqual(repair['permitted_operands']['incentive'],[])
        crop=construct(self.builder.build(self.repo.request('case_638')))
        self.assertEqual(legal_operands(crop,'retained_pct'),['N1'])
        self.assertEqual(crop['quantities']['N1']['value'],76)
        retained=operand_schema(crop,'retained_pct',nullable=True)
        self.assertEqual(retained['anyOf'][0]['enum'],['N1'])
        self.assertFalse(Draft202012Validator(retained).is_valid('76%'))
        self.assertTrue(Draft202012Validator(retained).is_valid('N1'))
        self.assertTrue(Draft202012Validator(retained).is_valid(None))
        self.assertEqual(pool_methods(crop,'pool:scope_1453/ad_188'),['individual_only','excluded'])
        methods=schema(crop)['properties']['decisions']['properties']['pool_scope_1453_ad_188']['properties']['method']['enum']
        self.assertEqual(methods,['individual_only','excluded'])

    def test_saved_divisible_allocation_complaint_uses_planner(self):
        import json
        from campaign_agent.providers.openai_responses import parse_response
        from campaign_agent.semantic_extraction import process_response
        from campaign_agent.checkpoint_io import save
        from campaign_agent.planning import plan_case
        for cid in ('case_60','case_65'):
            request=self.repo.request(cid)
            pack=self.builder.build(request)
            traces=sorted((self.root/'work/final_run/traces').rglob(cid+'.live.*.json'),
                          key=lambda path:int(path.stem.rsplit('.',1)[-1]))
            wire=parse_response(json.loads(traces[0].read_text(encoding='utf-8'))['raw_response'])
            document,validation,_=process_response(wire,pack,self.root,{'mode':'live'})
            self.assertIsNotNone(document)
            self.assertEqual(validation['status'],'valid')
            with TemporaryDirectory(dir=self.root/'work') as folder:
                ledger=Path(folder)/'extraction.json'
                save(ledger,document)
                plan=plan_case(self.repo,request,ledger)
                self.assertIn(plan['status'],('optimal','conditional','qualified'))
                self.assertIn(plan['validation']['status'],('passed','conditional'))
        cid='case_68'
        pack=self.builder.build(self.repo.request(cid))
        trace=sorted((self.root/'work/final_run/traces').rglob(cid+'.live.*.json'),
                     key=lambda path:int(path.stem.rsplit('.',1)[-1]))[0]
        wire=parse_response(json.loads(trace.read_text(encoding='utf-8'))['raw_response'])
        document,validation,_=process_response(wire,pack,self.root,{'mode':'live'})
        self.assertIsNotNone(document)
        self.assertEqual(validation['status'],'valid')

    def test_peer_reference_goal_mismatch_is_not_a_funding_gate(self):
        import json
        from campaign_agent.providers.openai_responses import parse_response
        from campaign_agent.semantic_extraction import process_response
        from campaign_agent.checkpoint_io import save
        from campaign_agent.row_validation import row_context
        from campaign_agent.comparison_analysis import reference_comparability
        request=self.repo.request('case_68')
        pack=self.builder.build(request)
        trace=sorted((self.root/'work/final_run/traces').rglob('case_68.live.*.json'))[0]
        wire=parse_response(json.loads(trace.read_text(encoding='utf-8'))['raw_response'])
        document,validation,_=process_response(wire,pack,self.root,{'mode':'live'})
        self.assertIsNotNone(document)
        self.assertEqual(validation['status'],'valid')
        with TemporaryDirectory(dir=self.root/'work') as folder:
            ledger=Path(folder)/'extraction.json'
            save(ledger,document)
            plan,_,catalog=row_context(self.repo,request,ledger)
        self.assertIn(plan['status'],('optimal','conditional','qualified'))
        self.assertFalse(catalog['references']['delivery_1977']['can_transfer_target'])
        checks=catalog['references']['delivery_1977']['checks']
        self.assertIs(checks['goal_matches'],False)
        self.assertIsNone(checks['window_matches'])
        other=self.repo.request('case_106')
        other_pack=self.builder.build(other)
        trace=sorted((self.root/'work/final_run/traces').rglob('case_106.live.*.json'))[0]
        wire=parse_response(json.loads(trace.read_text(encoding='utf-8'))['raw_response'])
        recovered,report,_=process_response(wire,other_pack,self.root,{'mode':'live'})
        self.assertIsNotNone(recovered)
        self.assertEqual(report['status'],'valid')

    def test_saved_optimizer_and_cpa_capability_complaints(self):
        import json
        from campaign_agent.providers.openai_responses import parse_response
        from campaign_agent.semantic_extraction import process_response
        for cid in ('case_111','case_640'):
            pack=self.builder.build(self.repo.request(cid))
            trace=sorted((self.root/'work/final_run/traces').rglob(cid+'.live.*.json'),
                         key=lambda path:int(path.stem.rsplit('.',1)[-1]))[0]
            wire=parse_response(json.loads(trace.read_text(encoding='utf-8'))['raw_response'])
            document,report,_=process_response(wire,pack,self.root,{'mode':'live'})
            self.assertIsNotNone(document)
            self.assertEqual(report['status'],'valid')
        pack=self.builder.build(self.repo.request('case_142'))
        trace=sorted((self.root/'work/final_run/traces').rglob('case_142.live.*.json'),
                     key=lambda path:int(path.stem.rsplit('.',1)[-1]))[0]
        wire=parse_response(json.loads(trace.read_text(encoding='utf-8'))['raw_response'])
        document,report,_=process_response(wire,pack,self.root,{'mode':'live'})
        self.assertIsNone(document)
        self.assertEqual(report['status'],'unresolved')
        self.assertTrue(any(x.get('task')=='reference_delivery_2039' for x in report['issues']))

    def test_saved_typed_limit_identity_and_joint_cap_dates(self):
        import json
        from campaign_agent.providers.openai_responses import parse_response
        from campaign_agent.semantic_extraction import process_response
        for cid in ('case_82','case_245','case_222'):
            pack=self.builder.build(self.repo.request(cid))
            trace=sorted((self.root/'work/final_run/traces').rglob(cid+'.live.*.json'),
                         key=lambda path:int(path.stem.rsplit('.',1)[-1]))[0]
            wire=parse_response(json.loads(trace.read_text(encoding='utf-8'))['raw_response'])
            document,report,_=process_response(wire,pack,self.root,{'mode':'live'})
            if cid=='case_82':
                self.assertIsNotNone(document)
                self.assertEqual(report['status'],'valid')
            elif cid=='case_245':
                self.assertFalse(any(x.get('reason')=='Unknown contribution ad' for x in report['issues']))
                self.assertIsNone(document)
            else:
                self.assertIsNotNone(document)
                self.assertEqual(report['status'],'valid')
                selections=document['extraction_provenance']['selections']['decisions']
                self.assertIsNone(selections['contribution'][0]['ad'])

    def test_repair_replaces_test_without_guessing_date(self):
        import json
        from campaign_agent.providers.openai_responses import parse_response
        from campaign_agent.semantic_extraction import process_response
        pack=self.builder.build(self.repo.request('case_50'))
        traces=sorted((self.root/'work/final_run/traces').rglob('case_50.live.*.json'),
                      key=lambda path:int(path.stem.rsplit('.',1)[-1]))
        first=json.loads(traces[0].read_text(encoding='utf-8'))
        repair=json.loads(traces[1].read_text(encoding='utf-8'))
        _,_,retained=process_response(parse_response(first['raw_response']),pack,self.root,{'mode':'live'})
        document,report,_=process_response(parse_response(repair['raw_response']),pack,self.root,{'mode':'live'},
                                           retained,repair['repair_feedback']['missing'])
        self.assertIsNone(document)
        reasons=[x.get('reason') for x in report['issues']]
        self.assertNotIn('Duplicate or retained task',reasons)
        self.assertIn('Unsupported date role',reasons)

    def test_saved_reservation_quote_uses_its_component_owner(self):
        import json
        from campaign_agent.providers.openai_responses import parse_response
        from campaign_agent.semantic_extraction import process_response
        pack=self.builder.build(self.repo.request('case_54'))
        trace=sorted((self.root/'work/final_run/traces').rglob('case_54.live.*.json'),
                     key=lambda path:int(path.stem.rsplit('.',1)[-1]))[0]
        wire=parse_response(json.loads(trace.read_text(encoding='utf-8'))['raw_response'])
        document,report,_=process_response(wire,pack,self.root,{'mode':'live'})
        self.assertIsNotNone(document)
        self.assertEqual(report['status'],'valid')

    def test_saved_case_164_d0_plans(self):
        import json
        from decimal import Decimal
        from tempfile import TemporaryDirectory
        from campaign_agent.checkpoint_io import save
        from campaign_agent.evidence_construction import construct
        from campaign_agent.planning import plan_case
        from campaign_agent.providers.openai_responses import parse_response
        from campaign_agent.semantic_schema import decision_slots
        pack=self.builder.build(self.repo.request('case_164'))
        source=self.root/'work/phase3/v5_live/traces/627286b603604dfaa94206dfd171e75f/case_164.live.8.json'
        wire=parse_response(json.loads(source.read_text(encoding='utf-8'))['raw_response'])
        reasons=' '.join(issue['reason'] for issue in wire['issues'])
        self.assertIn('signed seven-day reconciliation', reasons)
        self.assertIn('newer result', reasons)
        self.assertEqual(pack['excluded'],[{'source_id':'outcome-report_1882','reason':'publication after cutoff'}])
        self.assertEqual(construct(pack)['streams']['delivery_924']['secondary_days'],[3])
        doc,validation,_=process_response(wire,pack,self.root,{'mode':'replay'})
        self.assertIsNotNone(doc)
        self.assertEqual(validation['status'],'valid')
        self.assertEqual(validation['contradicted_tasks'],[])
        signed=next(item for item in validation['compiled_selections'] if item['task']=='delivery:delivery_923')
        self.assertIn('Signed seven-day reconciliation',signed['definitions'][0])
        self.assertNotIn('Operational',signed['definitions'][0])
        self.assertEqual(signed['secondary_window_days'],3)
        self.assertEqual(wire['decisions']['delivery_delivery_923']['use'],['D0'])
        folder=Path(self.enterContext(TemporaryDirectory(dir=self.root/'work')))
        save(folder/'extraction.json',doc)
        plan=plan_case(self.repo,self.repo.request('case_164'),folder/'extraction.json')
        self.assertEqual(plan['status'],'optimal')
        self.assertEqual(plan['validation']['status'],'passed')
        self.assertEqual([(item['scope_id'],item['ad_variant_id'],item['allocation_usd']) for item in plan['allocations']],
                         [('scope_400','ad_01',Decimal('120.00'))])
        self.assertEqual(plan['unallocated_budget_usd'],Decimal('0.00'))
        chosen=next(c for c in plan['candidates'] if c.delivery_id=='delivery_923')
        self.assertEqual(chosen.operands['qualifying_outcomes'],23)
        self.assertEqual(chosen.operands['secondary'].operands['numerator'],12)
        self.assertEqual(chosen.operands['secondary'].operands['denominator'],129)
        other=next(c for c in plan['candidates'] if c.delivery_id=='delivery_924')
        self.assertEqual(other.operands['qualifying_outcomes'],17)
        peer=next(item for item in validation['compiled_selections'] if item['task']=='delivery:delivery_924')
        self.assertEqual(peer['secondary_window_days'],3)
        repair=parse_response(json.loads((self.root/'work/phase3/v5_live/traces/77584cb468174ee69546c273ca5276fc/case_164.live.11.json').read_text(encoding='utf-8'))['raw_response'])
        self.assertIn('secondary-window',repair['issues'][1]['reason'])
        self.assertEqual(repair['decisions']['delivery_delivery_923']['use'],['D1'])
        retained=[slot.bind(wire['decisions'][slot.wire_name]) for slot in decision_slots(construct(pack))]
        kept_doc,kept_validation,_=process_response(repair,pack,self.root,{'mode':'replay'},retained,['delivery:delivery_923','delivery:delivery_924'])
        self.assertIsNotNone(kept_doc)
        kept_signed=next(item for item in kept_validation['compiled_selections'] if item['task']=='delivery:delivery_923')
        self.assertIn('Signed seven-day reconciliation',kept_signed['definitions'][0])
        self.assertNotIn('Operational',kept_signed['definitions'][0])
        self.assertIsNone(process_response(repair,pack,self.root,{'mode':'replay'})[0])
        blocked=deepcopy(wire)
        blocked['issues']=[dict(task='delivery_923',state='unresolved',reason='The incentive treatment for this delivery is unresolved')]
        self.assertIsNone(process_response(blocked,pack,self.root,{'mode':'replay'})[0])
