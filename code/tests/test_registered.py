"""Registered citation, inventory and repair integration with no live adapter."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from campaign_agent.batch import read
from campaign_agent.citation_registry import registry, inventory, diagnose_legacy
from campaign_agent.extraction_review import process_response, repair_request
from campaign_agent.preflight_wire import encode_response, decode_response, response_schema
from campaign_agent.loaders import Repository
from campaign_agent.source_packs import SourcePackBuilder
from campaign_agent.models import DataError
from jsonschema import Draft202012Validator


class RegisteredTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        repo=Repository()
        cls.root=repo.root
        builder=SourcePackBuilder(repo)
        cls.pack=builder.build(repo.request('case_164'))
        cls.seattle=builder.build(repo.request('case_01'))
        cls.raw=read(cls.root/'code/tests/fixtures/m4a/case_164.response.json')
        cls.template=encode_response(cls.raw,cls.pack)

    def setUp(self):
        self.wire=deepcopy(self.template)

    def check(self,wire,pack=None,retained=()):
        return process_response(wire,pack or self.pack,self.root,{'mode':'replay'},retained)

    def test_text_date_and_numeric_legacy_ids(self):
        bad={'entries':[],'creative_requirements':[],'citations':[
            dict(source_id=i,field=f,quote=None,context=None) for i,f in
            [('case_01','text'),('ad-limit_01','date'),('14','text')]]}
        report=diagnose_legacy(bad,self.seattle)
        self.assertEqual([e['path'] for e in report['issues']],[f'$.citations[{i}]' for i in range(3)])
        self.assertIn('S039',report['issues'][0]['alternatives'])
        self.assertIn('S021',report['issues'][1]['alternatives'])
        self.assertIn('delivery:delivery_03',report['missing_required_bindings'])
        self.assertIn('delivery:delivery_04',report['missing_required_bindings'])

    def test_opaque_identifier_only(self):
        schema=response_schema(self.root,self.pack)
        Draft202012Validator.check_schema(schema)
        validator=Draft202012Validator(schema)
        for wrong in (14,'14','S999999','case_01.question','text'):
            self.wire['citations'][0]['ref']=wrong
            self.assertFalse(validator.is_valid(self.wire))
            doc,report,_=self.check(self.wire)
            self.assertIsNone(doc)
            self.assertEqual(report['issues'][0]['path'],'$.citations[0].ref')
            self.assertEqual(report['issues'][0]['invalid_value'],wrong)

    def test_invented_columns_rejected_by_schema(self):
        self.wire['citations'][0].update(source_id='case_164',field='text')
        with self.assertRaises(DataError):decode_response(self.wire,self.pack,self.root)

    def test_duplicate_conflicting_selectors_rejected(self):
        extra=deepcopy(self.wire['entries'][0])
        extra['value']['data'][0]['value']['data']=False
        self.wire['entries'].append(extra)
        doc,report,retained=self.check(self.wire)
        self.assertIsNone(doc)
        self.assertIn('Duplicate',report['issues'][0]['reason'])
        self.assertNotIn(extra['binding_key'],[e['binding_key'] for e in retained])

    def test_unknown_delivery_and_singleton_pool(self):
        for key in ('delivery:delivery_999999','pool:scope_400/ad_01','conditional:scope_400/ad_01'):
            self.wire['entries'][0]['binding_key']=key
            doc,report,_=self.check(self.wire)
            self.assertIsNone(doc)
            self.assertIn(key,[e['invalid_value'] for e in report['issues']])
        self.assertFalse(inventory(self.pack)['possible_pools'])

    def test_unrelated_served_scope_or_ad(self):
        for field in ('ad_id','scope_id'):
            wire=deepcopy(self.wire)
            wire['entries'][0]['applies_to'][field]='not_served'
            doc,report,_=self.check(wire)
            self.assertIsNone(doc)
            self.assertEqual(report['issues'][0]['path'],'$.entries[0].applies_to.'+field)

    def test_wrong_window_source(self):
        ids={pair:k for k,pair in registry(self.pack).items()}
        q=next(q for q in self.wire['citations'] if q['ref']==ids['secondary-report_992','window_days'])
        q['ref']=ids['secondary-report_993','window_days']
        doc,report,_=self.check(self.wire)
        self.assertIsNone(doc)
        self.assertIn('matching delivery',str(report))

    def test_bad_quote_and_local_replacement(self):
        ids={pair:k for k,pair in registry(self.pack).items()}
        idx=next(i for i,q in enumerate(self.wire['citations']) if q['ref']==ids['secondary-report_992','window_days'])
        self.wire['citations'][idx]['quote']='invented'
        doc,report,retained=self.check(self.wire)
        feedback=repair_request(report,retained)
        self.assertIsNone(doc)
        self.assertEqual(feedback['issues'][0]['path'],f'$.citations[{idx}].quote')
        self.assertEqual(feedback['missing_required_bindings'],['delivery:delivery_923'])
        self.assertEqual(retained,self.raw['entries'][1:])
        replacement=encode_response({**self.raw,'entries':self.raw['entries'][:1]},self.pack)
        doc,verdict,_=self.check(replacement,retained=retained)
        self.assertEqual(verdict['status'],'valid')
        self.assertEqual(doc['raw_extraction']['entries'],retained+self.raw['entries'][:1])
        doc,_,_=self.check(self.template,retained=retained)
        self.assertIsNone(doc)

    def test_python_supplies_structured_fields(self):
        entry=self.wire['entries'][0]
        fields={item['name'] for item in entry['value']['data']}
        self.assertTrue(fields.isdisjoint({'cohort_scope_id','event','stage'}))
        self.assertEqual(decode_response(self.wire,self.pack,self.root),self.raw)
        entry['value']['data'].append({'name':'stage','value':{'type':'text','unit':'text','data':'funnel'}})
        self.assertIsNone(self.check(self.wire)[0])

    def test_missing_eligible_selectors_before_planning(self):
        raw=read(self.root/'code/tests/fixtures/m4a/case_01.response.json')
        raw['entries']=[e for e in raw['entries'] if e['binding_key'] not in ('delivery:delivery_03','delivery:delivery_04')]
        doc,report,_=self.check(encode_response(raw,self.seattle),self.seattle)
        self.assertIsNone(doc)
        self.assertTrue({'delivery:delivery_03','delivery:delivery_04'}<=set(report['missing_required_bindings']))

    def test_declared_unknown_stays_blocked(self):
        self.wire.update(binding_rules_complete=False,unresolved_issues=['Awaiting cohort confirmation'])
        doc,report,_=self.check(self.wire)
        self.assertFalse(report['planning_bindings_ready'])
        self.assertEqual(report['status'],'unresolved')

    def test_repair_cannot_drop_rejected_additional_rule(self):
        extra=deepcopy(self.wire['entries'][0])
        extra.update(binding_key='shared:term',sources=[999])
        self.wire['entries'].append(extra)
        doc,report,keep=self.check(self.wire)
        self.assertIsNone(doc)
        self.assertIn('shared:term',report['missing_required_bindings'])
        wire=encode_response({**self.raw,'entries':[]},self.pack)
        doc,report,_=process_response(wire,self.pack,self.root,{},keep,report['missing_required_bindings'])
        self.assertIsNone(doc)
        self.assertIn('Repair omitted',str(report))
