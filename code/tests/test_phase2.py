"""Production-boundary regression tests using reviewed offline interpretations."""
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import csv,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from campaign_agent.exact_json import dumps
from campaign_agent.ledger_validation import strict_loads
from campaign_agent.loaders import Repository
from campaign_agent.models import DataError,Status
from campaign_agent.source_packs import SourcePackBuilder
from campaign_agent.output_rows import assemble,HEADER
from campaign_agent.row_validation import row_context,validate_row
from campaign_agent.synthesis import validate_selection,synthesis_material,creative_permissions
from campaign_agent.comparison_analysis import reference_identity,analyze_comparison,DesignFacts
from campaign_agent.pooling import pool_compatibility
from campaign_agent.token_fit import assess,share_repeated_text,compact_sources
from tests.phase2_fixtures import write_fixture


class PhaseTwo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo=Repository();cls.tmp=TemporaryDirectory();cls.builder=SourcePackBuilder(cls.repo)
        cls.schema=synthesis_material(cls.repo.root)[1];cls.contexts={}
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def context(self,n):
        if n not in self.contexts:
            q=self.repo.request('case_'+n);path=Path(self.tmp.name)/(q.case_id+'.json')
            write_fixture(self.repo,q,self.builder.build(q),path)
            authority=self.repo.root/'work/m2/ledgers/case_01.json' if n=='01' else None
            plan,pack,catalog=row_context(self.repo,q,path,authority,self.builder)
            sel={'case_id':q.case_id,'comparison_ids':list(catalog['comparisons']),'test_design_ids':list(catalog['designs']),
                 'creative':[],'rationale_facts':['budget','unused']}
            self.contexts[n]=q,path,authority,plan,pack,catalog,sel
        return self.contexts[n]
    def metrics(self,n):
        *_,plan,pack,catalog,sel=self.context(n)
        return next(c.operands for c in plan['candidates'] if 'contributors' in c.operands)
    def test_independent_restatement_before_pool(self):
        o=self.metrics('161');self.assertEqual((o['spend_usd'],o['qualifying_outcomes']),(Decimal('638.85'),113))
        self.assertEqual((o['secondary'].operands['numerator'],o['secondary'].operands['denominator']),(57,545))
        self.assertIn('outcome-report_5217',o['cpa'].evidence_ids)
    def test_pending_verified_batch_retained(self):
        o=self.metrics('58');self.assertIsNone(o['qualifying_outcomes']);self.assertEqual(o['cpa'].status,Status.PENDING)
        self.assertEqual(len(o['contributors']),2);self.assertNotIn('outcome-report_5214',o['cpa'].evidence_ids)
    def test_unproven_pool_and_locked_image(self):
        self.assertIsNone(self.metrics('639')['cpa'].value)
        self.assertEqual(self.context('639')[3]['allocations'],[])
        self.assertEqual(self.context('639')[3]['validation']['status'],'passed')
    def test_disjoint_roster_combines_exact_operands(self):
        o=self.metrics('107');self.assertEqual(o['qualifying_outcomes'],168)
        self.assertEqual(o['spend_usd'],sum(m['operands']['spend_usd'] for m in o['contributors']))
    def test_cross_scope_household_overlap(self):
        a=next(iter(self.context('596')[5]['comparisons'].values()))
        self.assertEqual(a['causal_credit'],'limited');self.assertTrue(any('Overlap' in s for s in a['limitations']))
        self.assertIsNone(a['arm_results'][1]['qualifying_outcomes'])
        self.assertEqual(len(a['arm_results'][1]['contributors']),2)
    def test_flavor_and_composition(self):
        a=next(iter(self.context('32')[5]['comparisons'].values()))
        self.assertEqual(a['causal_target'],'package');self.assertEqual(a['individual_element_credit'],'unavailable')
        self.assertTrue(a['descriptive_differences'][0]['equal_spend'])
    def test_cta_vs_language(self):
        a,b=[next(iter(self.context(n)[5]['comparisons'].values())) for n in ['640','641']]
        self.assertIn('CTA',a['held_fixed']);self.assertIn('CTA',b['varied'])
        self.assertEqual(a['causal_target'],'copy language');self.assertEqual(b['causal_target'],'package')
    def test_open_verification_limited(self):
        a=next(iter(self.context('58')[5]['comparisons'].values()));self.assertTrue(any('Verification open' in x for x in a['limitations']))
    def test_repeated_design_rows_and_cross_arm_reuse(self):
        q,_,_,plan,_,_,_=self.context('32');rs=self.repo.case_records(q)['ab_tests']
        d=DesignFacts(rs[0].comparison_id,'randomized',('cup composition','flavor'),('audience',),True,True,True,False,False,())
        a=analyze_comparison(rs+[rs[0]],d,plan['candidates'],q.as_of)
        self.assertEqual(len(a['arm_results'][0]['delivery_ids']),1)
        with self.assertRaises(DataError):analyze_comparison(rs+[replace(rs[0],arm_id=rs[1].arm_id)],d,plan['candidates'],q.as_of)
    def test_actual_reference_identity(self):
        for n,d in [('190','delivery_2071'),('193','delivery_2078')]:
            pack=self.builder.build(self.repo.request('case_'+n))
            self.assertEqual(reference_identity(pack,d)['ad_source'],'campaign')
            with self.assertRaises(DataError):reference_identity(pack,d,'peer')
    def test_unsupported_visual_claim(self):
        _,_,_,_,_,catalog,sel=self.context('32')
        with self.assertRaises(DataError):validate_selection(dict(sel,creative=[{'ad_id':'ad_102','observation_id':'missing','action':'test_framing'}]),catalog,self.schema)
    def test_locked_crop_does_not_waive_original(self):
        _,_,_,_,_,catalog,sel=self.context('639');obs=next(k for k,v in catalog['observations'].items() if v['coverage']=='crop_view')
        with self.assertRaises(DataError):validate_selection(dict(sel,creative=[{'ad_id':'ad_188','observation_id':obs,'action':'apply_authorized_crop'}]),catalog,self.schema)
    def test_actual_booked_crop(self):
        q,_,_,plan,_,catalog,sel=self.context('457')
        with self.assertRaisesRegex(DataError,'required rendered crop'):assemble(q,plan,catalog,sel,self.schema)
    def test_synthesis_cannot_overwrite_numbers_or_permissions(self):
        *_,c,s=self.context('01')
        for k,v in [('allocation_usd',999),('approval_waiver',True),('fits_budget',True)]:
            with self.assertRaises(DataError):validate_selection(dict(s,**{k:v}),c,self.schema)
        with self.assertRaises(DataError):validate_selection(dict(s,rationale_facts=['invented']),c,self.schema)
    def test_independent_corruption_and_conditional_check(self):
        q,path,auth,plan,_,c,s=self.context('01');row=assemble(q,plan,c,s,self.schema)
        self.assertEqual(validate_row(row,self.repo,q,path,s,auth)['status'],'conditional')
        for k,v in [('unallocated_budget_usd','0'),('allocations_json','[]'),('decision_metrics_json','[]'),('evidence_refs_json','[{"source_id":"future-publication"}]'),('rationale','Guaranteed lift')]:
            self.assertEqual(validate_row(dict(row,**{k:v}),self.repo,q,path,s,auth)['status'],'failed')
    def test_infeasible_proposal_rollout_independent(self):
        q,_,_,plan,_,c,s=self.context('637');row=assemble(q,plan,c,s,self.schema)
        a=strict_loads(row['comparisons_json'])[0];self.assertIs(a['fits_budget'],False)
        self.assertEqual(a['available_for_test_usd'],Decimal(row['unallocated_budget_usd']));self.assertIsNone(a['estimated_cost_usd'])
    def test_integer_zero_budget_and_csv_roundtrip(self):
        import io
        q,_,_,plan,_,c,s=self.context('34');row=assemble(q,plan,c,s,self.schema);f=io.StringIO(newline='')
        writer=csv.DictWriter(f,fieldnames=HEADER);writer.writeheader();writer.writerow(row);f.seek(0)
        self.assertEqual(list(csv.DictReader(f)),[row]);self.assertEqual(Decimal(row['unallocated_budget_usd']),0)
    def test_token_bounds_and_lossless_binding_text(self):
        q,_,_,_,pack,_,_=self.context('32');compact=compact_sources(pack)
        self.assertIn(q.question,dumps(compact).replace('\\\"','"'))
        doc={'one':q.question,'two':[q.question]};wire=share_repeated_text(doc)
        self.assertEqual(wire['strings'][wire['document']['one']['$text']],q.question)
        self.assertEqual(assess({'max_output_tokens':1},1000)['status'],'proven_fit')
        self.assertIn('blocked',assess({'input':q.question*100,'max_output_tokens':1},1000)['status'])

    def test_compatible_proof_rejects_mismatch_duplicate_and_overlap(self):
        from campaign_agent.constraints import read_reviewed_ledger
        from campaign_agent.candidates import Candidate
        from fractions import Fraction
        q,path,_,_,_,_,_=self.context('107')
        facts,registry=read_reviewed_ledger(path,self.repo,q)
        key=next(k for k in facts if k.startswith('pool:'));proof=facts[key]
        scope,ad=key.split(':')[1].split('/')
        members=[Candidate(scope+'/'+ad,scope,ad,i,0,Fraction(0),(),(),{'semantic_rule':facts['delivery:'+i].value},q.objective)
                 for i in proof.value['delivery_ids']]
        self.assertTrue(pool_compatibility(members,proof,registry)['disjoint'])
        bad=replace(members[0],operands={'semantic_rule':dict(members[0].operands['semantic_rule'],stage='funnel')})
        for group,assertion in [([bad,members[1]],proof),(members+[members[0]],proof),(members,replace(proof,value=dict(proof.value,disjoint=False)))]:
            with self.assertRaises(DataError):pool_compatibility(group,assertion,registry)
    def test_zero_value_and_unknown_are_distinct_after_serialization(self):
        from campaign_agent.metrics import cpa
        from campaign_agent.output_rows import metric_row
        q,_,_,plan,_,_,_=self.context('34');c=plan['candidates'][0]
        q=replace(q,objective='max_confirmed_outcomes')
        for count,status in [(0,Status.CONFIRMED),(None,Status.PENDING)]:
            row=metric_row(replace(c,operands={**c.operands,'qualifying_outcomes':count,'cpa':cpa(Decimal(12),count,status)}),q)
            self.assertEqual(strict_loads(dumps(row))['primary']['value'],count)
    def test_synthesis_repair_isolated_and_stage_accounted(self):
        import sqlite3
        from unittest.mock import patch
        from campaign_agent.config import load_config
        from campaign_agent.providers.openai_responses import ReplayTransport,OpenAIResponsesAdapter
        from campaign_agent.api_budget import ApiBudget
        from campaign_agent.synthesis import synthesize
        *_,catalog,selection=self.context('32')
        class Replay(ReplayTransport):
            calls=0
            def send(self,payload,**kwargs):
                self.calls+=1
                data=selection if self.calls==2 else dict(selection,allocation_usd=0)
                return {'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':dumps(data)}]}]}
        with TemporaryDirectory() as directory,patch('socket.socket.connect',side_effect=AssertionError) as sock:
            tmp=Path(directory);config=replace(load_config(self.repo.root,self.repo.root/'.env.example',environ={}),api_key='offline',allow_paid_calls=True,budget_state_path=tmp/'wallet.sqlite')
            transport=Replay();adapter=OpenAIResponsesAdapter(config,transport,ApiBudget(config,isolated=True),mode='replay',token_counter=lambda _:1)
            kwargs=dict(adapter=adapter,cache_dir=tmp/'cache',trace_dir=tmp/'trace',explicit_final_run=True)
            self.assertEqual(synthesize(self.repo,catalog,config,**kwargs),selection)
            self.assertEqual(synthesize(self.repo,catalog,config,**kwargs),selection)
            self.assertEqual(transport.calls,2);sock.assert_not_called()
            from contextlib import closing
            with closing(sqlite3.connect(config.budget_state_path)) as db:
                self.assertEqual(db.execute('select stage,count(*) from api_attempts group by stage').fetchall(),[('recommendation_synthesis',2)])
    def test_brief_copy_and_platform_cta_are_proposed(self):
        q,_,_,plan,_,catalog,selection=self.context('32')
        ad=plan['allocations'][0]['ad_variant_id']
        oid=next(i for i,o in catalog['observations'].items() if ad in o['ads'])
        s=dict(selection,creative=[{'ad_id':ad,'observation_id':oid,'action':'propose_image_brief'}])
        item=strict_loads(assemble(q,plan,catalog,s,self.schema)['creative_recommendations_json'])[0]
        self.assertIsNone(item['ad_variant_id']);self.assertIn(catalog['ad_fields'][ad]['ad_copy'],item['proposed_change'])
    def test_extracted_ledger_to_comparison_row(self):
        from tests.m4a_fixtures import make_entry,quote
        from campaign_agent.ledger_validation import validate_extraction
        q,path,_,_,pack,_,selection=self.context('32')
        raw=strict_loads((self.repo.root/'code/tests/fixtures/m4a/case_32.response.json').read_text())
        reviewed=strict_loads(path.read_text())['facts']
        for key,kind in [('comparison:ab-test_32','comparison_design'),('proposed_design:followup','future_test_design')]:
            f=reviewed[key]
            refs=[quote(s['source_id'],s['field'],s['quote']) for s in f['sources']]
            raw['entries'].append(make_entry(kind,key,f['value'],refs,pack))
        ledger,verdict=validate_extraction(raw,pack,self.repo.root,{'mode':'replay'})
        self.assertTrue(verdict['planning_bindings_ready'],verdict)
        target=Path(self.tmp.name)/'extracted32.json';target.write_text(dumps(ledger))
        plan,_,catalog=row_context(self.repo,q,target)
        row=assemble(q,plan,catalog,selection,self.schema)
        self.assertEqual(validate_row(row,self.repo,q,target,selection)['status'],'passed')
    def test_reference_extract_and_peer_idea_remain_distinct(self):
        q,_,_,plan,_,catalog,sel=self.context('190')
        oid=next(i for i,o in catalog['observations'].items() if 'ad_105' in o['ads'])
        selection=dict(sel,creative=[{'action':'adapt_peer_composition','ad_id':'ad_105','observation_id':oid}])
        row=assemble(q,plan,catalog,selection,self.schema)
        self.assertIsNone(strict_loads(row['creative_recommendations_json'])[0]['ad_variant_id'])
        self.assertFalse(catalog['references']['delivery_2071']['can_transfer_target'])
