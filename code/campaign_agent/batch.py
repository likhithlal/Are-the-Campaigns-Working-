"""Resumable, explicitly scoped execution. No provider is touched by manifest preparation."""
import csv
import fcntl
from contextlib import contextmanager
from pathlib import Path

from .checkpoint_io import atomic_file,save,read,file_hash
from .api_budget import BudgetStop
from .models import DataError
from .output_rows import HEADER, assemble
from .row_validation import row_context, validate_row
from .source_packs import SourcePackBuilder, content_hash
from .synthesis import synthesis_material, synthesize
from .ledger_extraction import extract_ledger
from .stage_policy import ENVELOPES, VERSION, TRANSPORT_BYTES


def scored_ids(repo):
    ids=[q.case_id for q in repo.requests if q.source.table=='marketing_requests.csv']
    if len(ids)!=500 or len(set(ids))!=500:raise DataError('Expected exactly 500 unique scored IDs')
    return ids


@contextmanager
def locked(directory):
    directory.mkdir(parents=True,exist_ok=True)
    with (directory/'batch.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        yield


def identity(repo,config,mode):
    code=repo.root/'code'
    files=sorted(set((list((code/'campaign_agent').rglob('*.py'))+list((code/'prompts').glob('*.txt'))+
             list((code/'resources').glob('*.json'))+[repo.root/'problem_statement.md']+
             list(repo.dataset.glob('*.sqlite'))+list(repo.dataset.glob('*requests.csv'))+
             [p for folder in ('media','campaign_briefs') for p in (repo.dataset/folder).rglob('*') if p.is_file()])))
    return content_hash({'files':[(p.name,file_hash(p)) for p in files],'policy':VERSION,'envelopes':ENVELOPES,
        'semantic_v5':config.semantic_v5,'transport_bytes':TRANSPORT_BYTES,'mode':mode,'provider':config.provider,'model':config.model,
        'reasoning':config.reasoning_effort,'tier':config.service_tier,'limits':[config.max_attempts_per_case,
        config.max_total_attempts,config.max_budget_usd],'wallet':str(config.budget_state_path),
        'prices':[config.input_price_per_million,config.cached_input_price_per_million,config.output_price_per_million]})


def initialize(repo,config,directory,mode):
    ids=scored_ids(repo)
    if mode not in {'live','replay'} or config.stage_policy!=VERSION:raise DataError('Invalid batch execution profile')
    path=directory/'manifest.json'
    fingerprint=identity(repo,config,mode)
    if path.exists():
        manifest=read(path)
        sources_only=all(set(item.get('stages') or {})<={'sources'} for item in manifest['cases'].values())
        if manifest['identity']!=fingerprint and manifest.get('scored_ids')==ids and manifest.get('mode')==mode and sources_only:
            from .smoke import _v5
            if _v5.get():
                manifest['prior_identity']=manifest['identity']
                manifest['identity']=fingerprint
                manifest['bounded_continuation']='semantic-v5-operand-fix'
                save(path,manifest)
        if manifest['identity']!=fingerprint and manifest.get('scored_ids')==ids and manifest.get('mode')==mode:
            from .full_run import authorized as full_authorized
            if full_authorized(config):
                manifest['prior_identity']=manifest['identity']
                manifest['identity']=fingerprint
                manifest['bounded_continuation']='scored-source-revalidation'
                save(path,manifest)
        if manifest['identity']!=fingerprint or manifest['scored_ids']!=ids or manifest['mode']!=mode:
            raise DataError('Incompatible checkpoint identity; history preserved')
        if not set(ids)<=manifest['cases'].keys():raise DataError('Incomplete scored manifest')
    else:
        manifest={'identity':fingerprint,'mode':mode,'scored_ids':ids,'cases':{
            cid:{'namespace':'marketing_requests.csv','status':'not_started','stages':{}} for cid in ids}}
        save(path,manifest)
    return manifest


class Batch:
    def __init__(self,repo,config,directory,adapter=None,authority=None):
        self.repo=repo
        self.config=config
        if config.dataset_dir!=repo.dataset or config.requests_path!=repo.dataset/'marketing_requests.csv':
            raise DataError('Configured dataset/request identity does not match the scored repository')
        if config.creative_cache_path!=(repo.root/'code/resources/creative_observations.json'):
            raise DataError('Configured observation registry differs from the source-pack registry')
        self.directory=Path(directory).resolve()
        if repo.root/'work' not in self.directory.parents:
            raise DataError('Batch checkpoints must be inside work/')
        self.adapter=adapter
        self.mode=adapter.mode if adapter else 'live'
        self.authority=Path(authority) if authority else None
        self.authority_case=read(self.authority)['case_id'] if authority else None

    def run(self,ids=(),*,execute=False,explicit=False,stop_on_block=False):
        directory=self.directory
        with locked(directory):
            m=initialize(self.repo,self.config,directory,self.mode)
            if len(set(ids))!=len(ids):raise DataError('Duplicate requested IDs')
            requests=[self.repo.request(i) for i in ids]
            for q in requests:
                m['cases'].setdefault(q.case_id,{'namespace':q.source.table,'status':'not_started','stages':{}})
                if m['cases'][q.case_id]['namespace']!=q.source.table:raise DataError('Request namespace collision')
            save(directory/'manifest.json',m)
            if not execute:return m
            if not requests or self.adapter is None:raise DataError('Execution needs an explicit case list or full-run selection and adapter')
            self.adapter.authorize(explicit)
            if self.adapter.budget.unsettled():raise DataError('Outstanding accounting hold; reconcile before resuming')
            active=[key for key,item in m['cases'].items() if item['status']=='in_flight']
            if any(c['status']=='accounting_hold' for c in m['cases'].values()) or any(key not in ids for key in active):
                raise DataError('Outstanding dispatch/accounting hold; reconcile before resuming')
            requests.sort(key=lambda q:q.case_id not in active)
            b=SourcePackBuilder(self.repo)
            for q in requests:
                state=m['cases'][q.case_id]
                recover_stage=state.get('active_stage') if state['status']=='in_flight' else None
                from .full_run import authorized as full_authorized
                if recover_stage and full_authorized(self.config,q.case_id) and not self.adapter.budget.unsettled():
                    recover_stage=None
                auth=self.authority if q.case_id==self.authority_case else None
                ah=file_hash(auth) if auth else None
                if 'authority_hash' in state and state['authority_hash']!=ah:
                    raise DataError('Scoped authorization changed; checkpoint incompatible')
                state['authority_hash']=ah
                if state['status']=='blocked':
                    from .smoke import _v5
                    if (_v5.get() and set(state.get('stages') or {})<={'sources'}
                            and not state.get('continuation_opened')):
                        state['continuation_opened']=True
                        state.pop('reason',None)
                        state['status']='checkpointed' if 'sources' in state.get('stages',{}) else 'not_started'
                    else:
                        if stop_on_block:break
                        continue
                def persist():save(directory/'manifest.json',m)
                case=directory/'cases'/q.case_id
                def record(stage,obj,origin):
                    path=case/(stage+'.json')
                    save(path,obj)
                    state['stages'][stage]={'digest':file_hash(path),'execution':origin,'origin_mode':self.mode}
                    state['status']='checkpointed'
                    persist()
                for name,metadata in state['stages'].items():
                    if file_hash(case/(name+'.json'))!=metadata['digest'] or metadata['origin_mode']!=self.mode:
                        raise DataError('Corrupt checkpoint '+q.case_id+'/'+name)
                if state['status'] in ('passed','conditional'):continue
                def before_call(stage):
                    state.update(status='in_flight',active_stage=stage)
                    persist()
                try:
                    stage='sources'
                    pack=b.build(q)
                    if state.get('pack_hash',pack['pack_hash'])!=pack['pack_hash']:raise DataError('Stale source pack')
                    state['pack_hash']=pack['pack_hash']
                    if 'sources' not in state['stages']:record('sources',pack,'local')
                    if 'extraction' not in state['stages']:
                        stage='extraction'
                        before_call('extraction')
                        doc,report=extract_ledger(self.repo,pack,self.config,adapter=self.adapter,
                              cache_dir=directory/'cache',trace_dir=directory/'traces',explicit_final_run=explicit,cache_only=recover_stage=='extraction')
                        if self.adapter.budget.unsettled():raise DataError('Unresolved project accounting')
                        if doc is None:raise DataError('Extraction failed: '+str(report['validation']['issues']))
                        record('extraction',doc,report['execution'])
                    ledger=case/'extraction.json'
                    doc=read(ledger)
                    if 'validation' not in state['stages']:
                        record('validation',doc['validation'],'local')
                    stage='context_build'
                    plan,_,catalog=row_context(self.repo,q,ledger,auth,b)
                    if 'planning' not in state['stages']:
                        record('planning',plan,'local')
                    stage='planning'
                    if plan['status'] not in ('optimal','conditional','qualified'):raise DataError('Planning blocked: '+str(plan['issues']))
                    if 'synthesis' not in state['stages']:
                        stage='synthesis'
                        before_call('synthesis')
                        receipt={}
                        selection=synthesize(self.repo,catalog,self.config,self.adapter,explicit_final_run=explicit,
                              cache_dir=directory/'cache',trace_dir=directory/'traces',receipt=receipt,cache_only=recover_stage=='synthesis')
                        if self.adapter.budget.unsettled():raise DataError('Unresolved project accounting')
                        record('synthesis',selection,receipt['execution'])
                    sel=read(case/'synthesis.json')
                    stage='row_validation'
                    row=assemble(q,plan,catalog,sel,synthesis_material(self.repo.root)[1])
                    verdict=validate_row(row,self.repo,q,ledger,sel,auth)
                    if verdict['status'] not in ('passed','conditional'):raise DataError('Independent row validation failed: '+str(verdict))
                    record('row',{'row':row,'validation':verdict},'local')
                    state['status']=verdict['status']
                    state['decision_status']=plan['status']
                except (ValueError,KeyError,TypeError) as exc:
                    message=str(exc)
                    stop=self.adapter.budget.unsettled() or isinstance(exc,BudgetStop) or (recover_stage is not None and state['status']=='in_flight')
                    state.update(status='accounting_hold' if stop else 'blocked',reason=message,failed_stage=stage)
                    persist()
                    if stop or stop_on_block:break
                persist()
            return m

    def publish(self,path):
        """Intentionally has no preflight CLI entry. Revalidate all rows before replacing the final file."""
        if self.adapter is None or self.mode!='live':raise DataError('Publication requires live-origin execution')
        self.adapter.authorize(True)
        if Path(path).resolve()!=self.config.output_path:raise DataError('Unexpected final destination')
        with locked(self.directory):
            manifest=initialize(self.repo,self.config,self.directory,self.mode)
            if self.adapter.budget.unsettled():raise DataError('Outstanding billing')
            rows=[]
            for cid in scored_ids(self.repo):
                state=manifest['cases'][cid]
                if state['status'] not in ('passed','conditional'):raise DataError('Incomplete scored case '+cid)
                case=self.directory/'cases'/cid
                for key in ('sources','extraction','validation','planning','synthesis','row'):
                    item=state['stages'][key]
                    if item['origin_mode']!='live' or item['digest']!=file_hash(case/(key+'.json')):
                        raise DataError('Invalid checkpoint at publication')
                if read(case/'extraction.json')['extraction_provenance'].get('mode')!='live':raise DataError('Missing live extraction provenance')
                entry=read(case/'row.json')['row']
                if set(entry)!=set(HEADER) or entry['case_id']!=cid:raise DataError('Row identity or header mismatch')
                row={k:entry[k] for k in HEADER}
                auth=self.authority if cid==self.authority_case else None
                q=self.repo.request(cid,'marketing_requests.csv')
                check=validate_row(row,self.repo,q,case/'extraction.json',read(case/'synthesis.json'),auth)
                if check['status']!=state['status']:raise DataError('Required contract validation failed for '+cid)
                rows.append(row)
            publish_checked(path,manifest['scored_ids'],rows)


def publish_checked(path,ids,rows):
    if len(ids)!=500 or len(set(ids))!=500 or [r['case_id'] for r in rows]!=ids or any(tuple(r)!=HEADER for r in rows):
        raise DataError('Atomic publication requires complete unique ordered scored coverage and matching headers')
    def write(stream):
        writer=csv.DictWriter(stream,fieldnames=HEADER,lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
    atomic_file(Path(path),write)
