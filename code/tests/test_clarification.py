from unittest import TestCase
from campaign_agent.clarification import quoted_answer, authorized_digest, question
from campaign_agent.semantic_schema import obj, TEXT, array, enum
from campaign_agent.models import DataError


class ClarificationTests(TestCase):
    def test_exact_evidence_required(self):
        fields=obj(decisions=obj(review=TEXT),issues=array(TEXT),
                   evidence=obj(review=enum('request.question')))
        records={'request':{'question':'retained orders'}}
        answer=dict(decisions=dict(review='divisible'),issues=[],evidence={})
        with self.assertRaises(DataError):quoted_answer(answer,fields,records)
        answer['evidence']['review']='prior_model.reason'
        with self.assertRaises(DataError):quoted_answer(answer,fields,records)
        answer['evidence']['review']='request.question'
        with self.assertRaises(DataError):quoted_answer(answer,fields,{})
        self.assertEqual(quoted_answer(answer,fields,records)['decisions'],answer['decisions'])

    def test_no_implicit_authorization(self):
        self.assertFalse(authorized_digest(object(),'request','a'*64))

    def test_placement_windows_and_price_floor(self):
        from campaign_agent.loaders import Repository
        from campaign_agent.source_packs import SourcePackBuilder
        from campaign_agent.placement_review import restriction
        from campaign_agent.semantic_extraction import construct,Compiler,explicit_test_floor
        repo=Repository()
        builder=SourcePackBuilder(repo)
        pack=builder.build(repo.request('case_126'))
        e=construct(pack)
        sets=[]
        for did in ('delivery_2015','delivery_2016'):
            gate=restriction(pack,e,did)
            self.assertTrue(gate['observations'])
            sets.append(set(gate['observations']))
            for obs in gate['observations'].values():
                self.assertIn(tuple(obs['coverage']['parameters']['window_ms']),gate['segments'].values())
        self.assertFalse(sets[0]&sets[1])
        for cid,price,fee in [('case_113',24,None),('case_121',27,6)]:
            p=builder.build(repo.request(cid))
            compiler=Compiler(p,construct(p))
            terms=explicit_test_floor(compiler)
            self.assertIsNone(terms['result_deadline'])
            self.assertFalse(terms['price_schedule_complete'])
            self.assertEqual(len(terms['arms']),2)
            self.assertEqual(compiler.e['quantities'][terms['arms'][0]['media_price_usd']]['value'],price)
            if fee:self.assertEqual(compiler.e['quantities'][terms['fees'][0]['amount_usd']]['value'],fee)
            else:self.assertIsNone(terms['fees'])

    def test_copy_approval_uses_served_ad_and_requires_text_only(self):
        from campaign_agent.placement_review import copy_approval
        from campaign_agent.evidence_construction import construct
        from campaign_agent.loaders import Repository
        from campaign_agent.source_packs import SourcePackBuilder
        repo=Repository()
        builder=SourcePackBuilder(repo)
        for cid in ('case_326','case_599'):
            e=construct(builder.build(repo.request(cid)))
            ids=[k.partition(':')[2] for k in e['tasks'] if k.startswith('delivery:')]
            self.assertEqual([copy_approval(e,k) for k in ids],
                             [False,True] if cid=='case_326' else [True,False])
            ad=e['inventory']['deliveries'][ids[0]]['ad_id']
            e['records'][ad]['fields']['media_path']='required.jpg'
            self.assertIsNone(copy_approval(e,ids[0]))

    def test_absent_cta_requires_affirmative_evidence_for_every_arm(self):
        from campaign_agent.semantic_extraction import construct,Compiler
        from campaign_agent.loaders import Repository
        from campaign_agent.source_packs import SourcePackBuilder
        from campaign_agent.checkpoint_io import read
        from campaign_agent.providers.openai_responses import parse_response
        from campaign_agent.ledger_validation import plain_value,typed_value
        repo=Repository()
        pack=SourcePackBuilder(repo).build(repo.request('case_166'))
        e=construct(pack)
        trace=next((repo.root/'work/final_run/clarifications').glob('case_166.*.json'))
        d=parse_response(read(trace)['raw_response'])['decisions']['comparison_ab-test_166']
        decision=dict(d,task='comparison:ab-test_166')
        compiler=Compiler(pack,e)
        value=plain_value(typed_value(compiler.compile(decision)['value']))
        self.assertIn('No CTA label in either arm',value['held_fixed'])
        with self.assertRaisesRegex(DataError,'CTA statement'):
            compiler.compile(dict(decision,varied=['CTA']))
        compiler.rows[e['comparisons']['ab-test_166'][0]]['changed_element']='Different opening line.'
        with self.assertRaisesRegex(DataError,'CTA statement'):compiler.compile(decision)

    def test_non_ad_operand_replacement_never_waives_actual_ad(self):
        from campaign_agent.semantic_extraction import process_response
        from campaign_agent.checkpoint_io import read
        from campaign_agent.loaders import Repository
        from campaign_agent.source_packs import SourcePackBuilder
        repo=Repository()
        pack=SourcePackBuilder(repo).build(repo.request('case_557'))
        selection=read(repo.root/'work/final_run/cases/case_557/extraction.json')['extraction_provenance']['selections']
        doc,report,kept=process_response(selection,pack,repo.root,{'mode':'live'})
        self.assertIsNotNone(doc)
        from campaign_agent.semantic_schema import decision_slots
        from campaign_agent.evidence_construction import construct
        slots=decision_slots(construct(pack))
        retained=[s.bind(selection['decisions'][s.wire_name]) for s in slots if not s.many]
        wire={'decisions':{'contribution':selection['decisions']['contribution']},'issues':[]}
        for old,ok in [('contribution:N1',True),('contribution:ad_50',False)]:
            result,_,_=process_response(wire,pack,repo.root,{'mode':'live'},retained,[old])
            self.assertEqual(result is not None,ok)

    def test_signed_language_uses_body_not_button(self):
        from campaign_agent.placement_review import copy_approval
        from campaign_agent.evidence_construction import construct
        from campaign_agent.loaders import Repository
        from campaign_agent.source_packs import SourcePackBuilder
        repo=Repository()
        pack=SourcePackBuilder(repo).build(repo.request('case_455'))
        e=construct(pack)
        self.assertFalse(copy_approval(e,'delivery_2265'))
        self.assertTrue(copy_approval(e,'delivery_2266'))
        ad=e['inventory']['deliveries']['delivery_2266']['ad_id']
        e['records'][ad]['fields']['ad_copy']='Shop Now'
        self.assertIsNone(copy_approval(e,'delivery_2266'))

    def test_optional_benchmark_stays_unknown(self):
        from campaign_agent.loaders import Repository
        from campaign_agent.row_validation import row_context
        repo=Repository()
        _,_,catalog=row_context(repo,repo.request('case_142'),repo.root/'work/final_run/cases/case_142/extraction.json')
        self.assertIsNone(catalog['references']['delivery_2039']['can_transfer_target'])

    def test_signed_bundle_distinguishes_aggregate_and_market_rates(self):
        from campaign_agent.loaders import Repository
        from campaign_agent.evidence_construction import construct
        from campaign_agent.source_packs import SourcePackBuilder
        from campaign_agent.signed_terms import fixed_bundle
        from campaign_agent.semantic_extraction import process_response
        from campaign_agent.providers.openai_responses import parse_response
        from campaign_agent.checkpoint_io import read,save
        from campaign_agent.planning import plan_case
        from tempfile import TemporaryDirectory
        from pathlib import Path
        repo=Repository()
        builder=SourcePackBuilder(repo)
        for c,total,cost in [('case_293',20,120),('case_442',17,100)]:
            q=repo.request(c)
            pack=builder.build(q)
            e=construct(pack)
            terms=fixed_bundle(e)
            self.assertEqual(len(terms['reservation']),3)
            doc=read(repo.root/'work/final_run/cases'/c/'extraction.json')
            with TemporaryDirectory(dir=repo.root/'work') as tmp:
                path=Path(tmp)/'extraction.json'
                save(path,doc)
                plan=plan_case(repo,q,path)
                self.assertEqual(plan['status'],'optimal')
                self.assertEqual(sum(v['allocation_usd'] for v in plan['allocations']),cost)
                self.assertEqual(sum(o.reward for o in plan['fixed_options'] if o.option_id in plan['fixed_option_ids']),total)
                self.assertEqual(plan['validation']['status'],'passed')
            e['records'][c]['fields']['question']=q.question.replace('cannot be prorated','may be prorated')
            self.assertIsNone(fixed_bundle(e))
