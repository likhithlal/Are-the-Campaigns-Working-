import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from campaign_agent import smoke
from campaign_agent.config import load_config
from campaign_agent.api_budget import ApiBudget, BudgetStop
from campaign_agent.stage_policy import activate, EXTRACTION
from campaign_agent.providers.openai_responses import require_live_execution, ProviderError


class SmokeTest(TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        root = Path(__file__).resolve().parents[2]
        base = activate(load_config(root, root/'.env.example', environ={}))
        self.config = replace(base, api_key='test-only', allow_paid_calls=True,
                              budget_state_path=folder/'test.sqlite')
        self.enterContext(patch('socket.socket.connect',side_effect=AssertionError('offline')))
        token = smoke._active.set(self.config)
        self.addCleanup(smoke._active.reset, token)

    def reserve(self, cid):
        return ApiBudget(self.config).reserve_attempt(cid, explicit_final_run=True, stage=EXTRACTION,
                                                    mode='live', payload_digest='a'*64)

    def test_scope_and_revoke(self):
        require_live_execution(self.config, True)
        with self.assertRaises(BudgetStop):
            self.reserve('other')
        with self.assertRaises(ProviderError):
            require_live_execution(replace(self.config),True)
        receipt = self.reserve(smoke.CASES[0])
        smoke._active.set(None)
        with self.assertRaises(BudgetStop):
            ApiBudget(self.config).claim_dispatch(receipt,'a'*64)

    def test_outstanding_blocks_and_settled_plus_next_hold_stops(self):
        # Conservative test pricing lets two simulated bills reach the smoke threshold.
        from decimal import Decimal
        self.assertEqual(smoke.LIMIT, Decimal('5'))
        self.config = replace(self.config,output_price_per_million=Decimal('167'))
        smoke._active.set(self.config)
        wallet = ApiBudget(self.config)
        for i in range(2):
            receipt = self.reserve(smoke.CASES[0])
            with self.assertRaisesRegex(BudgetStop,'Unresolved'):
                self.reserve(smoke.CASES[1])
            wallet.claim_dispatch(receipt,'a'*64)
            wallet.reconcile_attempt(receipt.attempt_id,{'input_tokens':1000,'output_tokens':9000,
                                     'input_tokens_details':{'cached_tokens':0}},str(i))
        with self.assertRaisesRegex(BudgetStop,'Cumulative smoke'):
            self.reserve(smoke.CASES[1])

    def test_exception_revokes_invocation(self):
        from types import SimpleNamespace
        base=replace(self.config,allow_paid_calls=False)
        with patch.object(smoke,'load_config',return_value=base),patch.object(smoke,'activate',return_value=base),patch(
                'campaign_agent.providers.openai_responses.OpenAIResponsesAdapter',side_effect=RuntimeError('stop')):
            with self.assertRaises(RuntimeError):
                smoke.execute(SimpleNamespace(root=base.root),None)
        self.assertIs(smoke._active.get(),self.config)

    def test_exact_five_dollar_boundary(self):
        from decimal import Decimal
        self.config = replace(self.config, output_price_per_million=Decimal('200'))
        smoke._active.set(self.config)
        wallet = ApiBudget(self.config)
        for i in range(2):
            receipt = self.reserve(smoke.CASES[0])
            wallet.claim_dispatch(receipt, 'a'*64)
            wallet.reconcile_attempt(receipt.attempt_id, {
                'input_tokens': 0, 'output_tokens': 6630,
                'input_tokens_details': {'cached_tokens': 0}}, str(i))
        receipt = self.reserve(smoke.CASES[1])
        self.assertEqual(receipt.total_reserved_usd, Decimal('5'))

    def test_single_corrected_dispatch(self):
        from campaign_agent.stage_policy import SYNTHESIS
        from campaign_agent.models import DataError
        from decimal import Decimal
        wallet=ApiBudget(self.config)
        usage={'input_tokens':1000,'output_tokens':100,'input_tokens_details':{'cached_tokens':0}}
        for i in range(2):
            receipt=self.reserve('case_01')
            wallet.claim_dispatch(receipt,'a'*64)
            wallet.reconcile_attempt(receipt.attempt_id,usage,str(i))
        def request(cid='case_01',stage=EXTRACTION,digest=smoke.REVIEWED_DIGEST):
            return ApiBudget(self.config).reserve_attempt(cid,explicit_final_run=True,stage=stage,mode='live',payload_digest=digest)
        with self.assertRaises(DataError):request()
        token=smoke._corrected.set(True)
        self.addCleanup(smoke._corrected.reset,token)
        with self.assertRaises(BudgetStop):request('case_12')
        with self.assertRaises(BudgetStop):request(stage=SYNTHESIS)
        with self.assertRaises(BudgetStop):request(digest='0'*64)
        with self.assertRaises(BudgetStop):
            smoke.check_corrected('case_01',EXTRACTION,smoke.REVIEWED_DIGEST,Decimal('0.346081'),2)
        r=request()
        self.assertEqual(r.reserved_usd,Decimal('0.34608'))
        smoke._corrected.set(False)
        with self.assertRaises(BudgetStop):wallet.claim_dispatch(r,smoke.REVIEWED_DIGEST)
        smoke._corrected.set(True)
        wallet.claim_dispatch(r,smoke.REVIEWED_DIGEST)
        with self.assertRaises(DataError):wallet.claim_dispatch(r,smoke.REVIEWED_DIGEST)
        wallet.reconcile_attempt(r.attempt_id,usage,'3')
        with self.assertRaises(BudgetStop):request()

    def _settle(self, receipt, wallet, usage, request_id, digest):
        wallet.claim_dispatch(receipt, digest)
        wallet.reconcile_attempt(receipt.attempt_id, usage, request_id)

    def test_v5_continuation_preserves_history_and_stage_caps(self):
        from campaign_agent.models import DataError
        from campaign_agent.stage_policy import SYNTHESIS
        import sqlite3
        wallet = ApiBudget(self.config)
        usage = {'input_tokens': 1000, 'output_tokens': 100, 'input_tokens_details': {'cached_tokens': 0}}
        historical = 'a'*64
        for i in range(2):
            receipt = self.reserve('case_01')
            self._settle(receipt, wallet, usage, str(i), historical)
        with self.assertRaisesRegex(DataError, 'Stage attempt cap'):
            self.reserve('case_01')
        corrected = smoke._corrected.set(True)
        third = wallet.reserve_attempt('case_01', explicit_final_run=True, stage=EXTRACTION, mode='live',
                                       payload_digest=smoke.REVIEWED_DIGEST)
        self._settle(third, wallet, usage, '3', smoke.REVIEWED_DIGEST)
        smoke._corrected.reset(corrected)
        with self.assertRaisesRegex(DataError, 'Stage attempt cap'):
            self.reserve('case_01')
        with sqlite3.connect(self.config.budget_state_path) as db:
            before = db.execute('SELECT attempt_id,reported_cost_usd,authorization_scope FROM api_attempts ORDER BY attempt_id').fetchall()
            fingerprint = db.execute('SELECT fingerprint FROM budget_authority').fetchone()[0]
        self.assertEqual([row[2] for row in before], [None, None, None])
        digest = 'b'*64
        probed = wallet.reserve_attempt('case_01', explicit_final_run=True, stage=SYNTHESIS, mode='live', payload_digest=digest)
        continuation = smoke._v5.set(True)
        self.addCleanup(smoke._v5.reset, continuation)
        with self.assertRaisesRegex(BudgetStop, 'historical'):
            wallet.claim_dispatch(probed, digest)
        smoke._v5.set(False)
        self._settle(probed, wallet, usage, 'historical-synthesis', digest)
        smoke._v5.set(True)
        settled = []
        for stage, count in ((EXTRACTION, 2), (SYNTHESIS, 2)):
            for index in range(count):
                receipt = wallet.reserve_attempt('case_01', explicit_final_run=True, stage=stage, mode='live', payload_digest=digest)
                smoke._v5.set(False)
                with self.assertRaisesRegex(BudgetStop, 'v5 continuation'):
                    wallet.claim_dispatch(receipt, digest)
                smoke._v5.set(True)
                self._settle(receipt, wallet, usage, f'v5-{stage}-{index}', digest)
                settled.append(receipt.attempt_id)
        with self.assertRaisesRegex(BudgetStop, 'attempt cap'):
            wallet.reserve_attempt('case_01', explicit_final_run=True, stage=EXTRACTION, mode='live', payload_digest=digest)
        with self.assertRaisesRegex(BudgetStop, 'attempt cap'):
            wallet.reserve_attempt('case_01', explicit_final_run=True, stage=SYNTHESIS, mode='live', payload_digest=digest)
        with self.assertRaisesRegex(BudgetStop, 'five-case'):
            wallet.reserve_attempt('case_99', explicit_final_run=True, stage=EXTRACTION, mode='live', payload_digest=digest)
        smoke._corrected.set(True)
        with self.assertRaisesRegex(BudgetStop, 'cannot combine'):
            wallet.reserve_attempt('case_12', explicit_final_run=True, stage=EXTRACTION, mode='live', payload_digest=digest)
        smoke._corrected.set(False)
        smoke._active.set(None)
        with self.assertRaisesRegex(BudgetStop, 'v5 continuation'):
            smoke.check_v5('case_12', EXTRACTION, 'live', self.config, v5_stage_count=0, v5_case_count=0)
        with self.assertRaisesRegex(BudgetStop, 'five-case'):
            wallet.reserve_attempt('case_12', explicit_final_run=True, stage=EXTRACTION, mode='live', payload_digest=digest)
        smoke._active.set(self.config)
        with sqlite3.connect(self.config.budget_state_path) as db:
            rows = db.execute('SELECT attempt_id,reported_cost_usd,authorization_scope FROM api_attempts ORDER BY attempt_id').fetchall()
            self.assertEqual(db.execute('SELECT fingerprint FROM budget_authority').fetchone()[0], fingerprint)
        self.assertEqual(rows[:3], before)
        self.assertIsNone(rows[3][2])
        self.assertEqual([row[2] for row in rows[4:]], [smoke.V5_SCOPE]*4)
        self.assertEqual(len(rows), 8)
        self.assertGreater(len(rows), self.config.max_attempts_per_case)

    def test_v5_continuation_stops_at_the_smoke_ceiling(self):
        from decimal import Decimal
        self.config = replace(self.config, output_price_per_million=Decimal('500'))
        smoke._active.set(self.config)
        token = smoke._v5.set(True)
        self.addCleanup(smoke._v5.reset, token)
        with self.assertRaisesRegex(BudgetStop, 'Cumulative smoke'):
            self.reserve('case_01')
        if self.config.budget_state_path.exists():
            import sqlite3
            with sqlite3.connect(self.config.budget_state_path) as db:
                self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='api_attempts'").fetchone())

    def test_historical_ceiling_bounds_the_operand_fix(self):
        import sqlite3
        from campaign_agent.stage_policy import SYNTHESIS
        wallet=ApiBudget(self.config)
        usage={'input_tokens':1000,'output_tokens':100,'input_tokens_details':{'cached_tokens':0}}
        digest='c'*64
        continuation=smoke._v5.set(True)
        self.addCleanup(smoke._v5.reset, continuation)
        settled=[]
        for index in range(2):
            receipt=wallet.reserve_attempt('case_01',explicit_final_run=True,stage=EXTRACTION,mode='live',payload_digest=digest)
            self._settle(receipt,wallet,usage,f'hist-{index}',digest)
            settled.append(receipt.attempt_id)
        ceiling=smoke._historical_ceiling.set(max(settled))
        self.addCleanup(smoke._historical_ceiling.reset, ceiling)
        scopes=[]
        for index in range(2):
            receipt=wallet.reserve_attempt('case_01',explicit_final_run=True,stage=EXTRACTION,mode='live',payload_digest=digest)
            self._settle(receipt,wallet,usage,f'fix-{index}',digest)
            scopes.append(receipt.attempt_id)
        with self.assertRaisesRegex(BudgetStop,'attempt cap'):
            wallet.reserve_attempt('case_01',explicit_final_run=True,stage=EXTRACTION,mode='live',payload_digest=digest)
        receipt=wallet.reserve_attempt('case_164',explicit_final_run=True,stage=EXTRACTION,mode='live',payload_digest=digest)
        self._settle(receipt,wallet,usage,'remaining-base',digest)
        smoke._historical_ceiling.set(receipt.attempt_id)
        remaining=wallet.reserve_attempt('case_164',explicit_final_run=True,stage=EXTRACTION,mode='live',payload_digest=digest)
        self._settle(remaining,wallet,usage,'remaining',digest)
        with self.assertRaisesRegex(BudgetStop,'attempt cap'):
            wallet.reserve_attempt('case_164',explicit_final_run=True,stage=EXTRACTION,mode='live',payload_digest=digest)
        synthesis=wallet.reserve_attempt('case_164',explicit_final_run=True,stage=SYNTHESIS,mode='live',payload_digest=digest)
        self._settle(synthesis,wallet,usage,'synthesis',digest)
        with sqlite3.connect(self.config.budget_state_path) as db:
            rows=db.execute('SELECT attempt_id,case_id,authorization_scope FROM api_attempts ORDER BY attempt_id').fetchall()
        self.assertEqual([row[2] for row in rows if row[1]=='case_01'],[smoke.V5_SCOPE,smoke.V5_SCOPE,smoke.FIX_SCOPE,smoke.FIX_SCOPE])
        self.assertEqual([row[2] for row in rows if row[1]=='case_164'],[smoke.V5_SCOPE,smoke.REMAINING_SCOPE,smoke.V5_SCOPE])
