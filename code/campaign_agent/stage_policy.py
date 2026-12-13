"""Explicit Phase 3 application envelopes. Authorization and the wallet stay project-wide."""
from dataclasses import dataclass, replace
from decimal import Decimal
from .exact_json import dumps
from .models import DataError

VERSION = 'responses-preflight-3.1'
CONTEXT = 400_000
MAX_OUTPUT = 128_000
TRANSPORT_BYTES = 131_072
FRAMING_MARGIN = 512
EXTRACTION = 'constraint_extraction'
SYNTHESIS = 'recommendation_synthesis'
CLARIFICATION = 'semantic_clarification_v1'


@dataclass(frozen=True)
class Envelope:
    input_tokens: int
    output_tokens: int


ENVELOPES = {CLARIFICATION: Envelope(12_288, 2048), EXTRACTION: Envelope(16_384, 10_240), SYNTHESIS: Envelope(24_576, 1_024)}


def activate(config):
    """Explicit selection replaces legacy default envelopes, retaining stricter custom limits."""
    if config.max_input_tokens != 8000 or config.max_output_tokens != 3000:
        raise DataError('Custom legacy token settings require an explicitly reviewed stage policy')
    return replace(config, stage_policy=VERSION,
                   max_attempts_per_case=4 if config.max_attempts_per_case==2 else min(4,config.max_attempts_per_case),
                   max_total_attempts=1100 if config.max_total_attempts==1000 else min(1100,config.max_total_attempts))


def envelope(config, stage):
    if config.stage_policy != VERSION or stage not in ENVELOPES:
        raise DataError('Unknown application stage policy')
    return ENVELOPES[stage]


def reservation(config, stage):
    limits=envelope(config,stage)
    # Billing depends on server framing. Hold the entire documented context at
    # the uncached input price, plus all allowed output, until usage reconciles.
    return (CONTEXT*config.input_price_per_million +
            limits.output_tokens*config.output_price_per_million)/Decimal(1_000_000)


def measure(payload, config, stage, tokenizer):
    limits=envelope(config,stage)
    wire=dumps(payload)
    size=len(wire.encode('utf-8'))
    estimated=len(tokenizer.encode_ordinary(wire))+FRAMING_MARGIN
    checks={'application_input_fit':estimated<=limits.input_tokens,
            'application_output_matches':payload.get('max_output_tokens')==limits.output_tokens,
            'transport_fit':size<=TRANSPORT_BYTES,
            'estimated_model_fit':estimated+limits.output_tokens<=CONTEXT and limits.output_tokens<=MAX_OUTPUT}
    return {'utf8_bytes':size,'estimated_input_tokens':estimated,'output_allowance':limits.output_tokens,
            **checks,'fits':all(checks.values())}
