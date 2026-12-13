import unittest
from copy import deepcopy
from campaign_agent.evidence_construction import construct
from campaign_agent.loaders import Repository
from campaign_agent.source_packs import SourcePackBuilder
from campaign_agent.relative_schedule import signed_schedule
from campaign_agent.placement_review import served_proof,restriction,visual_detail


class SourceChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo=Repository()
        cls.builder=SourcePackBuilder(cls.repo)

    def test_yearless_schedule_retains_unknown_deadline(self):
        e=construct(self.builder.build(self.repo.request('case_88')))
        result=signed_schedule(e)
        self.assertIsNone(result['terms']['result_deadline'])
        self.assertIsNone(result['terms']['start_date'])
        self.assertFalse(result['terms']['price_schedule_complete'])
        slot=result['slots'][0]
        self.assertEqual(slot['elapsed_days'],3)
        self.assertTrue(slot['fits_same_month_window'])
        self.assertEqual(slot['quoted_cost_usd'],50)

    def test_mutually_exclusive_quotes(self):
        for cid,enough in [('case_433',True),('case_459',False)]:
            e=construct(self.builder.build(self.repo.request(cid)))
            bundle=signed_schedule(e)
            self.assertEqual(len(bundle['slots']),2)
            slow,fast=bundle['slots']
            self.assertFalse(slow['fits_same_month_window'])
            self.assertTrue(fast['fits_same_month_window'])
            self.assertEqual(fast['sample_sufficient'],enough)
            self.assertEqual(fast['quoted_cost_usd'],22)
            self.assertIsNone(bundle['terms']['result_deadline'])

    def test_detail_cannot_cross_played_windows_or_assets(self):
        p=self.builder.build(self.repo.request('case_192'))
        e=construct(p)
        matches=[(k,served_proof(p,e,k)) for k,d in e['inventory']['deliveries'].items() if d['eligible']]
        self.assertEqual(sum(bool(o) for k,o in matches),1)
        did,oid=next((k,o) for k,o in matches if o)
        gate=restriction(p,e,did)
        obs=deepcopy(gate['observations'][oid])
        self.assertTrue(visual_detail(obs,gate))
        self.assertFalse(visual_detail(dict(obs,asset_sha256='0'*64),gate))
        obs['coverage']['parameters']['window_ms']=[0,50]
        self.assertFalse(visual_detail(obs,gate))
