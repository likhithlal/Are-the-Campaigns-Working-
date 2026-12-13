"""One project wallet. Legacy executions retain full holds. Phase 3 holds the
provider-context bound until complete usage reconciles; uncertain bills stop dispatch.
"""
from contextlib import closing
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
import json
import re
import sqlite3
from .models import DataError


class BudgetStop(DataError):
    """Project-wide accounting or spending limit prevents another dispatch."""


@dataclass(frozen=True)
class AttemptReservation:
    attempt_id: int
    case_id: str
    reserved_usd: Decimal
    total_reserved_usd: Decimal
    remaining_budget_usd: Decimal
    payload_digest: str | None = None


class ApiBudget:
    def __init__(self,config,*,isolated=False):
        self.config=config
        self.isolated=isolated
        if isolated:
            from pathlib import Path
            import tempfile
            if Path(tempfile.gettempdir()).resolve() not in config.budget_state_path.resolve().parents:
                raise DataError('Replay accounting must use isolated temporary state')

    def unsettled(self):
        path=self.config.budget_state_path
        if not path.exists():return False
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            rows=db.execute("SELECT case_id,authorization_scope,accounting_status,dispatched_at FROM api_attempts WHERE accounting_status!='reported'").fetchall()
            from .full_run import authorized as full_authorized, SCOPE as FULL_SCOPE
            # A lost response remains charged at its entire reserved amount. Only
            # the one recorded, dispatched full-run hold may be carried forward.
            if len(rows)==1 and rows[0][1]==FULL_SCOPE and rows[0][2]=='reserved' and rows[0][3] and full_authorized(self.config,rows[0][0]):
                return False
            return bool(rows)

    def reserve_attempt(self,case_id,*,explicit_final_run=False,stage="unspecified",mode="legacy",payload_digest=None):
        config=self.config
        config.require_paid_authorization(explicit_final_run)
        if not isinstance(case_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,120}',case_id):
            raise DataError('Invalid case identifier for API budget reservation')
        from .smoke import authorized, CASES, LIMIT
        from .full_run import authorized as full_authorized, SCOPE as FULL_SCOPE
        full = full_authorized(config, case_id)
        if mode=='live' and (not full and (not authorized(config) or case_id not in CASES) or self.isolated):
            raise BudgetStop('Outside the authorized five-case or scored live invocation')
        ceiling=config.max_budget_usd
        from .stage_policy import reservation
        amount=reservation(config,stage) if config.stage_policy else config.attempt_reservation_usd
        if not ceiling.is_finite() or not amount.is_finite() or not 0<amount<=ceiling<=Decimal('20'):
            raise BudgetStop('API budget/reservation must stay within the authorized USD 20 ceiling')
        authority={'model':config.model,'max_budget_usd':str(ceiling),
                   'input_price_per_million':str(config.input_price_per_million),
                   'output_price_per_million':str(config.output_price_per_million),
                   'max_input_tokens':config.max_input_tokens,'max_output_tokens':config.max_output_tokens,
                   'max_attempts_per_case':config.max_attempts_per_case,'max_total_attempts':config.max_total_attempts}
        if config.stage_policy:
            authority.update(stage_policy=config.stage_policy,cached_price=str(config.cached_input_price_per_million))
        fingerprint=sha256(json.dumps(authority,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        path=config.budget_state_path
        path.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(path,timeout=30,isolation_level=None)) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                db.execute('CREATE TABLE IF NOT EXISTS budget_authority (singleton INTEGER PRIMARY KEY CHECK(singleton=1), fingerprint TEXT NOT NULL)')
                db.execute('CREATE TABLE IF NOT EXISTS api_attempts (attempt_id INTEGER PRIMARY KEY, case_id TEXT NOT NULL, reserved_usd TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')
                self._migrate(db)
                previous=db.execute('SELECT fingerprint FROM budget_authority WHERE singleton=1').fetchone()
                if previous is None:
                    db.execute('INSERT INTO budget_authority VALUES (1,?)',(fingerprint,))
                elif previous[0]!=fingerprint:
                    raise BudgetStop('Budget authority changed; refusing to reset or reinterpret recorded spend')
                rows=db.execute('SELECT case_id,reserved_usd,reported_cost_usd,stage,accounting_status,usage_json,authorization_scope,attempt_id FROM api_attempts ORDER BY attempt_id').fetchall()
                try:
                    valid_amounts=all(Decimal(row[1]).is_finite() and Decimal(row[1])==(reservation(config,row[3]) if config.stage_policy else amount) for row in rows)
                except (ArithmeticError,TypeError,ValueError):
                    valid_amounts=False
                if not valid_amounts:
                    raise BudgetStop('Invalid existing reservation amounts; refusing to reinterpret spend')
                used=sum((max(Decimal(row[1]),Decimal(row[2]) if row[2] is not None else Decimal(0)) for row in rows),Decimal(0))
                if config.stage_policy:
                    if not isinstance(payload_digest,str) or not re.fullmatch(r'[0-9a-f]{64}',payload_digest):
                        raise DataError('Phase 3 reservation requires an exact request digest')
                    from .smoke import V5_SCOPE, _corrected, _v5, check_corrected, check_v5
                    count=sum(r[0]==case_id and r[3]==stage for r in rows)
                    if _corrected.get() and _v5.get():
                        raise BudgetStop('Corrected extraction and v5 continuation cannot combine')
                    if _corrected.get():
                        if mode!='live' or len(rows)!=2:
                            raise BudgetStop('Unexpected history for corrected attempt')
                        check_corrected(case_id,stage,payload_digest,amount,count)
                    elif _v5.get():
                        scope_holder=check_v5(case_id,stage,mode,config,
                                 v5_stage_count=sum(r[0]==case_id and r[3]==stage and r[6]==V5_SCOPE for r in rows),
                                 v5_case_count=sum(r[0]==case_id and r[6]==V5_SCOPE for r in rows),
                                 rows=rows)
                    elif not full and count>=2:
                        raise DataError('Stage attempt cap reached including repair')
                    if full and sum(r[0]==case_id and r[3]==stage and r[6]==FULL_SCOPE and r[4]=='reported' for r in rows)>=2:
                        raise BudgetStop('Full-run stage attempt cap reached including repair')
                    from .stage_policy import CLARIFICATION, EXTRACTION
                    if stage==CLARIFICATION:
                        from .clarification import authorized_digest
                        if not full or mode!='live' or not authorized_digest(config,case_id,payload_digest):
                            raise BudgetStop('Unregistered semantic clarification')
                        history=[r for r in rows if r[0]==case_id]
                        if any(r[4]!='reported' or r[3]==CLARIFICATION for r in history):
                            raise BudgetStop('Outstanding hold or prior semantic clarification for this case')
                        past=sum(r[3]==EXTRACTION and r[6]==FULL_SCOPE for r in history)
                        if past==1:
                            from .checkpoint_io import read
                            archived=read(config.run_dir/'manifest.json')['cases'][case_id].get('prior_checkpoint')
                            if not archived or not (config.run_dir/archived/'case_state.json').is_file():
                                raise BudgetStop('Single prior attempt requires archived validation failure')
                        elif past!=2:raise BudgetStop('Clarification requires preserved scored extraction history')
                    # Serialize dispatch; a crash or ambiguous bill requires reconciliation.
                    if any(r[4]!='reported' and not (full and r[4]=='reserved' and r[6]==FULL_SCOPE and
                              sum(x[4]!='reported' for x in rows)==1) for r in rows):
                        raise BudgetStop('Unresolved project accounting; dispatch stopped')
                    from .usage import response_usage
                    used=Decimal(0)
                    for r in rows:
                        if r[4]=='reserved' and full and r[6]==FULL_SCOPE:
                            used+=Decimal(r[1]);continue
                        verified=response_usage(json.loads(r[5]),config)['calculated_cost_usd']
                        if verified is None or verified!=Decimal(r[2]) or not 0<=verified<=Decimal(r[1]):
                            raise BudgetStop('Invalid reconciled project accounting')
                        used+=verified
                if len(rows)>=config.max_total_attempts and not full:
                    raise BudgetStop('Maximum total API attempts reached, including retries')
                from .smoke import V5_SCOPE, _v5
                if not _v5.get() and not full and sum(row[0]==case_id for row in rows)>=config.max_attempts_per_case:
                    raise DataError('Maximum API attempts for this case reached, including retries')
                # All prior project spend counts toward this first live authorization.
                # Outstanding holds already block dispatch unconditionally above.
                if mode=='live' and not full and used+amount>LIMIT:
                    raise BudgetStop('Cumulative smoke limit would be exceeded')
                if used+amount>ceiling:
                    raise BudgetStop('Insufficient API budget for a complete attempt; no dispatch authorized')
                scope=FULL_SCOPE if full else scope_holder if _v5.get() else None
                cursor=db.execute('INSERT INTO api_attempts(case_id,reserved_usd,stage,attempt_mode,payload_digest,authorization_scope,created_at) VALUES (?,?,?,?,?,?,CURRENT_TIMESTAMP)',(case_id,str(amount),stage,mode,payload_digest,scope))
                receipt=AttemptReservation(cursor.lastrowid,case_id,amount,used+amount,ceiling-used-amount,payload_digest)
                db.execute('COMMIT')
                return receipt
            except BaseException:
                db.execute('ROLLBACK')
                raise


    @staticmethod
    def _migrate(db):
        # Append columns in-place; existing authority and attempt rows are never reset.
        columns={row[1] for row in db.execute('PRAGMA table_info(api_attempts)')}
        definitions={'stage':"TEXT NOT NULL DEFAULT 'unspecified'",'attempt_mode':"TEXT NOT NULL DEFAULT 'legacy'",
                     'accounting_status':"TEXT NOT NULL DEFAULT 'reserved'",'usage_json':'TEXT',
                     'reported_cost_usd':'TEXT','provider_request_id':'TEXT','dispatched_at':'TEXT','payload_digest':'TEXT',
                     'authorization_scope':'TEXT'}
        for name,kind in definitions.items():
            if name not in columns:db.execute(f'ALTER TABLE api_attempts ADD COLUMN {name} {kind}')

    def reconcile_attempt(self,attempt_id,usage=None,request_id=None,ambiguous=False):
        from .usage import response_usage
        if not self.config.budget_state_path.is_file():raise DataError('Missing reservation history')
        encoded=None if usage is None else json.dumps(usage,sort_keys=True,separators=(',',':'))
        with closing(sqlite3.connect(self.config.budget_state_path,timeout=30,isolation_level=None)) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                self._migrate(db)
                row=db.execute('SELECT usage_json,provider_request_id,stage,accounting_status FROM api_attempts WHERE attempt_id=?',(attempt_id,)).fetchone()
                if row is None:raise DataError('Unknown attempt reservation')
                config=self.config
                if config.stage_policy:
                    from .stage_policy import envelope
                    from dataclasses import replace
                    bound=envelope(config,row[2])
                    config=replace(config,max_input_tokens=bound.input_tokens,max_output_tokens=bound.output_tokens)
                accounting=response_usage(usage,config)
                cost=accounting['calculated_cost_usd']
                status='uncertain' if ambiguous or usage is None else 'overrun' if accounting['exceeds_token_reservation'] else 'partial_usage' if cost is None else 'reported'
                if row[0] is not None and (row[0]!=encoded or row[1]!=request_id):raise DataError('Conflicting attempt reconciliation')
                db.execute('UPDATE api_attempts SET usage_json=?,reported_cost_usd=?,provider_request_id=?,accounting_status=? WHERE attempt_id=?',
                           (encoded,None if cost is None else str(cost),request_id,status,attempt_id))
                db.execute('COMMIT')
            except BaseException:
                db.execute('ROLLBACK');raise
        return {**accounting,'accounting_status':status,'reservation_refunded':bool(self.config.stage_policy and status=='reported')}

    def claim_dispatch(self,reservation,payload_digest=None):
        """Consume one existing reservation once before the corresponding transport dispatch."""
        if not self.config.budget_state_path.is_file():raise DataError('Missing reservation history')
        with closing(sqlite3.connect(self.config.budget_state_path,timeout=30,isolation_level=None)) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                self._migrate(db)
                row=db.execute('SELECT case_id,reserved_usd,dispatched_at,payload_digest,attempt_mode,accounting_status,stage,authorization_scope FROM api_attempts WHERE attempt_id=?',
                               (reservation.attempt_id,)).fetchone()
                if row is None or row[0]!=reservation.case_id or Decimal(row[1])!=reservation.reserved_usd or row[2] is not None or row[3]!=payload_digest:
                    raise DataError('Invalid or already dispatched reservation')
                if not self.isolated and self.config.stage_policy:
                    from .smoke import V5_SCOPE, authorized, CASES
                    from .full_run import authorized as full_authorized, SCOPE as FULL_SCOPE
                    from .smoke import _corrected, _v5, check_corrected, check_v5
                    if _corrected.get() and _v5.get():
                        raise BudgetStop('Corrected extraction and v5 continuation cannot combine')
                    if _v5.get() and row[7] is None:
                        raise BudgetStop('V5 continuation cannot claim a historical reservation')
                    if row[7]==FULL_SCOPE:
                        if not full_authorized(self.config,row[0]):
                            raise BudgetStop('No scored full-run authorization')
                    elif row[7]==V5_SCOPE or _v5.get():
                        priors=db.execute('SELECT case_id,reserved_usd,reported_cost_usd,stage,accounting_status,usage_json,authorization_scope,attempt_id FROM api_attempts WHERE attempt_id<? ORDER BY attempt_id',
                                          (reservation.attempt_id,)).fetchall()
                        expected=check_v5(row[0],row[6],row[4],self.config,
                                          v5_stage_count=sum(r[0]==row[0] and r[3]==row[6] and r[6]==V5_SCOPE for r in priors),
                                          v5_case_count=sum(r[0]==row[0] and r[6]==V5_SCOPE for r in priors),
                                          rows=priors)
                        if row[7]!=expected:
                            raise BudgetStop('V5 continuation scope does not match the recorded allowance')
                    elif _corrected.get():
                        prior=db.execute('SELECT COUNT(*) FROM api_attempts WHERE case_id=? AND stage=? AND attempt_id<?',
                                         (row[0],row[6],reservation.attempt_id)).fetchone()[0]
                        check_corrected(row[0],row[6],payload_digest,Decimal(row[1]),prior)
                    else:
                        prior=db.execute('SELECT COUNT(*) FROM api_attempts WHERE case_id=? AND stage=? AND attempt_id<?',
                                         (row[0],row[6],reservation.attempt_id)).fetchone()[0]
                        if prior>=2:
                            raise BudgetStop('Corrected invocation required')
                    if not (full_authorized(self.config,row[0]) or authorized(self.config) and row[0] in CASES) or row[4]!='live' or row[5]!='reserved':
                        raise BudgetStop('No authorized live smoke reservation')
                db.execute('UPDATE api_attempts SET dispatched_at=CURRENT_TIMESTAMP WHERE attempt_id=?',(reservation.attempt_id,))
                db.execute('COMMIT')
            except BaseException:
                db.execute('ROLLBACK');raise
