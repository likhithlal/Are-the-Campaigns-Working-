"""Creative CLI orchestration with extraction/observation state kept distinct."""
from fractions import Fraction
from pathlib import Path
from .creative_assets import build_inventory
from .creative_cache import ObservationCache
from .creative_extract import baseline_requests, extract_image, extract_video, contact_sheet
from .creative_observations import CreativeSourceRegistry
from .exact_json import dumps
from .models import DataError


def resource_path(repository):
    return repository.root/'code'/'resources'/'creative_observations.json'


def window_requests(start,end):
    return [Fraction(start),Fraction(3*start+end,4),Fraction(start+end,2),Fraction(start+3*end,4),Fraction(end)-1]


def inventory_creative(repository,report_dir):
    report_dir=Path(report_dir).resolve()
    if repository.dataset==report_dir or repository.dataset in report_dir.parents or repository.root/'code'==report_dir or repository.root/'code' in report_dir.parents:
        raise DataError('Creative derivatives must be outside dataset/ and code/')
    inventory=build_inventory(repository.tables['ads'],repository.dataset)
    report_dir.mkdir(parents=True,exist_ok=True)
    (report_dir/'inventory.json').write_text(dumps(inventory)+'\n',encoding='utf-8')
    return inventory


def inspect_creative(repository,ad_id,report_dir,windows=(),case_id=None):
    inventory=inventory_creative(repository,report_dir)
    records=[a for a in inventory['ads'] if a['ad_id']==ad_id]
    if len(records)!=1:raise DataError(f'Unknown ad {ad_id}')
    ad=records[0]
    cache=ObservationCache(resource_path(repository),inventory)
    assets={a['relative_path']:a for a in inventory['assets']}
    entries=[];artifacts=[];registered=[]
    for card in ad['assets']:
        if card['status']=='unsafe':
            entries.append({**card,'state':'missing_asset','observations':[]});continue
        asset=assets[card['relative_path']]
        if asset['status']=='missing':
            entries.append({**card,'state':'missing_asset','observations':[]});continue
        if asset.get('decode_status')!='decoded':
            entries.append({**card,'state':'failed_extraction','error':asset.get('decode_error'),'observations':[]});continue
        try:
            if asset['metadata']['kind']=='image':
                if windows:raise DataError('Video windows cannot be applied to an image')
                manifests=[extract_image(asset,report_dir)]
            elif windows:
                manifests=[]
                for start,end in windows:
                    # An end-exclusive final request cannot falsely cite a later frame.
                    times=window_requests(start,end)
                    manifests.append(extract_video(asset,report_dir,times,(start,end)))
            else:
                manifests=[extract_video(asset,report_dir,baseline_requests(asset))]
            observed=[]
            for manifest in manifests:
                observed.extend(cache.lookup(asset,manifest['parameters']))
            # Region-specific facts are separately labeled supplements, never a whole-image cache hit.
            supplemental=[o for o in cache.lookup(asset) if o['coverage']['type']=='image_region'] if asset['metadata']['kind']=='image' else []
            registered.extend(observed+supplemental)
            current=[a for m in manifests for a in m['artifacts']];artifacts.extend(current)
            entries.append({'position':card['position'],'asset':asset,'requested_windows_ms':[list(w) for w in windows],
                            'extractions':manifests,'state':'cached_observed' if observed else 'extracted_unobserved',
                            'observations':observed,'supplemental_region_observations':supplemental,'audio_status':'uninspected' if asset['metadata']['kind']=='video' else 'not_applicable'})
        except Exception as error:
            entries.append({'position':card['position'],'asset':asset,'state':'failed_extraction','error':f'{type(error).__name__}: {error}','observations':[]})
    archived_artifacts=[a for event in cache.view_events for a in event.get('artifact_records',[])]
    registry=CreativeSourceRegistry(inventory,registered,archived_artifacts+artifacts)
    for observation in registered:registry.resolve(observation['observation_id'])
    segments=[];audiences=[]
    if case_id is not None:
        request=repository.request(case_id)
        scope_ids={s.scope_id for s in repository.tables['case_scopes'] if s.case_id==case_id}
        deliveries=[d for d in repository.tables['delivery_report'] if d.ad_id==ad_id and d.scope_id in scope_ids and d.delivery_date<=request.as_of]
        ids={d.delivery_id for d in deliveries}
        segments=[s for s in repository.tables['video_segment_metrics'] if s.delivery_id in ids and s.reported_on<=request.as_of]
        audiences=[s for s in repository.tables['case_scopes'] if s.scope_id in {d.scope_id for d in deliveries}]
    return {'ad_id':ad_id,'campaign_id':ad['campaign_id'],'brand':ad['brand'],'ad_source':ad['ad_source'],
            'ad_copy':ad['ad_copy'],'structured_cta':ad['structured_cta'],'ordered_assets':entries,
            'visual_status':'unavailable_empty_media' if not entries else 'inspection_available',
            'visual_limitations':['Only recorded viewing coverage supports observations. Structured CTA is independent of visible button text.',
                                  'Audio is uninspected. Sampled frames do not exhaustively cover transitions or disclaimers.'],
            'requested_case_id':case_id,'audience_scope_evidence':audiences,'video_segment_evidence':segments,
            'engagement_interpretation':'Raw segment operands only; no qualifying-outcome lift is inferred.',
            'registered_observation_ids':[o['observation_id'] for o in registered],
            'creative_sources':{identifier:registry.resolve(identifier) for identifier in sorted(
                {ad_id}|{o['observation_id'] for o in registered}|
                {'asset_'+o['asset_sha256'] for o in registered}|
                {identifier for o in registered for identifier in o['coverage']['artifact_ids']})},
            'stale_observation_ids':cache.stale}


def prepare_viewing_artifacts(inventory,report_dir):
    import textwrap
    image_items=[];video_rows=[];manifests=[]
    for index,asset in enumerate(inventory['assets']):
        if asset.get('decode_status')!='decoded':continue
        if asset['metadata']['kind']=='image':
            manifest=extract_image(asset,report_dir)
            artifact=manifest['artifacts'][0]
            label=asset['sha256'][:10]+' '+asset['relative_path']
            image_items.append({'path':artifact['path'],'label':'\n'.join(textwrap.wrap(label,48)),
                                'asset_relative_path':asset['relative_path'],'asset_sha256':asset['sha256'],
                                'artifact_id':artifact['artifact_id']})
        else:
            manifest=extract_video(asset,report_dir,baseline_requests(asset))
            row=[]
            for artifact in manifest['artifacts']:
                label=asset['sha256'][:10]+' '+asset['relative_path'].split('/')[1]
                label+='\noriginal '+artifact['actual_original_ms']+' ms\n'+asset['relative_path'].split('/')[-1][:35]
                row.append({'path':artifact['path'],'label':label,'asset_relative_path':asset['relative_path'],
                            'asset_sha256':asset['sha256'],'artifact_id':artifact['artifact_id']})
            video_rows.append(row)
        manifests.append({'relative_path':asset['relative_path'],'sha256':asset['sha256'],'manifest':manifest})
    sheets=[]
    for start in range(0,len(image_items),12):
        sheets.append(contact_sheet(image_items[start:start+12],Path(report_dir)/f'images_{start//12:02d}.png',tile=(320,340),columns=3))
    for start in range(0,len(video_rows),4):
        items=[item for row in video_rows[start:start+4] for item in row]
        sheets.append(contact_sheet(items,Path(report_dir)/f'videos_{start//4:02d}.png',tile=(240,290),columns=5))
    result={'manifests':manifests,'contact_sheets':sheets,
            'coverage':'Extraction only. Baseline five samples per video cover opening/quarter/middle/three-quarter/near-end. Actual viewing must be recorded separately.'}
    (Path(report_dir)/'viewing_artifacts.json').write_text(dumps(result)+'\n',encoding='utf-8')
    return result


def prepare_segment_artifacts(repository,inventory,report_dir):
    """Extract every table-referenced interval; this does not assert viewing or apply metrics."""
    ads={a['ad_id']:a for a in inventory['ads']}
    assets={a['relative_path']:a for a in inventory['assets']}
    deliveries={d.delivery_id:d for d in repository.tables['delivery_report']}
    scopes={s.scope_id:s for s in repository.tables['case_scopes']}
    groups={}
    for segment in repository.tables['video_segment_metrics']:
        delivery=deliveries[segment.delivery_id]
        for card in ads[delivery.ad_id]['assets']:
            asset=assets[card['relative_path']]
            if asset.get('metadata',{}).get('kind')!='video':
                raise DataError(f'{segment.segment_report_id}: segment refers to an unavailable/non-video asset')
            key=(asset['sha256'],segment.segment_start_ms,segment.segment_end_ms)
            group=groups.setdefault(key,{'asset':asset,'window_ms':[segment.segment_start_ms,segment.segment_end_ms],'references':[]})
            group['references'].append({'segment_report_id':segment.segment_report_id,'delivery_id':delivery.delivery_id,
                'ad_id':delivery.ad_id,'scope_id':delivery.scope_id,'case_id':scopes[delivery.scope_id].case_id,
                'reported_on':str(segment.reported_on),'asset_relative_path':asset['relative_path']})
    results=[]
    for key,group in sorted(groups.items()):
        start,end=group['window_ms']
        manifest=extract_video(group.pop('asset'),report_dir,window_requests(start,end),(start,end))
        results.append({**group,'manifest':manifest,'viewing_status':'extracted_only; consult observation cache for actually viewed windows'})
    report={'distinct_content_windows':len(results),'source_segment_rows':len(repository.tables['video_segment_metrics']),
            'intervals':results,'publication_policy':'Extraction inventory includes all rows. Case inspection filters delivery date and publication by request as_of.'}
    (Path(report_dir)/'segment_artifacts.json').write_text(dumps(report)+'\n',encoding='utf-8')
    return report


def inspect_cached_creative(repository,ad_id,windows=(),case_id=None):
    """Portable factual cache reads; no optional decoder or derivative generation."""
    from .creative_assets import cached_inventory
    inventory=cached_inventory(repository.tables['ads'],repository.dataset,
        repository.root/'code/resources/creative_asset_inventory.json')
    ads={a['ad_id']:a for a in inventory['ads']}
    if ad_id not in ads:raise DataError('Unknown ad identifier')
    ad=ads[ad_id];assets={a['relative_path']:a for a in inventory['assets']}
    cache=ObservationCache(resource_path(repository),inventory)
    entries=[]
    for card in ad['assets']:
        asset=assets.get(card['relative_path'])
        if asset is None or asset.get('decode_status')!='decoded':
            entries.append({**card,'state':'missing_asset','observations':[]});continue
        observations=cache.lookup(asset)
        if windows:
            observations=[o for o in observations if o['coverage']['type']=='video_targeted_sampled' and
                          o['coverage']['parameters'].get('window_ms') in [list(w) for w in windows]]
        else:observations=[o for o in observations if o['coverage']['type'] in {'image_overview','video_baseline_sampled'}]
        entries.append({'position':card['position'],'asset':asset,'state':'cached_observed' if observations else 'extracted_unobserved',
                        'observations':observations,'requested_windows_ms':[list(w) for w in windows],
                        'supplemental_region_observations':[o for o in cache.lookup(asset) if o['coverage']['type']=='image_region'],
                        'audio_status':'uninspected' if asset['metadata']['kind']=='video' else 'not_applicable',
                        'limitations':['Cached M3 observations only; no media decoding or new viewing performed.']})
    segments=[];audiences=[]
    if case_id is not None:
        request=repository.request(case_id)
        scope_ids={s.scope_id for s in repository.tables['case_scopes'] if s.case_id==case_id}
        deliveries=[d for d in repository.tables['delivery_report'] if d.scope_id in scope_ids and d.ad_id==ad_id and d.delivery_date<=request.as_of]
        delivery_ids={d.delivery_id for d in deliveries}
        segments=[s for s in repository.tables['video_segment_metrics'] if s.delivery_id in delivery_ids and s.reported_on<=request.as_of]
        audiences=[s for s in repository.tables['case_scopes'] if s.scope_id in {d.scope_id for d in deliveries}]
    registered=[o for entry in entries for o in entry['observations']+entry.get('supplemental_region_observations',[])]
    registry=CreativeSourceRegistry(inventory,registered,[a for event in cache.view_events for a in event.get('artifact_records',[])])
    return {'ad_id':ad_id,'campaign_id':ad['campaign_id'],'brand':ad['brand'],'ad_source':ad['ad_source'],
            'ad_copy':ad['ad_copy'],'structured_cta':ad['structured_cta'],'ordered_assets':entries,
            'visual_status':'unavailable_empty_media' if not entries else 'cached_inspection_available',
            'requested_case_id':case_id,'cache_read_only':True,
            'audience_scope_evidence':audiences,'video_segment_evidence':segments,
            'registered_observation_ids':[o['observation_id'] for o in registered],
            'creative_sources':{identifier:registry.resolve(identifier) for identifier in sorted(
                {ad_id}|{o['observation_id'] for o in registered}|{'asset_'+o['asset_sha256'] for o in registered}|
                {i for o in registered for i in o['coverage']['artifact_ids']})}}
