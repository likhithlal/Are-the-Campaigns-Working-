"""All-scored coverage accounting. No provider or extraction invocation is permitted."""
from collections import Counter,defaultdict
from pathlib import Path
from .source_packs import SourcePackBuilder,inspection_jobs,safe_output
from .ledger_validation import strict_loads,validate_extraction
from .planning import plan_case
from .exact_json import dumps
from .models import DataError

PRIMARY_STATUSES=('not_yet_extracted','invalid_or_unresolved_extraction','missing_source_or_creative_evidence',
                  'conditional_authorization','supported_planning','unsupported_optimizer_structure','other_blocker')


def audit_coverage(repository,report_dir,ledger_dir=None,vocabulary=None):
    directory=safe_output(Path(report_dir)/'coverage.json',repository).parent
    builder=SourcePackBuilder(repository)
    from .config import load_config
    from .preflight_wire import render
    from .stage_policy import activate,measure,EXTRACTION,TRANSPORT_BYTES
    from .token_fit import load_offline_tokenizer
    config=activate(load_config(repository.root,repository.root/'.env' if (repository.root/'.env').exists() else repository.root/'.env.example'))
    tokenizer=load_offline_tokenizer(vocabulary) if vocabulary else None
    requests=sorted((r for r in repository.requests if r.source.table=='marketing_requests.csv'),key=lambda r:r.case_id)
    if len({r.case_id for r in requests})!=len(requests):raise DataError('Duplicate scored case IDs')
    cases=[];all_jobs=[];batch_limitations=[]
    for request in requests:
        row={'case_id':request.case_id,'primary_status':'not_yet_extracted','blocker_flags':[],
             'extraction_quality':'not assessed; no autonomous model extraction performed',
             'optimizer_topology':'not_yet_assessed','actual_provider_requests':0}
        try:
            pack=builder.build(request)
            safe_output(directory/'source_packs'/(request.case_id+'.json'),repository).write_text(dumps(pack)+'\n',encoding='utf-8')
            row['source_pack_hash']=pack['pack_hash'];row['source_count']=len(pack['sources'])
            row['complete_source_utf8_bytes']=len(dumps(pack).encode('utf-8'))
            payload=render(config,repository.root,EXTRACTION,pack)
            size=len(dumps(payload).encode('utf-8'))
            row['transport_bytes']=size
            if size>TRANSPORT_BYTES:row['blocker_flags'].append('request_byte_limit')
            if tokenizer is None:
                row['future_input_fit']='unassessed; supply the local o200k vocabulary'
            else:
                row['extraction_token_fit']=measure(payload,config,EXTRACTION,tokenizer)
                if not row['extraction_token_fit']['fits']:row['blocker_flags'].append('stage_envelope_exceeded')
            row['synthesis_fit']='unassessed until a validated case ledger and plan exist'
            if pack['missing_evidence']:
                row['primary_status']='missing_source_or_creative_evidence';row['blocker_flags'].append('missing_or_stale_asset_observation')
            jobs=inspection_jobs(pack)
            all_jobs.extend({'case_id':request.case_id,**j} for j in jobs)
            row['additional_inspection_jobs']=len(jobs)
            if jobs:row['blocker_flags'].append('unviewed_table_video_windows')
            grouped=defaultdict(list)
            owned={s['source_id'] for s in pack['sources'] if s['table']=='case_scopes' and s['fields']['case_id']==request.case_id}
            for source in pack['sources']:
                if source['table']=='delivery_report' and source['fields']['scope_id'] in owned:
                    f=source['fields'];grouped[(f['scope_id'],f['ad_id'])].append(source['source_id'])
            duplicates=[{'scope_id':scope,'ad_id':ad,'delivery_ids':ids} for (scope,ad),ids in grouped.items() if len(ids)>1]
            if duplicates:
                row['blocker_flags'].append('multiple_batch_semantics_require_resolution')
                batch_limitations.append({'case_id':request.case_id,'groups':duplicates,
                    'proof':'Funding a pooled candidate requires an explicit reviewed assertion covering its roster, definitions and aggregation.'})
            ledger=None if ledger_dir is None else Path(ledger_dir)/(request.case_id+'.ledger.json')
            if ledger is not None and ledger.is_file():
                document=strict_loads(ledger.read_text(encoding='utf-8'))
                if document.get('source_pack_hash')!=pack['pack_hash']:raise DataError('Stale extracted ledger source pack')
                validated,validation=validate_extraction(document['raw_extraction'],pack,repository.root,document.get('extraction_provenance'))
                row['extraction_mode']=document.get('extraction_provenance',{}).get('mode','unknown')
                row['validation_status']=validation['status']
                if validated is None or not validation['planning_bindings_ready']:
                    row['primary_status']='invalid_or_unresolved_extraction'
                else:
                    preview=plan_case(repository,request,ledger)
                    row['plan_status']=preview['status'];row['plan_issues']=preview['issues']
                    if preview['status']=='conditional':row['primary_status']='conditional_authorization'
                    elif preview['status'] in ('optimal','qualified'):
                        row['primary_status']='supported_planning';row['optimizer_topology']='verified_supported_by_current_pipeline'
                    elif any('laminar' in str(i).lower() or 'unsupported' in str(i).lower() for i in preview['issues']):
                        row['primary_status']='unsupported_optimizer_structure';row['optimizer_topology']='verified_unsupported_by_current_pipeline'
                    else:row['primary_status']='other_blocker'
        except Exception as error:
            row['primary_status']='other_blocker';row['error']=str(error) if isinstance(error,DataError) else type(error).__name__
        cases.append(row)
    counts={status:sum(c['primary_status']==status for c in cases) for status in PRIMARY_STATUSES}
    flags=Counter(flag for c in cases for flag in c['blocker_flags'])
    job_groups={}
    asset_job_groups={}
    for job in all_jobs:
        identity=(job['ad_id'],job['kind'],job.get('start_ms'),job.get('end_ms'),dumps(job.get('bbox')))
        group=job_groups.setdefault(identity,{**job,'case_ids':[]})
        group['case_ids'].append(job['case_id'])
        asset_identity=(job.get('asset_sha256') or job['ad_id'],job['kind'],job.get('start_ms'),job.get('end_ms'),dumps(job.get('bbox')))
        asset_group=asset_job_groups.setdefault(asset_identity,{**job,'references':[]})
        asset_group['references'].append({'case_id':job['case_id'],'ad_id':job['ad_id'],'source_ids':job['source_ids']})
    report={'version':'coverage-v1','total':len(cases),'primary_status_counts':counts,'blocker_counts':dict(sorted(flags.items())),
            'cases':cases,'actual_provider_requests':0,'live_extraction_quality':'untested',
            'identified_pipeline_batch_limitations':batch_limitations,
            'identified_unsupported_optimizer_cases':[c['case_id'] for c in cases if c['optimizer_topology']=='verified_unsupported_by_current_pipeline'],
            'optimizer_topology_unassessed':sum(c['optimizer_topology']=='not_yet_assessed' for c in cases),
            'inspection_job_count':len(all_jobs),'distinct_ad_window_inspection_jobs':len(job_groups),
            'distinct_asset_window_inspection_jobs':len(asset_job_groups),
            'live_smoke_test':'Live extraction testing pending explicit user authorization and manual API-key configuration.'}
    if sum(counts.values())!=len(cases):raise DataError('Coverage statuses do not reconcile')
    (directory/'coverage.json').write_text(dumps(report)+'\n',encoding='utf-8')
    (directory/'needs_inspection.json').write_text(dumps(list(job_groups.values()))+'\n',encoding='utf-8')
    (directory/'asset_inspection_jobs.json').write_text(dumps(list(asset_job_groups.values()))+'\n',encoding='utf-8')
    lines=['# Phase 3 offline coverage','','No model calls or autonomous extraction-quality claim.','',
           '| Primary status | Cases |','| --- | --- |']
    lines += [f'| {status} | {count} |' for status,count in counts.items()]
    lines += ['',f'Total {len(cases)}. Optimizer topology unassessed {report["optimizer_topology_unassessed"]}.',
              f'Additional case/window inspection needs {len(all_jobs)}; deduplicated ad/window jobs {len(job_groups)}.',
              f'Cases requiring reviewed multiple-batch semantics {len(batch_limitations)}. This is separate from unassessed optimizer cap topology.',
              '',report['live_smoke_test'],'']
    (directory/'coverage.md').write_text('\n'.join(lines),encoding='utf-8')
    return report
