"""Exact Responses usage accounting and credential-safe development traces."""
from decimal import Decimal
from pathlib import Path
import json
from .exact_json import dumps
from .models import DataError

PRICING_SOURCE='https://developers.openai.com/api/docs/models/gpt-5.4-mini'


def response_usage(usage,config):
    if usage is None:return {'status':'unknown','provider_usage':None,'calculated_cost_usd':None}
    def count(value):
        if type(value) is not int or value<0:raise DataError('Invalid provider usage count')
        return value
    if not isinstance(usage,dict) or not {'input_tokens','output_tokens'}<=set(usage):
        raise DataError('Incomplete provider usage object')
    inputs=count(usage['input_tokens']);outputs=count(usage['output_tokens'])
    cached_raw=(usage.get('input_tokens_details') or {}).get('cached_tokens')
    reasoning_raw=(usage.get('output_tokens_details') or {}).get('reasoning_tokens')
    cached=None if cached_raw is None else count(cached_raw)
    reasoning=None if reasoning_raw is None else count(reasoning_raw)
    if (cached is not None and cached>inputs) or (reasoning is not None and reasoning>outputs):raise DataError('Usage subtotals exceed already-included totals')
    if 'total_tokens' in usage and count(usage['total_tokens'])!=inputs+outputs:raise DataError('Provider total token mismatch')
    # Reasoning is already included in output_tokens, and cached tokens in input_tokens.
    cost=None if cached is None else ((inputs-cached)*config.input_price_per_million+cached*config.cached_input_price_per_million+
          outputs*config.output_price_per_million)/Decimal(1_000_000)
    return {'status':'partial_usage' if cached is None else 'reported','provider_usage':usage,'input_tokens':inputs,'output_tokens':outputs,
            'cached_input_tokens':cached,'reasoning_tokens_included':reasoning,
            'calculated_cost_usd':cost,'exceeds_token_reservation':inputs>config.max_input_tokens or outputs>config.max_output_tokens,
            'pricing':{'input_per_million':config.input_price_per_million,'cached_input_per_million':config.cached_input_price_per_million,
                       'output_per_million':config.output_price_per_million,'source':PRICING_SOURCE}}


def sanitize(value,secrets=()):
    if isinstance(value,dict):
        return {key:sanitize(v,secrets) for key,v in value.items() if key.lower() not in
                {'authorization','headers','api_key','openai_api_key','access_token','credentials'}}
    if isinstance(value,(tuple,list)):return [sanitize(v,secrets) for v in value]
    if isinstance(value,str):
        for secret in secrets:
            if secret:value=value.replace(secret,'[REDACTED]')
        return value
    return value


def write_trace(path,record,secrets=()):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    clean=sanitize(record,secrets)
    with path.open('x',encoding='utf-8',newline='\n') as stream:
        stream.write(dumps(clean)+'\n')
    return clean
