import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from dataclasses import replace
from decimal import Decimal
import tempfile
import unittest
from campaign_agent.candidates import Gate, build_problem
from campaign_agent.constraints import SourceSpan, read_reviewed_ledger
from campaign_agent.loaders import Repository
from campaign_agent.models import DataError
from campaign_agent.optimizer import optimize
from campaign_agent.test_feasibility import test_feasibility
from tests import test_m2 as m2
from tests.m2_fixtures import write_ledgers


class CreativePrerequisiteTests(unittest.TestCase):
    def test_nonpositive_shared_and_arm_throughput_rejected(self):
        terms=m2.FeasibilityTests().terms()
        for value in (0,-1,True):
            with self.subTest(mode='shared',value=value),self.assertRaises(DataError):
                test_feasibility(replace(terms,throughput_mode='shared_total',shared_daily_throughput=value),10000,0)
            with self.subTest(mode='arm',value=value),self.assertRaises(DataError):
                test_feasibility(replace(terms,arms=(replace(terms.arms[0],daily_throughput=value),terms.arms[1])),10000,0)

    def test_negative_review_days_rejected_even_without_schedule(self):
        terms=replace(m2.FeasibilityTests().terms(),start_date=None,review_days=-1)
        with self.assertRaisesRegex(DataError,'review'):
            test_feasibility(terms,10000,0)

    def test_negative_samples_rejected(self):
        terms=m2.FeasibilityTests().terms()
        for field in ('required_sample','available_sample'):
            with self.subTest(field=field),self.assertRaises(DataError):
                test_feasibility(replace(terms,arms=(replace(terms.arms[0],**{field:-1}),terms.arms[1])),10000,0)

    def test_capacity_condition_never_waives_other_gates(self):
        repo=Repository()
        with tempfile.TemporaryDirectory() as tmp:
            write_ledgers(repo,tmp)
            facts,registry=read_reviewed_ledger(Path(tmp)/'case_01.json',repo,repo.request('case_01'))
            p=build_problem(repo,repo.request('case_01'),facts,registry)
            target=next(c for c in p.candidates if c.key=='scope_110/ad_12')
            self.assertTrue(target.conditionally_fundable)
            for passed,code in [(None,'approval'),(False,'approval'),(None,'secondary'),(False,'secondary'),(None,'other_rule')]:
                with self.subTest(passed=passed,code=code):
                    changed=replace(target,gates=target.gates+(Gate(passed,'Additional independent gate',('source',),code),))
                    self.assertFalse(changed.conditionally_fundable)
            rule=dict(facts['delivery:delivery_02'].value);rule['approved']=None
            facts['delivery:delivery_02']=replace(facts['delivery:delivery_02'],value=rule)
            # A null approval with no approval prose is not a creative-permission decision.
            # Pending secondary evidence stays on its own gate and does not invent disapproval.
            self.assertEqual(optimize(build_problem(repo,repo.request('case_01'),facts,registry)).status,'conditional')
            ad=next(a for a in repo.tables['ads'] if a.ad_id=='ad_12' and a.ad_copy)
            quote=dict(ad.source.raw_fields).get('ad_copy', ad.ad_copy)
            cited=SourceSpan(ad.source.path, ad.source.source_id, 'ad_copy', quote, 0, len(quote))
            facts['delivery:delivery_02']=replace(
                facts['delivery:delivery_02'],sources=facts['delivery:delivery_02'].sources+(cited,))
            self.assertEqual(optimize(build_problem(repo,repo.request('case_01'),facts,registry)).status,'conditional')
            raw=dict(facts['conditional:scope_110/ad_12'].value);raw['scope_id']='scope_29'
            facts['conditional:scope_110/ad_12']=replace(facts['conditional:scope_110/ad_12'],value=raw)
            with self.assertRaises(DataError):
                build_problem(repo,repo.request('case_01'),facts,registry)
