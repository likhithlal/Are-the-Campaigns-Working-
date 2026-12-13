import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dataclasses import replace
from datetime import date
from decimal import Decimal
from fractions import Fraction
from itertools import product
import json
import random
import tempfile
import unittest

from campaign_agent.candidates import Candidate, Component, FixedOption, Gate, Problem, RateRule, Resource, bounded_rate, build_problem
from campaign_agent.cli import source_registry
from campaign_agent.constraints import ReviewedFact, SourceSpan
from campaign_agent.exact_json import cents, dumps, usd
from campaign_agent.loaders import Repository
from campaign_agent.metrics import ContributionTerms, cpa, net_value, secondary_percentage
from campaign_agent.models import Ad, Brief, DataError, Delivery, Limit, OutcomeSnapshot, Provenance, Request, Scope, SecondarySnapshot, Status
from campaign_agent.optimizer import Solution, optimize
from campaign_agent.plan_validation import validate_plan
from campaign_agent.planning import plan_case
from campaign_agent.snapshots import MeasurementSelector, select_snapshot
from campaign_agent.test_feasibility import TestArm, TestFee, TestTerms, test_feasibility
from tests.m2_fixtures import CASES, write_ledgers

D = Decimal
DAY = date(2026, 6, 5)
SRC = Provenance('/fixture', 'fixture', 'fixture')


def candidate(key, reward=1, maximum=100):
    scope, ad = key.split('/')
    return Candidate(key, scope, ad, 'delivery-'+key, maximum, Fraction(reward),
                     (Gate(True,'Reviewed evidence',('source',)),), ('source',), {}, 'max_confirmed_outcomes')


def problem(candidates, budget=200, resources=(), fixed=(), fixed_only=False, rules=()):
    return Problem('synthetic',budget,'max_confirmed_outcomes',tuple(candidates),tuple(resources),tuple(fixed),fixed_only,tuple(rules))


def exhaustive(problem):
    """Independent Cartesian cent-allocation oracle. No production solver calls."""
    keys = [c.key for c in problem.candidates]
    best = Fraction(0)
    for purchases in product((False,True), repeat=len(problem.fixed)):
        purchased = [o for o,yes in zip(problem.fixed,purchases) if yes]
        tags = [tag for option in purchased for tag in option.exclusive_tags]
        if len(tags) != len(set(tags)):
            continue
        base = {key:0 for key in keys}
        fixed_reward = sum((o.reward for o in purchased),Fraction(0))
        for o in purchased:
            for part in o.components:
                base[part.candidate_key] += part.amount_cents
        ranges = [range(1) if problem.fixed_only or not c.fundable else range(c.maximum_cents+1) for c in problem.candidates]
        for residual in product(*ranges):
            amounts = {key:base[key]+v for key,v in zip(keys,residual)}
            if sum(amounts.values()) > problem.budget_cents:
                continue
            if any(amounts[c.key]>c.maximum_cents or (amounts[c.key] and not c.fundable) for c in problem.candidates):
                continue
            if any(sum(amounts.get(k,0) for k in r.members)>r.cap_cents for r in problem.resources):
                continue
            value = fixed_reward+sum((Fraction(v)*c.reward_per_cent for c,v in zip(problem.candidates,residual)),Fraction(0))
            best=max(best,value)
    return best


def synthetic_bundle(count=10, secondary_n=1, secondary_den=20, limit=None):
    request=Request('case','campaign','Fund current eligible supplied ads using historical qualifying outcome efficiency.',DAY,DAY,D(10),
                    'cost_per_outcome','success',None,None,'quality','<=',D(10),source=SRC)
    scope=Scope('scope','case','US','city','eligible reviewed audience','Facebook','feed',None,None,None,None,1,D(10),source=SRC)
    ad=Ad('ad','campaign',None,None,'','campaign','brand',source=SRC)
    delivery=Delivery('delivery','scope',DAY,100,20,None,None,D(20),'ad',source=SRC)
    outcome=OutcomeSnapshot('outcome','delivery','success','outcome',count,DAY,None,None,source=SRC)
    secondary=SecondarySnapshot('secondary','delivery','quality',secondary_n,secondary_den,7,DAY,None,source=SRC)
    brief=Brief('campaign','One confirmed qualifying success per eligible subject under the reviewed window.',source=SRC)
    bundle={'request':request,'brief':brief,'scopes':[scope],'ads':[ad],'deliveries':[delivery],
            'outcome_reports':[outcome],'secondary_reports':[secondary],'ad_limits':[] if limit is None else [limit]}
    registry=source_registry([request,scope,ad,delivery,outcome,secondary,brief])
    text='Reviewed audience, stage, qualifying definition and seven-day window. 7 10'
    span=SourceSpan('/review','review','text',text,0,len(text));registry[('/review','review','text')]=text
    facts={'review':ReviewedFact({'binding_rules_complete':True,'fill_policy':'historical_efficiency','secondary_level':'placement'},(span,),'Reviewed complete rules.'),
           'delivery:delivery':ReviewedFact({'cohort_scope_id':'scope','compatible_audience':True,'event':'success','stage':'outcome','definitions':[None],
             'outcome_window_resolution':'Reviewed window','secondary_window_days':7,'approved':True,'minimum_outcomes':None},(span,),'Explicit reviewed semantics.')}
    class FixtureRepository:
        def case_records(self, req): return bundle
    return FixtureRepository(),request,bundle,facts,registry


class BoundaryTests(unittest.TestCase):
    def test_same_event_different_stages(self):
        rows=[OutcomeSnapshot('out','d','same','outcome',10,DAY,None,None,source=SRC),
              OutcomeSnapshot('funnel','d','same','funnel',500,DAY,None,None,source=SRC)]
        selector=MeasurementSelector('d','same','cohort',(None,),None,True,'Reviewed stage',('source',),stage='outcome')
        selected=select_snapshot(rows,DAY,selector)
        self.assertEqual(selected.selected.report_id,'out')
        self.assertEqual(len(selected.excluded),1)

    def test_explicit_stream_type_with_missing_secondary_window(self):
        selector=MeasurementSelector('d','quality','cohort',(),None,True,'Reviewed',('source',),stream_type='secondary',stage=None)
        with self.assertRaisesRegex(DataError,'window'):
            select_snapshot([],DAY,selector)

    def test_unique_but_wrong_window_not_fundable(self):
        repo,req,bundle,facts,registry=synthetic_bundle()
        bundle['secondary_reports']=[replace(bundle['secondary_reports'][0],window_days=3)]
        result=build_problem(repo,req,facts,registry)
        self.assertFalse(result.candidates[0].fundable)
        self.assertEqual(optimize(result).allocations,())

    def test_unique_but_unreviewed_semantics_block(self):
        repo,req,bundle,facts,registry=synthetic_bundle()
        del facts['delivery:delivery']
        self.assertEqual(optimize(build_problem(repo,req,facts,registry)).status,'blocked')

    def test_pending_numeric_never_fundable_metric(self):
        self.assertIsNone(cpa(10,5,Status.PENDING).value)
        quality=secondary_percentage(1,20,'<=',10,Status.PENDING)
        self.assertIsNone(quality.value)
        self.assertIsNone(quality.meets_limit)

    def test_unbacked_contribution_rejected(self):
        with self.assertRaisesRegex(DataError,'source-backed'):
            net_value(10,5,ContributionTerms(D(26),None,True,True,('id-only',)),Status.CONFIRMED)

    def test_json_numeric_roundtrip(self):
        text=dumps({'money':D('12345678901234567890.29'),'rate':D('8.33'),'fraction_rate':Fraction(25,3),'missing':None})
        result=json.loads(text,parse_float=D)
        self.assertIsInstance(result['money'],D)
        self.assertEqual(result['money'],D('12345678901234567890.29'))
        self.assertEqual(result['rate'],D('8.33'))
        self.assertIsInstance(result['fraction_rate'],(int,D))
        self.assertEqual(result['fraction_rate_exact'],{'numerator':25,'denominator':3})
        self.assertIsNone(result['missing'])
        for bad in [D('NaN'),D('Infinity'),0.1]:
            with self.assertRaises(DataError):dumps(bad)

    def test_large_integer_cents_roundtrip(self):
        amount=123456789012345678901234567890123456789
        self.assertEqual(cents(json.loads(dumps(usd(amount)),parse_float=D)),amount)

    def test_inconsistent_confirmed_count_rejected(self):
        with self.assertRaises(DataError):cpa(10,None,Status.CONFIRMED)
        with self.assertRaises(DataError):secondary_percentage(None,20,'<=',10,Status.CONFIRMED)

    def test_pooling_id_tuple_does_not_prove_disjointness(self):
        from campaign_agent.metrics import PoolMember, pooled_cpa
        members=[PoolMember('d',cpa(10,5,Status.CONFIRMED),'matching')]
        with self.assertRaisesRegex(DataError,'source-backed'):
            pooled_cpa(members,'matching',('an-id',))

    def test_net_per_media_does_not_deduct_twice(self):
        from campaign_agent.metrics import net_value_per_media_usd
        text='Signed retained-order value 26 already includes incentive treatment.'
        span=SourceSpan('/fixture','terms','text',text,0,len(text))
        fact=ReviewedFact({'unit_contribution':D(26),'incentive':None,'incentive_already_included':True},(span,),'Reviewed effective contribution.')
        terms=ContributionTerms.from_fact(fact,{('/fixture','terms','text'):text})
        metric=net_value_per_media_usd(D(61),15,terms,Status.CONFIRMED)
        self.assertEqual(metric.name,'net_value_per_media_usd')
        self.assertEqual(metric.exact_ratio,Fraction(329,61))
        self.assertIsNone(net_value(D(61),15,terms,Status.PENDING).value)

    def test_money_precision(self):
        self.assertEqual(cents(D('.29')),29)
        for bad in [D('.001'),D(-1),0.1]:
            with self.assertRaises(DataError):cents(bad)


class CandidateTests(unittest.TestCase):
    def test_absent_zero_and_positive_limit_distinct(self):
        repo,req,bundle,facts,registry=synthetic_bundle()
        absent=build_problem(repo,req,facts,registry).candidates[0]
        self.assertIsNone(absent.operands['limit_selection'].selected)
        row=Limit('zero','scope','ad',D(0),None,DAY,DAY,'Closed',source=SRC)
        bundle['ad_limits']=[row]
        zero=build_problem(repo,req,facts,registry).candidates[0]
        self.assertEqual(zero.maximum_cents,0)
        bundle['ad_limits']=[replace(row,max_spend_usd=D(3))]
        positive=build_problem(repo,req,facts,registry).candidates[0]
        self.assertEqual(positive.maximum_cents,300)

    def test_capacity_zero_and_unresolved_positive(self):
        repo,req,bundle,facts,registry=synthetic_bundle()
        row=Limit('capacity','scope','ad',D(10),0,DAY,DAY,'capacity',source=SRC)
        bundle['ad_limits']=[row]
        self.assertFalse(build_problem(repo,req,facts,registry).candidates[0].fundable)
        bundle['ad_limits']=[replace(row,remaining_capacity=12)]
        self.assertEqual(optimize(build_problem(repo,req,facts,registry)).status,'blocked')

    def test_minimum_gate_equality(self):
        repo,req,bundle,facts,registry=synthetic_bundle()
        rule=dict(facts['delivery:delivery'].value);rule['minimum_outcomes']=10
        facts['delivery:delivery']=replace(facts['delivery:delivery'],value=rule)
        self.assertTrue(build_problem(repo,req,facts,registry).candidates[0].fundable)
        bundle['outcome_reports']=[replace(bundle['outcome_reports'][0],count=9)]
        self.assertFalse(build_problem(repo,req,facts,registry).candidates[0].fundable)

    def test_secondary_equality_and_pending_exclusion(self):
        repo,req,bundle,facts,registry=synthetic_bundle(secondary_n=2)
        self.assertTrue(build_problem(repo,req,facts,registry).candidates[0].fundable)
        bundle['secondary_reports']=[replace(bundle['secondary_reports'][0],numerator=None)]
        self.assertFalse(build_problem(repo,req,facts,registry).candidates[0].fundable)

    def test_wrong_case_and_unapproved(self):
        repo,req,bundle,facts,registry=synthetic_bundle()
        rule=dict(facts['delivery:delivery'].value);rule['approved']=False
        facts['delivery:delivery']=replace(facts['delivery:delivery'],value=rule)
        self.assertFalse(build_problem(repo,req,facts,registry).candidates[0].fundable)
        bundle['scopes']=[replace(bundle['scopes'][0],case_id='other')]
        with self.assertRaisesRegex(DataError,'ownership'):
            build_problem(repo,req,facts,registry)


class OptimizerTests(unittest.TestCase):
    def test_scope_ad_cap_is_not_global_ad_cap(self):
        p=problem([candidate('s1/ad',maximum=70),candidate('s2/ad',maximum=90)])
        result=optimize(p)
        self.assertEqual(dict(result.allocations),{'s1/ad':70,'s2/ad':90})

    def test_scope_and_simultaneous_shared_resources(self):
        a,b,c=[candidate(k) for k in ('s/a','s/b','t/c')]
        resources=[Resource('scope',100,frozenset([a.key,b.key]),'scope',('scope',)),
                   Resource('shared',150,frozenset([a.key,b.key,c.key]),'shared',('signed',))]
        result=optimize(problem([a,b,c],resources=resources))
        self.assertEqual(sum(v for _,v in result.allocations),150)
        self.assertTrue(validate_plan(problem([a,b,c],resources=resources),result)['status']=='passed')

    def test_nonpositive_marginal_net_value_unfunded(self):
        cs=[candidate('s/positive',3),candidate('s/zero',0),candidate('s/negative',-1)]
        self.assertEqual(dict(optimize(problem(cs)).allocations),{'s/positive':100})

    def test_cent_budget_and_tie_determinism(self):
        cs=[candidate('s/b',maximum=3),candidate('s/a',maximum=3)]
        self.assertEqual(optimize(problem(cs,budget=1)).allocations,(('s/a',1),))
        self.assertEqual(optimize(problem(cs,budget=1)),optimize(problem(list(reversed(cs)),budget=1)))

    def test_greedy_counterexample_is_explicitly_unsupported(self):
        a,b,c=[candidate('s/'+name,reward=Fraction(value,100)) for name,value in [('A',3),('B',2),('C',2)]]
        resources=[Resource('AB',100,frozenset([a.key,b.key]),'shared',('AB',)),Resource('AC',100,frozenset([a.key,c.key]),'shared',('AC',))]
        result=optimize(problem([a,b,c],resources=resources))
        self.assertEqual(result.status,'blocked')
        self.assertIn('non-laminar',result.issues[0])
        self.assertEqual(b.reward_per_cent*100+c.reward_per_cent*100,4)

    def test_fixed_block_and_residual_joint_optimization(self):
        a,b=candidate('s/a',1,3),candidate('s/b',2,3)
        fixed=FixedOption('block',(Component(a.key,3,Fraction(5)),),Fraction(5),frozenset(),('quote',))
        p=problem([a,b],budget=3,fixed=[fixed])
        result=optimize(p)
        self.assertEqual(result.fixed_option_ids,())
        self.assertEqual(result.objective_value,6)
        self.assertEqual(result.objective_value,exhaustive(p))

    def test_zero_spend_cannot_support_floor_projection(self):
        from campaign_agent.candidates import build_fixed_options
        c=replace(candidate('s/a'),operands={'spend_usd':D(0),'qualifying_outcomes':5})
        quote='Signed $1 reservation.'
        span=SourceSpan('/fixture','quote','text',quote,0,len(quote))
        fact=ReviewedFact({'option_id':'one','projection':'historical_floor','components':[
            {'scope_id':'s','ad_id':'a','price_usd':D(1)}],'exclusive_tags':[]},(span,),'Reviewed indivisible reservation.')
        request=type('RequestFixture',(),{'objective':'max_confirmed_outcomes'})()
        with self.assertRaisesRegex(DataError,'positive historical spend'):
            build_fixed_options([c],{'reservation:one':fact},request)

    def test_identical_fixed_ties_independent_of_input_order(self):
        a=candidate('s/a',0,1)
        first=FixedOption('a-option',(Component(a.key,1,Fraction(2)),),Fraction(2),frozenset(['slot']),('quote',))
        second=replace(first,option_id='b-option')
        p=problem([a],budget=1,fixed=[first,second],fixed_only=True)
        self.assertEqual(optimize(p).fixed_option_ids,('a-option',))
        self.assertEqual(optimize(p),optimize(replace(p,fixed=(second,first))))

    def test_fixed_negative_value_and_no_partial_blocks(self):
        a=candidate('s/a',0,100)
        fixed=FixedOption('block',(Component(a.key,100,Fraction(1)),),Fraction(-1),frozenset(),('quote',))
        self.assertEqual(optimize(problem([a],budget=50,fixed=[fixed],fixed_only=True)).allocations,())
        self.assertEqual(optimize(problem([a],budget=100,fixed=[fixed],fixed_only=True)).allocations,())

    def test_bundle_aggregate_and_required_component_gates(self):
        a,b=candidate('s/a'),candidate('t/b')
        fixed=FixedOption('bundle',(Component(a.key,50,Fraction(10),2,10),Component(b.key,50,Fraction(10),0,20)),Fraction(20),frozenset(),('quote',))
        p=problem([a,b],fixed=[fixed],fixed_only=True,rules=[RateRule('<=',D(10),False,('gate',))])
        self.assertEqual(optimize(p).fixed_option_ids,('bundle',))
        per_market=replace(p,rate_rules=p.rate_rules+(RateRule('<=',D(10),True,('market',)),))
        self.assertEqual(optimize(per_market).allocations,())
        bad=replace(a,gates=(Gate(False,'Required component fails',('audit',)),))
        self.assertEqual(optimize(replace(p,candidates=(bad,b))).allocations,())

    def test_independent_cent_oracle_120_instances(self):
        rng=random.Random(9281)
        for i in range(120):
            cs=[candidate('s/'+name,Fraction(rng.randint(-2,6),rng.randint(1,3)),rng.randint(0,4)) for name in 'abc']
            resources=(Resource('AB',rng.randint(0,6),frozenset(c.key for c in cs[:2]),'scope',('source',)),)
            fixed=()
            if i>=80:
                fixed=(FixedOption('one',(Component(cs[0].key,rng.randint(1,3),Fraction(1)),),Fraction(rng.randint(-1,8)),frozenset(),('quote',)),)
            p=problem(cs,budget=rng.randint(0,7),resources=resources,fixed=fixed)
            actual=optimize(p)
            self.assertEqual(actual.status,'optimal')
            self.assertEqual(actual.objective_value,exhaustive(p),(i,p,actual))
            self.assertEqual(validate_plan(p,actual)['status'],'passed')


class FeasibilityTests(unittest.TestCase):
    def terms(self):
        return TestTerms((TestArm('a',11,'eligible people',20,D(25),'flat',5),TestArm('b',7,'eligible people',20,D(25),'flat',4)),
                         (TestFee('setup',D(6),('comparison',)),),True,'independent_parallel',None,DAY,2,date(2026,6,10),True,True,('signed terms',))

    def test_both_arms_fee_once_exact_budget_and_parallel_days(self):
        result=test_feasibility(self.terms(),10000,4400)
        self.assertEqual(result['estimated_cost_usd'],D(56))
        self.assertTrue(result['fits_budget'])
        self.assertEqual(result['delivery_days'],3)
        self.assertEqual(result['result_date'],date(2026,6,10))
        self.assertTrue(result['fits_deadline'])
        self.assertEqual(result['available_for_test_usd'],D(56))

    def test_fee_applicability_and_charge_basis(self):
        fees=(TestFee('arm-setup',D(3),('a','b'),'per_applicable_arm'),)
        result=test_feasibility(replace(self.terms(),fees=fees),10000,0)
        self.assertEqual(result['one_time_fees_usd'],D(6))
        with self.assertRaisesRegex(DataError,'applicability'):
            test_feasibility(replace(self.terms(),fees=(TestFee('bad',D(3),('missing',)),)),10000,0)

    def test_insufficient_sample(self):
        terms=self.terms();terms=replace(terms,arms=(replace(terms.arms[0],available_sample=10),terms.arms[1]))
        self.assertFalse(test_feasibility(terms,10000,0)['sample_sufficient'])

    def test_absent_result_deadline_omits_flag(self):
        result=test_feasibility(replace(self.terms(),result_deadline=None),10000,0)
        self.assertNotIn('fits_deadline',result)

    def test_missing_scheduling_explicit(self):
        terms=self.terms();terms=replace(terms,arms=(replace(terms.arms[0],daily_throughput=None),terms.arms[1]))
        result=test_feasibility(terms,10000,0)
        self.assertIsNone(result['fits_deadline'])
        self.assertEqual(result['status'],'unresolved')

    def test_unknown_fee_not_assumed_zero(self):
        result=test_feasibility(replace(self.terms(),fees=None,price_schedule_complete=False),10000,7000)
        self.assertIsNone(result['estimated_cost_usd'])
        self.assertEqual(result['minimum_known_cost_usd'],D(50))
        self.assertFalse(result['fits_budget'])

    def test_known_fee_is_included_in_lower_bound_with_incomplete_schedule(self):
        result=test_feasibility(replace(self.terms(),price_schedule_complete=False),10000,4500)
        self.assertEqual(result['minimum_known_cost_usd'],D(56))
        self.assertFalse(result['fits_budget'])
        self.assertIsNone(result['estimated_cost_usd'])

    def test_unknown_throughput_unresolved_even_without_deadline(self):
        terms=self.terms();terms=replace(terms,result_deadline=None,throughput_mode=None)
        result=test_feasibility(terms,10000,0)
        self.assertIsNone(result['delivery_days'])
        self.assertEqual(result['status'],'unresolved')
        self.assertNotIn('fits_deadline',result)

    def test_approval_independent_and_tests_do_not_debit_rollout(self):
        result=test_feasibility(replace(self.terms(),creative_approved=None),10000,4000)
        self.assertTrue(result['fits_budget'])
        self.assertEqual(result['status'],'unresolved')
        p=problem([candidate('s/a',maximum=40)],budget=100)
        solution=optimize(p)
        checked=validate_plan(p,solution,self.terms())
        self.assertEqual(solution.unallocated_cents,60)
        self.assertEqual(checked['unallocated_cents'],60)

    def test_per_recipient_pricing_and_shared_schedule(self):
        terms=self.terms();terms=replace(terms,arms=(replace(terms.arms[0],media_price=D(2),pricing_basis='per_recipient'),terms.arms[1]),
                                        throughput_mode='shared_total',shared_daily_throughput=5)
        result=test_feasibility(terms,10000,0)
        self.assertEqual(result['estimated_cost_usd'],D(53))
        self.assertEqual(result['delivery_days'],4)
        self.assertFalse(result['fits_deadline'])

    def test_bounded_rates_equality(self):
        good=bounded_rate(0,2,100,D(2));bad=bounded_rate(1,2,100,D(2))
        self.assertEqual(good['worst_pct'],2)
        self.assertTrue(good['passes_worst_case'])
        self.assertEqual(bad['worst_pct'],3)
        self.assertFalse(bad['passes_worst_case'])
        self.assertEqual(bad['maximum_additional_failures'],1)


class ValidatorTests(unittest.TestCase):
    def test_corrupted_money_budget_keys_gates_caps_and_objective(self):
        p=problem([candidate('s/a',maximum=100)],resources=[Resource('shared',70,frozenset(['s/a']),'cap',('source',))])
        valid=optimize(p)
        for changed in [replace(valid,allocations=(('s/a',71),),unallocated_cents=129),
                        replace(valid,allocations=(('s/a',D(70)),)),replace(valid,unallocated_cents=0),
                        replace(valid,allocations=(('s/a',35),('s/a',35))),
                        replace(valid,allocations=(('wrong/key',70),)),replace(valid,objective_value=999)]:
            self.assertEqual(validate_plan(p,changed)['status'],'failed')
        bad=replace(p,candidates=(replace(p.candidates[0],gates=(Gate(False,'failed',('audit',)),)),))
        self.assertEqual(validate_plan(bad,valid)['status'],'failed')

    def test_corrupted_bundle_and_test_claim(self):
        a=candidate('s/a',maximum=100)
        fixed=FixedOption('block',(Component(a.key,100,Fraction(2)),),Fraction(2),frozenset(),('quote',))
        p=problem([a],fixed=[fixed],fixed_only=True)
        valid=optimize(p)
        self.assertEqual(validate_plan(p,replace(valid,allocations=(('s/a',50),),unallocated_cents=150))['status'],'failed')
        terms=FeasibilityTests().terms()
        self.assertEqual(validate_plan(p,valid,terms,{'fits_budget':True})['status'],'failed')


class RealM2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo=Repository()
        cls.tmp=tempfile.TemporaryDirectory();cls.addClassCleanup(cls.tmp.cleanup)
        cls.directory=Path(cls.tmp.name)
        write_ledgers(cls.repo,cls.directory)
        cls.plans={cid:plan_case(cls.repo,cls.repo.request(cid),cls.directory/(cid+'.json')) for cid in CASES}

    def test_five_cases_against_sample_oracle(self):
        from tests.calibration import sample_plans
        oracle=sample_plans(self.repo.dataset)
        for case in ['case_01','case_12','case_32','case_34','case_637']:
            p=self.plans[case];expected=oracle[case]
            actual=sorted((a['scope_id'],a['ad_variant_id'],a['allocation_usd']) for a in p['allocations'])
            sample=sorted((a['scope']['scope_id'],a['ad_variant_id'],D(str(a['allocation_usd']))) for a in expected['allocations_json'])
            self.assertEqual(actual,sample)
            self.assertEqual(p['unallocated_budget_usd'],expected['unallocated_budget_usd'])
            self.assertEqual(p['validation']['status'],'conditional' if case=='case_01' else 'passed')
        p=self.plans['case_01']
        self.assertEqual(p['status'],'conditional')
        self.assertEqual(len(p['validation']['unresolved_checks']),1)
        self.assertEqual(p['validation']['unresolved_checks'][0]['code'],'capacity_units')
        affected=next(c for c in p['candidates'] if c.key=='scope_110/ad_12')
        self.assertFalse(affected.fundable)
        self.assertTrue(affected.conditionally_fundable)
        self.assertEqual(affected.operands['limit_selection'].selected.remaining_capacity,12)

    def test_637_media_lower_bound_and_unknown_fee_total(self):
        t=self.plans['case_637']['test_feasibility']
        self.assertEqual(t['estimated_media_cost_usd'],D(50))
        self.assertEqual(t['available_for_test_usd'],D(30))
        self.assertFalse(t['fits_budget'])
        self.assertIsNone(t['estimated_cost_usd'])

    def test_164_signed_seven_day_selection(self):
        p=self.plans['case_164']
        c=next(c for c in p['candidates'] if c.delivery_id=='delivery_923')
        selected=c.operands['outcome_selection']
        self.assertEqual((selected.selected.report_id,selected.selected.count),('outcome-report_1879',23))
        self.assertEqual({r.source_id for r in selected.excluded},{'outcome-report_5212','outcome-report_1882'})

    def test_latest_shared_cap_110_replaces_133(self):
        p=self.plans['case_82']
        resource=next(r for r in p['resources'] if r.resource_id.startswith('shared:'))
        self.assertEqual(resource.cap_cents,11000)
        self.assertEqual(sum(a['allocation_usd'] for a in p['allocations']),110)
        self.assertEqual({c.ad_id for c in p['candidates']},{'ad_135','ad_136'})

    def test_fixed_outcome_and_net_value_from_source_operands(self):
        outcome=self.plans['case_54'];net=self.plans['case_59']
        self.assertEqual(outcome['objective_value_exact'],11)
        self.assertEqual(outcome['unallocated_budget_usd'],D(10))
        self.assertEqual(net['objective_value_exact'],Fraction(D('46.65')))
        self.assertEqual(net['fixed_option_ids'],('ad_101-reservation',))
        chosen=next(o for o in net['fixed_options'] if o.option_id=='ad_101-reservation')
        self.assertEqual(chosen.components[0].outcomes,21)

    def test_actual_bundle_distinction(self):
        aggregate=self.plans['case_293'];market=self.plans['case_442']
        self.assertEqual(aggregate['objective_value_exact'],20)
        self.assertEqual(set(aggregate['fixed_option_ids']),{'seattle','boston'})
        self.assertEqual(market['objective_value_exact'],17)
        self.assertEqual(market['fixed_option_ids'],('bundle',))
        self.assertEqual(market['unallocated_budget_usd'],D(20))

    def test_actual_bounded_gate_pair(self):
        for case,passing,rate in [('case_642',True,2),('case_643',False,3)]:
            p=self.plans[case];candidate=next(c for c in p['candidates'] if c.ad_id=='ad_191')
            bound=candidate.operands['bounded_gate']
            self.assertEqual(bound['worst_pct'],rate)
            self.assertEqual(bound['passes_worst_case'],passing)
            self.assertEqual(candidate.fundable,passing)

    def test_production_pipeline_has_no_oracle_or_test_module_dependency(self):
        from unittest.mock import patch
        import ast
        production=Path(__file__).resolve().parents[1]/'campaign_agent'
        for file in production.glob('*.py'):
            tree=ast.parse(file.read_text())
            for node in ast.walk(tree):
                if isinstance(node,ast.ImportFrom):
                    self.assertFalse((node.module or '').startswith('tests'))
                if isinstance(node,ast.Constant) and isinstance(node.value,str):
                    self.assertNotIn('sample_output.csv',node.value)
        original=Path.open
        def guarded(path,*args,**kwargs):
            if path.name=='sample_output.csv':raise AssertionError('production read oracle')
            return original(path,*args,**kwargs)
        with patch.object(Path,'open',guarded):
            plan_case(self.repo,self.repo.request('case_32'),self.directory/'case_32.json')

    def test_deterministic_and_numeric_previews(self):
        for case in CASES:
            plan=plan_case(self.repo,self.repo.request(case),self.directory/(case+'.json'))
            self.assertEqual(dumps(plan),dumps(self.plans[case]))
            parsed=json.loads(dumps(plan),parse_float=D)
            self.assertIsInstance(parsed['budget_usd'],(int,D))
            for allocation in parsed['allocations']:
                self.assertIsInstance(allocation['allocation_usd'],(int,D))
