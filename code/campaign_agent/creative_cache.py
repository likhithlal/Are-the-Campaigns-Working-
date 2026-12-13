"""Portable factual observation cache keyed by content, parameters and provenance."""
from hashlib import sha256
from pathlib import Path
import json
from .creative_observations import OBSERVATION_SCHEMA, INSPECTION_VERSION, validate_observation
from .models import DataError
from .creative_extract import extraction_key


def cache_key(asset_sha256,parameters,provenance):
    payload={'asset_sha256':asset_sha256,'schema':OBSERVATION_SCHEMA,'inspection_version':INSPECTION_VERSION,
             'parameters':parameters,'viewing_provenance':provenance}
    return sha256(json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


class ObservationCache:
    def __init__(self,path,inventory):
        self.path=Path(path)
        self.inventory=inventory
        self.observations=[];self.view_events=[];self.stale=[]
        if not self.path.is_file():return
        document=json.loads(self.path.read_text(encoding='utf-8'))
        if document['schema_version']!=OBSERVATION_SCHEMA or document['inspection_version']!=INSPECTION_VERSION:
            self.stale=['schema/inspection version mismatch'];return
        self.view_events=document['view_events']
        for record in document['observations']:
            matches=[a for a in inventory['assets'] if a.get('sha256')==record['asset_sha256'] and a['relative_path']==record['relative_path']]
            if not matches:
                self.stale.append(record['observation_id']);continue
            expected=cache_key(record['asset_sha256'],record['coverage']['parameters'],record['provenance'])
            if record['cache_key']!=expected:
                self.stale.append(record['observation_id']);continue
            if record['coverage'].get('extraction_key')!=extraction_key(matches[0],record['coverage']['parameters']):
                self.stale.append(record['observation_id']);continue
            validate_observation(record,inventory,self.view_events)
            self.observations.append(record)

    def lookup(self,asset,parameters=None):
        return [o for o in self.observations if o['asset_sha256']==asset.get('sha256') and
                (parameters is None or o['coverage']['parameters']==parameters)]
