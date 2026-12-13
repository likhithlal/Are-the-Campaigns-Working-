"""Responses API encoder/parser with invocation-scoped live authorization and explicit attempts."""
from dataclasses import dataclass
from decimal import Decimal
from time import monotonic
from pathlib import Path
import json
from ..api_budget import ApiBudget
from ..exact_json import dumps
from ..ledger_validation import strict_loads
from ..models import DataError
from ..usage import sanitize
from ..source_packs import content_hash

ADAPTER_VERSION='responses-adapter-v1'


class ProviderError(DataError):
    def __init__(self,code,message,retryable=False):
        super().__init__(message);self.code=code;self.retryable=retryable


def require_live_execution(config,explicit_final_run=False):
    # The task-level authorization is independent of .env, a key and a future cap.
    from ..smoke import authorized
    from ..full_run import authorized as full_authorized
    if not (authorized(config) or full_authorized(config)):
        raise ProviderError('live_disabled','Live execution requires a scoped authorization.')
    config.require_paid_authorization(explicit_final_run)


class ReplayTransport:
    """Marker for explicit offline tests/runners; production CLI never constructs one."""
    mode='replay'
    network_attempts=0

    def send(self,payload,**kwargs):
        raise NotImplementedError


class OpenAIResponsesTransport:
    mode='live'
    def __init__(self):self.network_attempts=0

    def send(self,payload,*,config,reservation,explicit_final_run=False):
        require_live_execution(config,explicit_final_run)
        if reservation is None:raise ProviderError('missing_reservation','A persistent reservation is required')
        ApiBudget(config).claim_dispatch(reservation,content_hash(payload) if config.stage_policy else None)
        # No SDK, hidden retry, redirect, model-list or credential-check path exists.
        import urllib.request
        import urllib.error
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs):return None
        request=urllib.request.Request(config.base_url+'/responses',data=dumps(payload).encode('utf-8'),
            headers={'Authorization':'Bearer '+config.api_key,'Content-Type':'application/json'},method='POST')
        opener=urllib.request.build_opener(NoRedirect())
        self.network_attempts+=1
        try:
            with opener.open(request,timeout=config.timeout_seconds) as response:
                return strict_loads(response.read(4_000_001).decode('utf-8'))
        except urllib.error.HTTPError as error:
            # Record only status and known machine codes. Error text can echo credentials.
            code = f'http_{error.code}'
            try:
                reason = json.loads(error.read(65536))['error']['code']
                if reason in ('invalid_api_key','invalid_json_schema','insufficient_quota',
                              'model_not_found','unsupported_parameter','rate_limit_exceeded'):
                    code += '_' + reason
            except (KeyError, TypeError, ValueError, OSError):
                pass
            raise ProviderError(code, 'Provider rejected the request') from None
        except Exception:
            raise ProviderError('ambiguous_transport_error','Provider request failed; billing remains uncertain',True) from None


def request_payload(config,prompt,schema,pack,repair=None):
    from ..token_fit import compact_sources, share_repeated_text
    source_text='SOURCE_PACK\n'+dumps(share_repeated_text(compact_sources(pack) if 'sources' in pack and 'creative_observations' in pack else pack))
    if repair is not None:
        source_text+='\nVALIDATION_ERRORS\n'+dumps(repair)
    return {'model':config.model,'input':[{'role':'system','content':[{'type':'input_text','text':prompt}]},
             {'role':'user','content':[{'type':'input_text','text':source_text}]}],
            'text':{'format':{'type':'json_schema','name':'campaign_constraint_extraction','strict':True,'schema':schema}},
            'reasoning':{'effort':config.reasoning_effort},'max_output_tokens':config.max_output_tokens,
            'service_tier':config.service_tier,'store':False}


def parse_response(response):
    if not isinstance(response,dict):raise ProviderError('invalid_response','Provider response must be an object')
    if response.get('error') is not None:raise ProviderError('api_error','Provider returned an API error')
    if response.get('status')=='incomplete':raise ProviderError('incomplete','Provider output is incomplete; no extraction accepted')
    if response.get('status')!='completed':raise ProviderError('invalid_status','Provider response did not complete')
    texts=[]
    for item in response.get('output',[]):
        if item.get('type')=='refusal':raise ProviderError('refusal','Provider refused extraction')
        if item.get('type')!='message':continue
        for content in item.get('content',[]):
            if content.get('type')=='refusal':raise ProviderError('refusal','Provider refused extraction')
            if content.get('type')=='output_text':texts.append(content['text'])
    if len(texts)!=1:raise ProviderError('invalid_output','Expected exactly one structured output text block')
    try:return strict_loads(texts[0])
    except DataError:raise ProviderError('invalid_json','Structured response contains invalid or duplicate-key JSON') from None


@dataclass
class AdapterAttempt:
    response:dict | None
    data:dict | None
    status:str
    error_code:str | None
    elapsed_seconds:Decimal
    reservation:object
    accounting:dict
    mode:str


class OpenAIResponsesAdapter:
    def __init__(self,config,transport=None,budget=None,*,mode='live',token_counter=None,vocabulary=None):
        self.config=config;self.transport=transport or OpenAIResponsesTransport()
        self.budget=budget or ApiBudget(config);self.mode=mode;self.token_counter=token_counter
        self.tokenizer=None
        if config.stage_policy:
            if vocabulary is None:raise DataError('Phase 3 requires a verified offline tokenizer vocabulary')
            from ..token_fit import load_offline_tokenizer
            self.tokenizer=load_offline_tokenizer(vocabulary)
        if mode not in {'live','replay'}:raise DataError('Unknown adapter execution mode')
        if mode=='replay' and (not isinstance(self.transport,ReplayTransport) or not self.budget.isolated):
            raise DataError('Offline replay requires an explicit replay transport and isolated budget state')
        if mode=='live' and isinstance(self.transport,ReplayTransport):
            raise DataError('Replay transport cannot masquerade as a live provider')
        if mode=='live' and token_counter is not None:
            raise DataError('Synthetic token counters are restricted to offline replay')

    def authorize(self,explicit_final_run=False):
        if self.mode=='live':require_live_execution(self.config,explicit_final_run)
        else:self.config.require_paid_authorization(explicit_final_run)

    def dispatch(self,case_id,payload,*,explicit_final_run=False,stage='constraint_extraction'):
        self.authorize(explicit_final_run)
        from ..stage_policy import CLARIFICATION
        if stage==CLARIFICATION:
            from ..clarification import authorized_payload
            if not authorized_payload(self.config,case_id,payload):raise DataError('Unregistered clarification')
        elif stage not in {'constraint_extraction','recommendation_synthesis'}:raise DataError('Unknown guarded provider stage')
        # Tokenization may require downloaded vocabularies, so no implicit tokenizer fetch is allowed.
        # UTF-8 bytes plus envelope allowance is a conservative fit bound, not an exact token count.
        if self.config.stage_policy:
            from ..stage_policy import measure
            if (set(payload)!={'model','input','text','reasoning','max_output_tokens','service_tier','store'} or
                    payload['service_tier']!=self.config.service_tier or payload['reasoning']!={'effort':self.config.reasoning_effort} or
                    payload['store'] is not False or any(block.get('type')!='input_text' for message in payload['input'] for block in message['content'])):
                raise DataError('Request differs from reviewed text-only pricing policy')
            checks=measure(payload,self.config,stage,self.tokenizer)
            if not checks['fits']:
                raise ProviderError('stage_envelope_exceeded','Complete request exceeds reviewed stage envelope: '+str(checks))
        else:
            bound=self.token_counter(payload) if self.token_counter is not None else len(dumps(payload).encode('utf-8'))+512
            if type(bound) is not int or bound<0:raise DataError('Invalid local token-bound result')
            if bound>self.config.max_input_tokens:
                raise ProviderError('context_bound_exceeded','Complete binding sources exceed the verified input bound; no truncation or dispatch')
            if payload.get('max_output_tokens')!=self.config.max_output_tokens:raise DataError('Unreviewed output ceiling')
        if payload.get('model')!=self.config.model:raise DataError('Unreviewed request model')
        reservation=self.budget.reserve_attempt(case_id,explicit_final_run=explicit_final_run,stage=stage,mode=self.mode,payload_digest=content_hash(payload) if self.config.stage_policy else None)
        started=monotonic();response=None;data=None;error_code=None
        try:
            if self.mode=='replay':self.budget.claim_dispatch(reservation,content_hash(payload) if self.config.stage_policy else None)
            response=self.transport.send(payload,config=self.config,reservation=reservation,explicit_final_run=explicit_final_run)
            usage=response.get('usage') if isinstance(response,dict) else None
            request_id=response.get('id') if isinstance(response,dict) else None
            accounting=self.budget.reconcile_attempt(reservation.attempt_id,usage,request_id)
            if accounting['accounting_status']=='overrun':raise ProviderError('accounting_overrun','Provider usage exceeded the token reservation')
            if self.config.stage_policy and accounting['accounting_status']!='reported':raise ProviderError('unresolved_accounting','Usage must be reconciled before continuing')
            data=parse_response(response);status='completed'
        except ProviderError as error:
            error_code=error.code;status='failed'
            if response is None:
                accounting=self.budget.reconcile_attempt(reservation.attempt_id,None,None,ambiguous=True)
        except Exception:
            error_code='invalid_usage_or_transport';status='failed'
            accounting=self.budget.reconcile_attempt(reservation.attempt_id,None,None,ambiguous=True)
        return AdapterAttempt(sanitize(response,(self.config.api_key,)),data,status,error_code,
            Decimal(str(round(monotonic()-started,6))),reservation,accounting,self.mode)
