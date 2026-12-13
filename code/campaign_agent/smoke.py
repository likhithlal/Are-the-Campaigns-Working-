"""Process-local, single-purpose authorization for the approved Phase 3 smoke."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from decimal import Decimal

from .config import PINNED_MODEL, load_config
from .models import DataError
from .stage_policy import EXTRACTION, SYNTHESIS, VERSION, activate

CASES = ('case_01', 'case_12', 'case_164', 'case_638', 'case_641')
LIMIT = Decimal('5')
# Historical attempts stay in the wallet. This scope adds at most one initial
# call and one repair for each of extraction and synthesis, per approved case.
V5_SCOPE = 'semantic-v5-continuation'
FIX_SCOPE = 'semantic-v5-operand-fix'
REMAINING_SCOPE = 'semantic-v5-remaining-repair'
V5_STAGE_CAP = 2
V5_CASE_CAP = 4
HISTORICAL_ATTEMPT_CEILING = 10
_active = ContextVar('smoke_invocation', default=None)
_v5 = ContextVar('v5_continuation', default=False)
_historical_ceiling = ContextVar('historical_attempt_ceiling', default=None)


def authorized(config):
    return (_active.get() is config and config.model == PINNED_MODEL
            and config.stage_policy == VERSION and config.allow_paid_calls)


def continuation_authorized(config):
    return bool(_v5.get()) and authorized(config) and config.semantic_v5


def normalize(cases):
    selected = tuple(CASES if cases is None else cases)
    if not selected or len(set(selected)) != len(selected) or any(case not in CASES for case in selected):
        raise DataError('Smoke continuation accepts only the five authorized cases')
    return selected


def authorization_record():
    return {'scope': V5_SCOPE, 'cases': list(CASES), 'contract': 'semantic-extraction-v5',
            'extraction_attempts_including_repair': V5_STAGE_CAP,
            'synthesis_attempts_including_repair': V5_STAGE_CAP,
            'attempts_per_case_including_repairs': V5_CASE_CAP,
            'historical_attempts_preserved': True, 'general_paid_execution': False,
            'smoke_limit_usd': str(LIMIT), 'project_limit_usd': '20',
            'artifact_directory': 'work/phase3/v5_live',
            'bounded_continuation': {'scope': FIX_SCOPE, 'remaining_scope': REMAINING_SCOPE,
                                     'historical_attempt_ceiling': HISTORICAL_ATTEMPT_CEILING,
                                     'exhausted_additional_extraction_including_repair': V5_STAGE_CAP,
                                     'remaining_repair_for_single_unrepaired_extraction': 1}}


def register(directory):
    from .checkpoint_io import read, save
    path = directory/'authorization.json'
    record = authorization_record()
    if path.exists():
        current = read(path)
        if current == record:
            return
        legacy = {key: value for key, value in record.items() if key != 'bounded_continuation'}
        if current == legacy:
            save(path, record)
            return
        raise DataError('V5 continuation authorization record changed')
    save(path, record)


def _continuation_scope(case_id, stage, rows, ceiling):
    """Classify a new live call against attempts at or below the preserved ceiling."""
    from .api_budget import BudgetStop
    scopes = {V5_SCOPE, FIX_SCOPE, REMAINING_SCOPE}
    def historical(row):
        return row[0] == case_id and row[7] <= ceiling and row[6] == V5_SCOPE
    def fresh(row):
        return row[0] == case_id and row[7] > ceiling
    if stage == SYNTHESIS:
        count = sum(row[0] == case_id and row[3] == SYNTHESIS and row[6] in scopes for row in rows)
        if count >= V5_STAGE_CAP:
            raise BudgetStop('V5 continuation attempt cap reached including one repair')
        return V5_SCOPE
    historical_extraction = sum(historical(row) and row[3] == EXTRACTION for row in rows)
    if historical_extraction >= V5_STAGE_CAP:
        if sum(fresh(row) and row[3] == EXTRACTION and row[6] == FIX_SCOPE for row in rows) >= V5_STAGE_CAP:
            raise BudgetStop('V5 continuation attempt cap reached including one repair')
        return FIX_SCOPE
    if historical_extraction == 1:
        if sum(fresh(row) and row[3] == EXTRACTION and row[6] == REMAINING_SCOPE for row in rows) >= 1:
            raise BudgetStop('V5 continuation attempt cap reached including one repair')
        return REMAINING_SCOPE
    fresh_stage = sum(fresh(row) and row[3] == EXTRACTION and row[6] == V5_SCOPE for row in rows)
    fresh_case = sum(fresh(row) and row[6] == V5_SCOPE for row in rows)
    if fresh_stage >= V5_STAGE_CAP or fresh_case >= V5_CASE_CAP:
        raise BudgetStop('V5 continuation attempt cap reached including one repair')
    return V5_SCOPE


def check_v5(case_id, stage, mode, config, *, v5_stage_count=0, v5_case_count=0, rows=None):
    from .api_budget import BudgetStop
    if not continuation_authorized(config) or mode != 'live' or case_id not in CASES:
        raise BudgetStop('Outside the authorized v5 continuation')
    if stage not in (EXTRACTION, SYNTHESIS):
        raise BudgetStop('V5 continuation permits only extraction and synthesis')
    ceiling = _historical_ceiling.get()
    if ceiling is None or rows is None:
        if v5_stage_count >= V5_STAGE_CAP or v5_case_count >= V5_CASE_CAP:
            raise BudgetStop('V5 continuation attempt cap reached including one repair')
        return V5_SCOPE
    return _continuation_scope(case_id, stage, rows, ceiling)


@contextmanager
def invocation(repo, vocabulary):
    from .providers.openai_responses import OpenAIResponsesAdapter
    config = activate(load_config(repo.root, environ={}))
    if not config.api_key.strip():
        raise DataError('OPENAI_API_KEY is empty. Smoke stopped before dispatch.')
    if config.allow_paid_calls:
        raise DataError('General paid execution must remain disabled')
    if not config.semantic_v5:
        raise DataError('V5 continuation requires the semantic v5 contract')
    scoped = replace(config, allow_paid_calls=True)
    directory = repo.root/'work/phase3/v5_live'
    token = _active.set(scoped)
    continuation = _v5.set(True)
    ceiling = _historical_ceiling.set(HISTORICAL_ATTEMPT_CEILING)
    try:
        adapter = OpenAIResponsesAdapter(scoped, vocabulary=vocabulary)
        directory.mkdir(parents=True, exist_ok=True)
        register(directory)
        yield scoped, adapter, directory
    finally:
        _historical_ceiling.reset(ceiling)
        _v5.reset(continuation)
        _active.reset(token)


def extract_case(repo, vocabulary, case_id):
    """One guarded extraction, including its single targeted repair when validation rejects the first response."""
    from .checkpoint_io import save
    from .ledger_extraction import extract_ledger
    from .source_packs import SourcePackBuilder
    if case_id not in CASES:
        raise DataError('Outside the five-case continuation')
    with invocation(repo, vocabulary) as (config, adapter, directory):
        pack = SourcePackBuilder(repo).build(repo.request(case_id))
        document, result = extract_ledger(repo, pack, config, adapter=adapter, cache_dir=directory/'cache',
                                          trace_dir=directory/'traces', explicit_final_run=True)
        save(directory/'extraction_status'/(case_id+'.json'), {
            'case_id': case_id, 'status': result['status'], 'execution': result['execution'],
            'actual_provider_requests': result['actual_provider_requests'],
            'attempt_count': len(result['attempts']),
            'validation': result['validation'], 'has_document': document is not None})
        return result['status']


def execute(repo, vocabulary, cases=None):
    from .batch import Batch
    selected = normalize(cases)
    with invocation(repo, vocabulary) as (config, adapter, directory):
        authority = repo.root/'work/phase3/capacity_authority.json'
        runner = Batch(repo, config, directory, adapter, authority)
        manifest = runner.run(selected, execute=True, explicit=True, stop_on_block=True)
        return {cid: manifest['cases'][cid]['status'] for cid in selected}


# Authorization scope only. Digest pins the reviewed complete v4 request.
_corrected = ContextVar('single_corrected_extraction', default=False)
REVIEWED_DIGEST = '4fda3a67b6a84775b7037701d1494c74802b081ad893e7ae55829ffd796dcbd6'


def check_corrected(case_id, stage, digest, amount, prior_count):
    from .api_budget import BudgetStop
    from .stage_policy import EXTRACTION
    if (case_id != 'case_01' or stage != EXTRACTION or digest != REVIEWED_DIGEST
            or amount > Decimal('0.34608') or prior_count != 2):
        raise BudgetStop('Outside one additional registered extraction authorization')


def corrected_once(repo, vocabulary):
    from .batch import SourcePackBuilder, extract_ledger, save, locked
    from .providers.openai_responses import OpenAIResponsesAdapter
    from .preflight_wire import VERSION as wire_version
    config = activate(load_config(repo.root, environ={}))
    if (config.allow_paid_calls or not config.api_key.strip() or
            wire_version != 'registered-extraction-v4'):
        raise DataError('Corrected extraction preconditions failed')
    path = repo.root/'work/phase3/corrected'
    pack = SourcePackBuilder(repo).build(repo.request('case_01'))
    scoped = replace(config, allow_paid_calls=True)
    with locked(path):
        adapter = OpenAIResponsesAdapter(scoped, vocabulary=vocabulary)
        token = _active.set(scoped)
        restrict = _corrected.set(True)
        try:
            doc, result = extract_ledger(repo, pack, scoped, adapter=adapter,
                cache_dir=path/'cache', trace_dir=path/'traces', explicit_final_run=True)
        finally:
            _corrected.reset(restrict)
            _active.reset(token)
        save(path/'result.json',result)
        if doc is not None:
            save(path/'ledger.json',doc)
        return result['status'], adapter.transport.network_attempts
