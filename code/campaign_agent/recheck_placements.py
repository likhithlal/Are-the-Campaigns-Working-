"""Revalidate live checkpoints and retain rejected versions before reopening."""
from shutil import copytree
from .batch import HEADER,locked,read,file_hash,save,validate_row
from .loaders import Repository
from .config import load_config


def recheck():
    repo=Repository()
    base=load_config(repo.root,environ={}).run_dir
    with locked(base):
        manifest=read(base/'manifest.json')
        results={}
        for cid,state in manifest['cases'].items():
            if state['status'] not in ('passed','conditional'):continue
            case=base/'cases'/cid
            if not all(file_hash(case/(k+'.json'))==i['digest'] for k,i in state['stages'].items()):
                raise ValueError('Corrupt checkpoint '+cid)
            row=read(case/'row.json')['row']
            auth=repo.root/'work/phase3/capacity_authority.json' if state.get('authority_hash') else None
            verdict=validate_row({k:row[k] for k in HEADER},repo,repo.request(cid),case/'extraction.json',
                                 read(case/'synthesis.json'),auth)
            digest=state['stages']['row']['digest']
            results[cid]=dict(status=verdict['status'],violations=verdict['violations'],digest=digest)
            if verdict['status']==state['status']:continue
            previous=base/'prior_checkpoints'/cid/digest
            if not previous.exists():
                copytree(case,previous)
                save(previous/'case_state.json',state)
            reason='Revalidation failed: '+str(verdict['violations'])
            from .evidence_construction import construct
            from .placement_review import restriction
            pack=read(case/'sources.json')
            evidence=construct(pack)
            gates=[k for k in evidence['inventory']['deliveries'] if restriction(pack,evidence,k)]
            if gates:
                reason+='; verify approval against served observations for '+', '.join(gates)
                state['stages']={'sources':state['stages']['sources']}
            state.update(status='blocked',failed_stage='extraction' if gates else 'row_validation',
                         reason=reason,prior_checkpoint=str(previous.relative_to(base)))
            state.pop('decision_status',None)
            print(cid,reason,flush=True)
        save(base/'manifest.json',manifest)
        save(base/'placement_revalidation.json',results)
        print('Revalidated',len(results),'rows',flush=True)
    from .recover_saved import main
    main(selected=set())


if __name__=='__main__':recheck()
