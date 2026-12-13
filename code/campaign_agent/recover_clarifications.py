"""Offline replay of the single registered clarification and source rebinding."""
from .clarification import quoted_answer
from .checkpoint_io import read
from .semantic_extraction import process_response,repair_request,construct
from .source_packs import content_hash
from .loaders import Repository
from .providers.openai_responses import parse_response
from .models import DataError
from .recover_saved import main
from .signed_terms import replay_bindings


def recover(only=None):
    repo=Repository()
    folder=repo.root/'work/final_run'
    manifest=read(folder/'manifest.json')
    def clarify(pack,report,retained,origin):
        cid=pack['case_id']
        traces=list((folder/'clarifications').glob(cid+'.*.json'))
        if len(traces)==1:
            path=traces[0]
            trace=read(path)
            if trace['pack_hash']!=pack['pack_hash'] or trace['accounting']['accounting_status']!='reported':
                raise DataError('Unverified clarification origin')
            request=trace['request']
            records={s['source_id']:s['fields'] for s in pack['sources']}
            try:
                wire=quoted_answer(parse_response(trace['raw_response']),request['text']['format']['schema'],records)
            except (ValueError,AttributeError,KeyError):
                report['issues'].append({'reason':'Clarification lacks verified source-field citation'})
                return None,report
            origin=dict(origin,clarification_trace=str(path.relative_to(repo.root)),
                        clarification_digest=content_hash(request),clarification_request_id=trace['raw_response']['id'])
            missing=repair_request(report,retained)['missing']
            doc,check,combined=process_response(wire,pack,repo.root,origin,retained,list(missing))
            if doc:return doc,check
            if 'Explicit placement decision' in str(check['issues']) or 'Blanket approval' in str(check['issues']):
                verified,review,_=process_response(wire,pack,repo.root,dict(origin,served_review=True),retained,list(missing))
                if verified:return verified,review
            if check.get('schema_valid'):report,retained=check,combined
        from .optional_review import review_optional
        doc,check=review_optional(repo,pack,report,retained,origin)
        if doc:return doc,check
        doc,check=replay_bindings(repo,pack,report,retained,origin)
        if not doc and not check['issues']:
            check['issues']=[{'reason':'Missing required binding','task':k} for k in check['missing_required_bindings']]
        return doc,check
    selected={c for c,v in manifest['cases'].items() if v['status']=='blocked'
              and v.get('failed_stage') in ('extraction','planning','row_validation','context_build')}
    main(clarify=clarify,selected=selected if only is None else selected.intersection(only))


if __name__=='__main__':recover()
