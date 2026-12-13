"""Offline safety checks for local configuration and exact API-cost reservations."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
import json
import sqlite3
import tempfile
import unittest
from campaign_agent.api_budget import ApiBudget
from campaign_agent.config import load_config,parse_env_file
from campaign_agent.exact_json import dumps
from campaign_agent.models import DataError


class RunConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory();self.addCleanup(self.temporary.cleanup)
        self.root=Path(self.temporary.name)
        (self.root/'dataset').mkdir()
        (self.root/'dataset/marketing_requests.csv').write_text('case_id\n')
        (self.root/'code/resources').mkdir(parents=True)
        (self.root/'code/resources/creative_observations.json').write_text('{}')
        self.template=(Path(__file__).resolve().parents[2]/'.env.example').read_text()
        self.file=self.root/'.env';self.file.write_text(self.template)

    def load(self,**updates):
        return load_config(self.root,environ=updates)

    def authorized(self,**updates):
        # A synthetic marker for offline tests, never a real credential.
        return self.load(OPENAI_API_KEY='UNIT_TEST_MARKER_ONLY',AGENT_ALLOW_PAID_CALLS='true',**updates)

    def test_disabled_blank_key_and_exact_cost_envelope(self):
        config=self.load()
        self.assertEqual(config.api_key,'');self.assertFalse(config.allow_paid_calls)
        self.assertEqual(config.max_budget_usd,Decimal('20'))
        self.assertEqual(config.attempt_reservation_usd,Decimal('0.0195'))
        self.assertEqual(config.attempt_reservation_usd*config.max_total_attempts,Decimal('19.5000'))
        self.assertEqual(config.max_attempts_per_case,2);self.assertEqual(config.sdk_max_retries,0)

    def test_key_environment_override_never_appears_in_summary_or_repr(self):
        marker='UNIT_TEST_MARKER_ONLY';config=self.load(OPENAI_API_KEY=marker)
        self.assertTrue(config.public_summary()['api_key_configured'])
        self.assertNotIn(marker,repr(config));self.assertNotIn(marker,dumps(config.public_summary()))

    def test_parser_does_not_execute_or_expand_shell(self):
        path=self.root/'literal.env';path.write_text('LITERAL="$(touch marker) ${SECRET}"\n')
        self.assertEqual(parse_env_file(path)['LITERAL'],'$(touch marker) ${SECRET}')
        self.assertFalse((self.root/'marker').exists())

    def test_invalid_and_duplicate_env_lines_are_safe(self):
        for content in ['A=1\nA=2\n','bad-key=value\n','OPENAI_API_KEY="UNIT_TEST_MARKER_ONLY\n']:
            self.file.write_text(content)
            with self.assertRaises(DataError) as caught:parse_env_file(self.file)
            self.assertNotIn('UNIT_TEST_MARKER_ONLY',str(caught.exception))

    def test_missing_setting_is_explicit(self):
        self.file.write_text(self.template.replace('AGENT_MAX_API_BUDGET_USD=20.00\n',''))
        with self.assertRaisesRegex(DataError,'AGENT_MAX_API_BUDGET_USD'):self.load()

    def test_invalid_budget_and_token_precision_values_rejected(self):
        for value in ('20.01','NaN','Infinity','0','-1'):
            with self.subTest(value=value),self.assertRaises(DataError):self.load(AGENT_MAX_API_BUDGET_USD=value)
        for key,value in [('AGENT_MAX_INPUT_TOKENS','8001'),('AGENT_MAX_OUTPUT_TOKENS','3001'),('AGENT_MAX_TOTAL_API_ATTEMPTS','1.5')]:
            with self.subTest(key=key),self.assertRaises(DataError):self.load(**{key:value})

    def test_unreviewed_pricing_model_tools_or_retries_fail_closed(self):
        for key,value in [('OPENAI_INPUT_PRICE_USD_PER_1M_TOKENS','0.01'),('OPENAI_OUTPUT_PRICE_USD_PER_1M_TOKENS','0.01'),
                          ('OPENAI_MODEL','unreviewed-model'),('OPENAI_MAX_RETRIES','1'),('AGENT_ALLOW_PAID_CALLS','yes'),
                          ('AGENT_ALLOW_HOSTED_TOOLS','true'),('AGENT_LLM_INPUT_MODE','images'),('OPENAI_SERVICE_TIER','priority')]:
            with self.subTest(key=key),self.assertRaises(DataError):self.load(**{key:value})

    def test_output_and_ledger_paths_cannot_write_inputs(self):
        for key,value in [('AGENT_OUTPUT_PATH','dataset/output.csv'),('AGENT_API_BUDGET_STATE_PATH','dataset/spend.sqlite'),
                          ('AGENT_TRACE_DIR','../outside'),('AGENT_LLM_CACHE_DIR','code/cache')]:
            with self.subTest(key=key),self.assertRaises(DataError):self.load(**{key:value})

    def test_authorization_needs_key_switch_and_explicit_start(self):
        for config,explicit in [(self.load(),False),(self.load(),True),
                                (self.load(OPENAI_API_KEY='UNIT_TEST_MARKER_ONLY'),True),
                                (self.load(AGENT_ALLOW_PAID_CALLS='true'),True),
                                (self.authorized(),False)]:
            with self.subTest(enabled=config.allow_paid_calls,explicit=explicit),self.assertRaises(DataError):
                ApiBudget(config).reserve_attempt('synthetic',explicit_final_run=explicit)
            self.assertFalse(config.budget_state_path.exists())
        receipt=ApiBudget(self.authorized()).reserve_attempt('synthetic',explicit_final_run=True)
        self.assertEqual(receipt.reserved_usd,Decimal('0.0195'))

    def test_retries_and_restart_keep_prior_reservations(self):
        config=self.authorized()
        first=ApiBudget(config).reserve_attempt('synthetic',explicit_final_run=True)
        second=ApiBudget(self.authorized()).reserve_attempt('synthetic',explicit_final_run=True)
        self.assertEqual(second.total_reserved_usd,2*first.reserved_usd)
        with self.assertRaisesRegex(DataError,'for this case'):
            ApiBudget(config).reserve_attempt('synthetic',explicit_final_run=True)

    def test_exact_budget_equality_then_reject_next_attempt(self):
        config=self.authorized(AGENT_MAX_API_BUDGET_USD='0.0390')
        budget=ApiBudget(config)
        budget.reserve_attempt('first',explicit_final_run=True)
        receipt=budget.reserve_attempt('second',explicit_final_run=True)
        self.assertEqual(receipt.remaining_budget_usd,0)
        with self.assertRaisesRegex(DataError,'Insufficient API budget'):
            budget.reserve_attempt('third',explicit_final_run=True)
        with sqlite3.connect(config.budget_state_path) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM api_attempts').fetchone()[0],2)

    def test_attempt_limit_applies_across_cases_and_retries(self):
        config=self.authorized(AGENT_MAX_TOTAL_API_ATTEMPTS='2')
        budget=ApiBudget(config)
        budget.reserve_attempt('a',explicit_final_run=True);budget.reserve_attempt('b',explicit_final_run=True)
        with self.assertRaisesRegex(DataError,'Maximum total API attempts'):
            budget.reserve_attempt('c',explicit_final_run=True)

    def test_changed_authority_cannot_reset_spend(self):
        config=self.authorized();ApiBudget(config).reserve_attempt('first',explicit_final_run=True)
        changed=self.authorized(AGENT_MAX_API_BUDGET_USD='19.00')
        with self.assertRaisesRegex(DataError,'authority changed'):
            ApiBudget(changed).reserve_attempt('second',explicit_final_run=True)

    def test_corrupt_ledger_cannot_create_budget_credit(self):
        config=self.authorized();ApiBudget(config).reserve_attempt('first',explicit_final_run=True)
        with sqlite3.connect(config.budget_state_path) as db:db.execute("UPDATE api_attempts SET reserved_usd='-20'")
        with self.assertRaisesRegex(DataError,'Invalid existing reservation'):
            ApiBudget(config).reserve_attempt('second',explicit_final_run=True)

    def test_concurrent_reservations_cannot_overspend(self):
        config=self.authorized(AGENT_MAX_API_BUDGET_USD='0.0195')
        def reserve(case):
            try:
                ApiBudget(config).reserve_attempt(case,explicit_final_run=True)
                return True
            except DataError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(reserve,['a','b']))
        self.assertEqual(sorted(results),[False,True])
        with sqlite3.connect(config.budget_state_path) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM api_attempts').fetchone()[0],1)
