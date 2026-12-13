"""Factual viewing records and resolvable media citations, separate from approval."""
from hashlib import sha256
from pathlib import Path
import json
from .creative_assets import file_hash
from .models import DataError

OBSERVATION_SCHEMA='creative-observation-v1'
INSPECTION_VERSION='codex-local-view-v1'
ALLOWED_STATUS={'observed','uncertain','unavailable','uninspected'}


def observation_id(record):
    payload={k:v for k,v in record.items() if k!='observation_id'}
    return 'observation_'+sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def validate_observation(record,inventory,view_events):
    allowed={'observation_id','asset_sha256','relative_path','referencing_ad_ids','category','content',
             'literal_text','visible_text_language','status','limitations','coverage','region',
             'provenance','cache_key'}
    if set(record)-allowed:raise DataError('Unknown observation fields, including case approval, are forbidden')
    if record['status'] not in ALLOWED_STATUS:raise DataError('Unknown creative observation status')
    if record['category'] not in {'composition','visible_text','visible_text_language'}:
        raise DataError('Observations must describe literal visible content')
    matches=[a for a in inventory['assets'] if a.get('sha256')==record['asset_sha256'] and a['relative_path']==record['relative_path']]
    if not matches:raise DataError('Observation asset path/hash is absent from current inventory')
    asset=matches[0]
    ads={r['ad_id'] for a in inventory['assets'] if a.get('sha256')==asset['sha256'] for r in a['references']}
    if not set(record['referencing_ad_ids'])<=ads:raise DataError('Observation references unrelated ads')
    if record['observation_id']!=observation_id(record):raise DataError('Observation identity/content mismatch')
    provenance=record['provenance']
    if provenance['method']!='functions.view_image' or provenance['inspection_version']!=INSPECTION_VERSION:
        raise DataError('Unsupported or stale viewing provenance')
    coverage=record['coverage']
    event_map={e['view_event_id']:e for e in view_events}
    viewed_artifacts=set()
    viewed_records={}
    for identifier in provenance['view_event_ids']:
        if identifier not in event_map:raise DataError('Observation cites an unregistered viewing operation')
        viewed_artifacts.update(event_map[identifier]['artifact_ids'])
        viewed_records.update({a['artifact_id']:a for a in event_map[identifier].get('artifact_records',[])})
    if record['status'] in {'observed','uncertain'}:
        if not coverage['artifact_ids'] or not set(coverage['artifact_ids'])<=viewed_artifacts:
            raise DataError('Observed content lacks actual recorded viewing coverage')
        if asset['metadata']['kind']=='image':
            bounds=coverage['parameters'].get('displayed_bbox')
            if any(viewed_records.get(i,{}).get('displayed_bbox')!=bounds for i in coverage['artifact_ids']):
                raise DataError('Image transform differs from the actually viewed artifact')
    if asset['metadata']['kind']=='video':
        if not coverage.get('frames'):raise DataError('Video observation needs original-time frame references')
        for frame in coverage['frames']:
            if frame['artifact_id'] not in coverage['artifact_ids']:
                raise DataError('Frame is not part of the viewed artifact coverage')
            if 'original_pts' not in frame or 'actual_original_ms' not in frame:
                raise DataError('Video reference lacks original timestamp provenance')
            source=viewed_records.get(frame['artifact_id'])
            if source is None or any(frame.get(k)!=source.get(k) for k in
                                      ('original_pts','actual_original_ms','time_base','origin_pts','sha256')):
                raise DataError('Video timestamp or frame hash differs from viewed artifact')
    region=record['region']
    if region is not None:
        x1,y1,x2,y2=region['bbox']
        width,height=asset['metadata']['display_width'],asset['metadata']['display_height']
        if region['coordinate_space']!='upright_displayed_pixels' or not 0<=x1<x2<=width or not 0<=y1<y2<=height:
            raise DataError('Observation region outside original displayed coordinates')
        if asset['metadata']['kind']=='image':
            a,b,c,d=coverage['parameters']['displayed_bbox']
            if not a<=x1<x2<=c or not b<=y1<y2<=d:
                raise DataError('Observation region is outside the viewed crop')
    if not record['limitations']:raise DataError('Coverage limitations must be explicit')
    return record


class CreativeSourceRegistry:
    def __init__(self,inventory,observations,artifacts):
        self.records={}
        for ad in inventory['ads']:self.records[ad['ad_id']]={'kind':'ad','record':ad}
        for asset in inventory['assets']:
            if 'asset_id' in asset:
                self.records.setdefault(asset['asset_id'],{'kind':'asset','records':[]})['records'].append(asset)
        by_hash={a['sha256']:a for a in inventory['assets'] if 'sha256' in a}
        for observation in observations:
            if observation['asset_sha256'] not in by_hash:raise DataError('Observation source asset is missing')
            self.records[observation['observation_id']]={'kind':'observation','record':observation}
        for artifact in artifacts:self.records[artifact['artifact_id']]={'kind':'viewing_artifact','record':artifact}
        for observation in observations:
            for identifier in observation['referencing_ad_ids']:
                if identifier not in self.records:raise DataError('Observation references an unregistered ad')
            for identifier in observation['coverage']['artifact_ids']:
                if identifier not in self.records:raise DataError('Observation references an unregistered artifact')

    def resolve(self,source_id):
        if source_id not in self.records:raise DataError(f'Unknown creative source ID {source_id}')
        return self.records[source_id]

    def text_sources(self):
        result={}
        for identifier,value in self.records.items():
            if value['kind']=='observation':
                record=value['record']
                for field in ('content','literal_text'):
                    if record[field] is not None:
                        result[('code/resources/creative_observations.json',identifier,field)]=record[field]
        return result
