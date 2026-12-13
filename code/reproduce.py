"""Rebuild the scored CSV from live-origin ledgers and fresh kickoff evidence."""
from pathlib import Path
from campaign_agent.batch import scored_ids, publish_checked
from campaign_agent.checkpoint_io import read,file_hash
from campaign_agent.loaders import Repository
from campaign_agent.models import DataError
from campaign_agent.output_rows import assemble
from campaign_agent.row_validation import row_context
from campaign_agent.placement_review import verify_placements
from campaign_agent.synthesis import synthesis_material
from campaign_agent.source_packs import SourcePackBuilder


def main():
    root=Path(__file__).resolve().parent.parent
    repo=Repository(root)
    builder=SourcePackBuilder(repo)
    repo._source_pack_builder=builder
    folder=root/'work/final_run'
    manifest=read(folder/'manifest.json')
    schema=synthesis_material(root)[1]
    ids=scored_ids(repo)
    if ids!=manifest['scored_ids'] or manifest['mode']!='live':raise DataError('Scored input mismatch')
    rows=[]
    for cid in ids:
        state=manifest['cases'][cid]
        case=folder/'cases'/cid
        if state['status']!='passed':raise DataError('Unverified checkpoint '+cid)
        for stage in ('extraction','synthesis'):
            meta=state['stages'][stage]
            if meta['origin_mode']!='live' or file_hash(case/(stage+'.json'))!=meta['digest']:
                raise DataError('Invalid live checkpoint '+cid)
        q=repo.request(cid,'marketing_requests.csv')
        plan,pack,catalog=row_context(repo,q,case/'extraction.json',builder=builder)
        verify_placements(plan,pack)
        rows.append(assemble(q,plan,catalog,read(case/'synthesis.json'),schema))
    publish_checked(root/'output.csv',ids,rows)
    print('Reconstructed',len(rows),'scored rows.')


if __name__=='__main__':main()
