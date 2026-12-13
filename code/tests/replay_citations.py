"""Read-only inspection of archived live failures, plus independent authored V4 examples."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
from campaign_agent.batch import read,save,file_hash
from campaign_agent.config import load_config
from campaign_agent.citation_registry import registry,inventory,diagnose_legacy
from campaign_agent.extraction_review import process_response,repair_request
from campaign_agent.ledger_validation import strict_loads
from campaign_agent.preflight_wire import response_schema,encode_response,render
from campaign_agent.stage_policy import activate,EXTRACTION
from campaign_agent.source_packs import SourcePackBuilder,content_hash
from campaign_agent.loaders import Repository
from jsonschema import Draft202012Validator


def replay():
    repo=Repository()
    base=repo.root/'work/phase3'
    dest=base/'citations'
    before=read(dest/'before.json')
    assert all(file_hash(repo.root/p)==digest for p,digest in before.items())
    config=activate(load_config(repo.root,repo.root/'.env.example',environ={}))
    pack=read(base/'live/cases/case_01/sources.json')
    assert pack==SourcePackBuilder(repo).build(repo.request(pack['case_id']))
    schema=response_schema(repo.root,pack)
    save(dest/'registered_schema.json',schema)
    save(dest/'registry.json',{k:{'source_id':sid,'field':field} for k,(sid,field) in registry(pack).items()})
    save(dest/'inventory.json',inventory(pack))
    save(dest/'registered_request.json',render(config,repo.root,EXTRACTION,pack))
    paths=sorted((base/'live/traces').rglob('*.live.*.json'))
    assert len(paths)==2
    for p in paths:
        trace=read(p)
        attempt=trace['attempt']
        original=read(dest/f'original_request_{attempt}.json')
        assert trace['reservation']['payload_digest']==content_hash(original)
        raw=strict_loads(next(m for m in trace['raw_response']['output'] if m['type']=='message')['content'][0]['text'])
        assert not Draft202012Validator(schema).is_valid(raw)
        diagnostic=diagnose_legacy(raw,pack)
        missing_pairs=[i for i in diagnostic['issues'] if i['path'].startswith('$.citations')]
        diagnostic.update(original_request_digest_verified=True,registered_schema_rejected=True,
                          original_error=trace['validation']['issues'],citation_count=len(raw['citations']),
                          failed_field_or_quote_count=len(missing_pairs))
        save(dest/f'failure_{attempt}.json',diagnostic)
        print('Archived attempt',attempt,'rejected;',len(missing_pairs),'bad fields or quotes;',diagnostic['missing_required_bindings'])
    pack=SourcePackBuilder(repo).build(repo.request('case_164'))
    raw=read(repo.root/'code/tests/fixtures/m4a/case_164.response.json')
    wire=encode_response(raw,pack)
    wire['entries'][0]['applies_to']['scope_id']='wrong_scope'
    doc,report,retain=process_response(wire,pack,repo.root,{'mode':'replay'})
    assert doc is None and retain==raw['entries'][1:]
    feedback=repair_request(report,retain)
    patch_wire=encode_response({**raw,'entries':raw['entries'][:1]},pack)
    doc,validation,_=process_response(patch_wire,pack,repo.root,{'mode':'replay'},retain)
    assert validation['status']=='valid' and doc['raw_extraction']['entries'][:-1]==retain
    save(dest/'synthetic_repair.json',{'mode':'authored offline case_164 simulation','feedback':feedback,
         'patched_entries':len(patch_wire['entries']),'validation':validation,'retained_entries':len(retain)})
    print('Synthetic repair preserved',len(retain),'entries; complete validation',validation['status'])


if __name__=='__main__':
    with patch('socket.socket.connect',side_effect=AssertionError('offline')) as sock,patch('socket.create_connection',side_effect=AssertionError('offline')) as net:
        replay()
        assert sock.call_count+net.call_count==0
