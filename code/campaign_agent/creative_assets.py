"""Catalog-derived, contained asset inventory. Decoder dependencies are optional."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path, PurePosixPath
from fractions import Fraction
from .models import DataError

INVENTORY_VERSION = 'creative-inventory-v1'


def decoders():
    try:
        from PIL import Image, ImageOps, ImageDraw
        import PIL
        import av
    except ImportError as error:
        raise DataError('Media regeneration requires optional dependencies from code/requirements-media.txt; cached-source commands do not require decoders.') from error
    return Image, ImageOps, ImageDraw, PIL, av


def file_hash(path):
    digest = sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def gallery_paths(value):
    return tuple(part.strip() for part in value.splitlines() if part.strip())


def contained_asset(dataset, media_root, reference):
    dataset, media_root = Path(dataset).resolve(), Path(media_root).resolve()
    logical = PurePosixPath(reference)
    if logical.is_absolute() or '..' in logical.parts or '\\' in reference or '://' in reference or '\x00' in reference:
        raise DataError(f'Unsafe local media reference {reference!r}')
    resolved = (dataset / reference).resolve()
    if dataset not in resolved.parents or media_root not in resolved.parents:
        raise DataError(f'Media reference escapes configured roots {reference!r}')
    return resolved


def orientation_matrix(value, width, height):
    return {
        1:[1,0,0,0,1,0],2:[-1,0,width,0,1,0],3:[-1,0,width,0,-1,height],
        4:[1,0,0,0,-1,height],5:[0,1,0,1,0,0],6:[0,-1,height,1,0,0],
        7:[0,-1,height,-1,0,width],8:[0,1,0,-1,0,width],
    }.get(value)


def media_metadata(path):
    Image, ImageOps, _, PIL, av = decoders()
    with Path(path).open('rb') as stream:
        signature = stream.read(16)
    if signature.startswith(b'\xff\xd8\xff') or signature.startswith(b'\x89PNG\r\n\x1a\n'):
        with Image.open(path) as image:
            image.load()
            orientation = image.getexif().get(274,1)
            if orientation_matrix(orientation,image.width,image.height) is None:
                raise DataError(f'Unsupported EXIF orientation {orientation}')
            displayed = ImageOps.exif_transpose(image)
            return {'kind':'image','media_type':Image.MIME.get(image.format),'image_format':image.format,
                    'stored_width':image.width,'stored_height':image.height,
                    'display_width':displayed.width,'display_height':displayed.height,
                    'exif_orientation':orientation,'stored_to_display_matrix':orientation_matrix(orientation,image.width,image.height),
                    'orientation_operation':'Pillow.ImageOps.exif_transpose','decoder':'Pillow '+PIL.__version__}
    with av.open(str(path)) as container:
        video = list(container.streams.video)
        if len(video) != 1:
            raise DataError(f'Expected one video stream, found {len(video)}')
        stream = video[0]
        first = next(container.decode(video=0),None)
        if first is None or first.pts is None:
            raise DataError('Video has no timestamped decoded frame')
        duration = Fraction(stream.duration)*stream.time_base if stream.duration is not None else Fraction(container.duration,av.time_base)
        streams = []
        for item in container.streams:
            streams.append({'index':item.index,'type':item.type,'codec':item.codec_context.name,
                            'time_base':str(item.time_base),'start_time':item.start_time,'duration':item.duration,
                            'metadata':dict(item.metadata)})
        rotation = int(round(getattr(first,'rotation',0))) % 360
        if rotation not in (0,90,180,270):
            raise DataError(f'Unsupported video rotation {rotation}')
        width,height = stream.codec_context.width,stream.codec_context.height
        display_width,display_height = (height,width) if rotation in (90,270) else (width,height)
        return {'kind':'video','media_type':'video/mp4' if 'mp4' in container.format.name else container.format.name,
                'stored_width':width,'stored_height':height,'display_width':display_width,'display_height':display_height,
                'duration_ms_numerator':duration.numerator*1000,'duration_ms_denominator':duration.denominator,
                'time_base':str(stream.time_base),'origin_pts':first.pts,'stream_start_time':stream.start_time,
                'rotation_degrees':rotation,'rotation_operation':'Pillow rotate counterclockwise display rotation',
                'streams':streams,'audio_status':'uninspected','has_audio':bool(container.streams.audio),
                'decoder':'PyAV '+av.__version__,'ffmpeg_libraries':{k:list(v) for k,v in av.library_versions.items()}}


def build_inventory(ads, dataset, media_root=None, metadata_provider=None):
    dataset = Path(dataset).resolve()
    media_root = Path(media_root or dataset/'media').resolve()
    if dataset not in media_root.parents:
        raise DataError('Media root must be contained in dataset')
    mapping, ad_records = defaultdict(list), []
    missing, unsafe = [], []
    for ad in sorted(ads,key=lambda a:a.ad_id):
        cards = []
        for position,reference in enumerate(gallery_paths(ad.media_path),1):
            card={'position':position,'relative_path':reference}
            try:
                path=contained_asset(dataset,media_root,reference)
                card['canonical_path']=str(path)
                card['status']='present' if path.is_file() else 'missing'
                mapping[reference].append({'ad_id':ad.ad_id,'card_position':position})
                if not path.is_file():missing.append({'ad_id':ad.ad_id,**card})
            except DataError as error:
                card.update(status='unsafe',reason=str(error));unsafe.append({'ad_id':ad.ad_id,**card})
            cards.append(card)
        ad_records.append({'ad_id':ad.ad_id,'campaign_id':ad.campaign_id,'brand':ad.brand,'ad_source':ad.ad_source,
                           'ad_copy':ad.ad_copy,'structured_cta':ad.cta,'raw_media_path':ad.media_path,
                           'media_status':'empty' if not cards else 'referenced','assets':cards})
    assets=[]
    for reference,refs in sorted(mapping.items()):
        path=contained_asset(dataset,media_root,reference)
        record={'relative_path':reference,'canonical_path':str(path),'dataset_root':str(dataset),'references':refs,'status':'missing'}
        if path.is_file():
            record.update(sha256=file_hash(path),bytes=path.stat().st_size,status='present')
            record['asset_id']='asset_'+record['sha256']
            try:
                record['metadata']=(metadata_provider or media_metadata)(path)
                record['decode_status']='decoded'
            except Exception as error:
                record.update(decode_status='failed',decode_error=f'{type(error).__name__}: {error}')
        assets.append(record)
    actual={str(p.relative_to(dataset)) for p in media_root.rglob('*') if p.is_file()}
    groups=defaultdict(list)
    for asset in assets:
        if 'sha256' in asset:groups[asset['sha256']].append(asset['relative_path'])
    return {'schema_version':INVENTORY_VERSION,'dataset':str(dataset),'media_root':str(media_root),
            'ads':ad_records,'assets':assets,'missing_references':missing,'unsafe_references':unsafe,
            'unreferenced_files':sorted(actual-set(mapping)),
            'duplicate_content':{h:paths for h,paths in sorted(groups.items()) if len(paths)>1},
            'counts':{'ads':len(ad_records),'referenced_files':len(assets),
                      'images':sum(a.get('metadata',{}).get('kind')=='image' for a in assets),
                      'videos':sum(a.get('metadata',{}).get('kind')=='video' for a in assets),
                      'empty_media_ads':sum(a['media_status']=='empty' for a in ad_records),
                      'gallery_ads':sum(len(a['assets'])>1 for a in ad_records),
                      'unique_content_hashes':len(groups),
                      'decode_failures':sum(a.get('decode_status')=='failed' for a in assets)}}


def cached_inventory(ads,dataset,resource):
    """Verify current bytes against portable M3 probe metadata without importing decoders."""
    import json
    dataset=Path(dataset).resolve()
    document=json.loads(Path(resource).read_text(encoding='utf-8'))
    if document.get('version')!='creative-asset-metadata-v1':
        raise DataError('Unsupported cached media metadata; regenerate the portable metadata resource')
    entries={a['relative_path']:a for a in document['assets']}
    def metadata(path):
        relative=str(Path(path).relative_to(dataset))
        record=entries.get(relative)
        if record is None or file_hash(path)!=record['sha256']:
            raise DataError('Asset changed or absent from portable metadata; install optional media dependencies and regenerate')
        return record['metadata']
    result=build_inventory(ads,dataset,metadata_provider=metadata)
    result['metadata_origin']='cached M3 probe, current source hashes verified; no media decoding performed'
    return result
