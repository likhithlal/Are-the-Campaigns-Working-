"""Explicit, process-scoped authorization for the 500 scored requests."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from datetime import datetime, timezone

from .checkpoint_io import read, save
from .config import load_config
from .models import DataError
from .stage_policy import activate

SCOPE = 'scored-full-run'
_active = ContextVar('scored_full_run', default=None)


def authorized(config, case_id=None):
    state = _active.get()
    return bool(state and state[0] is config and
                (case_id is None or case_id in state[1]))


@contextmanager
def invocation(repo, vocabulary):
    from .batch import scored_ids
    from .providers.openai_responses import OpenAIResponsesAdapter
    original = activate(load_config(repo.root, environ={}))
    if not original.api_key.strip():
        raise DataError('OPENAI_API_KEY is empty')
    config = replace(original, allow_paid_calls=True)
    ids = frozenset(scored_ids(repo))
    directory = config.run_dir
    directory.mkdir(parents=True, exist_ok=True)
    record = directory/'full_run_authorization.json'
    expected = {'scope': SCOPE, 'cases': sorted(ids), 'model': config.model,
                'project_limit_usd': str(config.max_budget_usd),
                'wallet': str(config.budget_state_path)}
    if record.exists():
        if read(record) != expected:
            raise DataError('Full-run authorization record changed')
    else:
        save(record, expected)
    token = _active.set((config, ids))
    try:
        yield config, OpenAIResponsesAdapter(config, vocabulary=vocabulary), directory
    finally:
        _active.reset(token)
