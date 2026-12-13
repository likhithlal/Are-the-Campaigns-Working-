"""Offline configuration validation; importing this module never contacts a provider."""
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
import os
import re
from .models import DataError

PINNED_MODEL='gpt-5.4-mini-2026-03-17'
MAX_REVIEWED_INPUT_TOKENS=8000
MAX_REVIEWED_OUTPUT_TOKENS=3000


@dataclass(frozen=True)
class RunConfig:
    root: Path
    provider: str
    model: str
    base_url: str
    api_key: str = field(repr=False)
    allow_paid_calls: bool
    max_budget_usd: Decimal
    input_price_per_million: Decimal
    cached_input_price_per_million: Decimal
    output_price_per_million: Decimal
    max_input_tokens: int
    max_output_tokens: int
    max_attempts_per_case: int
    max_total_attempts: int
    timeout_seconds: int
    sdk_max_retries: int
    reasoning_effort: str
    service_tier: str
    input_mode: str
    allow_hosted_tools: bool
    dataset_dir: Path
    requests_path: Path
    output_path: Path
    creative_cache_path: Path
    run_dir: Path
    trace_dir: Path
    llm_cache_dir: Path
    budget_state_path: Path
    usage_report_path: Path
    evaluation_report_path: Path
    stage_policy: str | None = None
    semantic_v5: bool = True

    @property
    def attempt_reservation_usd(self):
        # Cached inputs are conservatively charged at the uncached price.
        return (self.max_input_tokens*self.input_price_per_million +
                self.max_output_tokens*self.output_price_per_million)/Decimal(1_000_000)

    def require_paid_authorization(self, explicit_final_run=False):
        if explicit_final_run is not True:
            raise DataError('An explicit final-run authorization is required')
        if not self.allow_paid_calls:
            raise DataError('Paid calls are disabled by AGENT_ALLOW_PAID_CALLS')
        if not self.api_key.strip():
            raise DataError('OPENAI_API_KEY is empty; add it locally before authorizing the final run')

    def public_summary(self):
        return {'provider':self.provider, 'model':self.model,
                'api_key_configured':bool(self.api_key.strip()),
                'paid_calls_enabled':self.allow_paid_calls,
                'explicit_final_run_required':True, 'max_api_budget_usd':self.max_budget_usd,
                'max_input_tokens':self.max_input_tokens, 'max_output_tokens':self.max_output_tokens,
                'max_attempts_per_case':self.max_attempts_per_case,
                'max_total_api_attempts':self.max_total_attempts,
                'worst_case_reservation_per_attempt_usd':self.attempt_reservation_usd,
                'worst_case_all_attempts_usd':self.attempt_reservation_usd*self.max_total_attempts,
                'budget_state_path':str(self.budget_state_path),
                'api_transport_implemented':True, 'task_level_live_authorization_required':True,
                'final_output_generation_implemented':False}


def parse_env_file(path):
    """Accept literal KEY=value settings; never evaluate or expand shell content."""
    result={}
    for number,line in enumerate(Path(path).read_text(encoding='utf-8').splitlines(),1):
        line=line.strip()
        if not line or line.startswith('#'):
            continue
        key,separator,value=line.partition('=')
        key=key.strip();value=value.strip()
        if not separator or not re.fullmatch(r'[A-Z][A-Z0-9_]*',key):
            raise DataError(f'Configuration line {number}: expected an uppercase KEY=value setting')
        if key in result:
            raise DataError(f'Configuration line {number}: duplicate setting {key}')
        if value.startswith(('"',"'")):
            if len(value)<2 or value[-1]!=value[0]:
                raise DataError(f'Configuration line {number}: unmatched quotes for {key}')
            value=value[1:-1]
        result[key]=value
    return result


def load_config(root=None, env_file=None, environ=None):
    root=Path(root or Path(__file__).resolve().parents[2]).resolve()
    settings=parse_env_file(env_file or root/'.env')
    # Existing process configuration takes precedence. It is never dumped or logged.
    environment=os.environ if environ is None else environ
    settings.update({key:environment[key] for key in settings if key in environment})

    def get(key):
        if key not in settings:
            raise DataError(f'Missing required configuration setting {key}')
        return settings[key]

    def positive_int(key,zero=False):
        value=get(key)
        if not re.fullmatch(r'\d+',value) or int(value)<(0 if zero else 1):
            raise DataError(f'{key} must be a {"nonnegative" if zero else "positive"} integer')
        return int(value)

    def money(key):
        try:
            value=Decimal(get(key))
        except InvalidOperation:
            raise DataError(f'{key} must be a finite positive decimal') from None
        if not value.is_finite() or value<=0:
            raise DataError(f'{key} must be a finite positive decimal')
        return value

    def boolean(key):
        if get(key) not in {'true','false'}:
            raise DataError(f'{key} must be true or false')
        return get(key)=='true'

    def path(key):
        value=get(key)
        if not value:
            raise DataError(f'{key} must name a path')
        return (root/value).resolve()

    config=RunConfig(root=root,provider=get('AGENT_LLM_PROVIDER'),model=get('OPENAI_MODEL'),
        base_url=get('OPENAI_BASE_URL'),api_key=get('OPENAI_API_KEY'),
        allow_paid_calls=boolean('AGENT_ALLOW_PAID_CALLS'),max_budget_usd=money('AGENT_MAX_API_BUDGET_USD'),
        input_price_per_million=money('OPENAI_INPUT_PRICE_USD_PER_1M_TOKENS'),
        cached_input_price_per_million=money('OPENAI_CACHED_INPUT_PRICE_USD_PER_1M_TOKENS'),
        output_price_per_million=money('OPENAI_OUTPUT_PRICE_USD_PER_1M_TOKENS'),
        max_input_tokens=positive_int('AGENT_MAX_INPUT_TOKENS'),max_output_tokens=positive_int('AGENT_MAX_OUTPUT_TOKENS'),
        max_attempts_per_case=positive_int('AGENT_MAX_ATTEMPTS_PER_CASE'),max_total_attempts=positive_int('AGENT_MAX_TOTAL_API_ATTEMPTS'),
        timeout_seconds=positive_int('OPENAI_TIMEOUT_SECONDS'),sdk_max_retries=positive_int('OPENAI_MAX_RETRIES',zero=True),
        reasoning_effort=get('OPENAI_REASONING_EFFORT'),service_tier=get('OPENAI_SERVICE_TIER'),
        input_mode=get('AGENT_LLM_INPUT_MODE'),allow_hosted_tools=boolean('AGENT_ALLOW_HOSTED_TOOLS'),
        dataset_dir=path('AGENT_DATASET_DIR'),requests_path=path('AGENT_REQUESTS_PATH'),
        output_path=path('AGENT_OUTPUT_PATH'),creative_cache_path=path('AGENT_CREATIVE_CACHE_PATH'),
        run_dir=path('AGENT_RUN_DIR'),trace_dir=path('AGENT_TRACE_DIR'),llm_cache_dir=path('AGENT_LLM_CACHE_DIR'),
        budget_state_path=path('AGENT_API_BUDGET_STATE_PATH'),usage_report_path=path('AGENT_USAGE_REPORT_PATH'),
        evaluation_report_path=path('AGENT_EVALUATION_REPORT_PATH'))
    # The spending authorization belongs to this task and cannot be raised via env edits.
    if config.max_budget_usd>Decimal('20'):
        raise DataError('The authorized total API budget is at most USD 20')
    if config.provider!='openai' or config.base_url!='https://api.openai.com/v1':
        raise DataError('Only the configured official OpenAI provider endpoint is supported')
    if config.model!=PINNED_MODEL:
        raise DataError('A model change requires a reviewed pricing/configuration update')
    if (config.input_price_per_million<Decimal('0.75') or config.output_price_per_million<Decimal('4.50') or
            config.cached_input_price_per_million<Decimal('0.075') or config.cached_input_price_per_million>config.input_price_per_million):
        raise DataError('Pricing must conservatively cover the documented selected model rates')
    if config.reasoning_effort!='none' or config.service_tier!='default':
        raise DataError('This reviewed cost envelope uses reasoning none and the default service tier')
    if config.input_mode!='text_only' or config.allow_hosted_tools:
        raise DataError('This reviewed cost envelope requires text-only input and no hosted paid tools')
    if config.sdk_max_retries!=0:
        raise DataError('Automatic SDK retries must be disabled; every retry requires a budget reservation')
    if config.attempt_reservation_usd>config.max_budget_usd:
        raise DataError('One full attempt exceeds the configured API budget')
    if config.max_input_tokens>MAX_REVIEWED_INPUT_TOKENS or config.max_output_tokens>MAX_REVIEWED_OUTPUT_TOKENS:
        raise DataError('Token limits exceed this reviewed final-run configuration')
    if config.dataset_dir not in config.requests_path.parents or not config.requests_path.is_file():
        raise DataError('Requests must be an existing input under the configured dataset directory')
    if not config.creative_cache_path.is_file():
        raise DataError('The configured creative observation cache does not exist')
    code_root=root/'code'
    for destination in (config.run_dir,config.trace_dir,config.llm_cache_dir,config.budget_state_path,config.output_path):
        if config.dataset_dir==destination or config.dataset_dir in destination.parents or code_root==destination or code_root in destination.parents:
            raise DataError('Run/output destinations must be outside supplied inputs and code/')
        if root not in destination.parents:
            raise DataError('Run/output destinations must stay inside this checkout')
    for destination in (config.trace_dir,config.llm_cache_dir,config.budget_state_path):
        if config.run_dir not in destination.parents:
            raise DataError('Trace/cache/budget state must remain under the configured run directory')
    if config.output_path.suffix!='.csv':
        raise DataError('Final output path must name a CSV file')
    return config
