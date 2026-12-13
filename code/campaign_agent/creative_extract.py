"""Reproducible upright images and PTS-based original-video frame extraction."""
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import json
from .creative_assets import decoders, file_hash
from .models import DataError

EXTRACTION_VERSION='creative-extract-v1'


def extraction_key(asset,parameters):
    payload={'sha256':asset['sha256'],'version':EXTRACTION_VERSION,
             'decoder':asset['metadata']['decoder'],'decoder_libraries':asset['metadata'].get('ffmpeg_libraries'),
             'parameters':parameters}
    return sha256(json.dumps(payload,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def verify_asset(asset):
    path=Path(asset['canonical_path'])
    if not path.is_file() or file_hash(path)!=asset['sha256']:
        raise DataError('Missing or changed source asset; rebuild inventory')
    return path


def checked_output(asset,report_dir):
    root=Path(report_dir).resolve()
    source=Path(asset['canonical_path']).resolve()
    dataset=Path(asset['dataset_root']).resolve()
    code_root=dataset.parent/'code'
    if root==source or root in source.parents or root==dataset or dataset in root.parents or root==code_root or code_root in root.parents:
        raise DataError('Viewing derivatives must be outside code/ and source media roots')
    return root


def cache_manifest(directory):
    path=directory/'manifest.json'
    if not path.is_file():return None
    record=json.loads(path.read_text())
    for artifact in record['artifacts']:
        file=directory/artifact['file']
        if not file.is_file() or file_hash(file)!=artifact['sha256']:
            return None
    return record


def write_manifest(directory,record):
    directory.mkdir(parents=True,exist_ok=True)
    (directory/'manifest.json').write_text(json.dumps(record,ensure_ascii=False,sort_keys=True,indent=2)+'\n',encoding='utf-8')
    return record


def crop_bounds(width,height,bbox=None,top_fraction=None):
    if bbox is not None and top_fraction is not None:
        raise DataError('Specify one crop representation')
    if top_fraction is not None:
        fraction=Fraction(str(top_fraction))
        if not 0<fraction<=1:raise DataError('Top fraction must be in (0,1]')
        bbox=(0,0,width,(height*fraction.numerator)//fraction.denominator)
    if bbox is None:bbox=(0,0,width,height)
    if len(bbox)!=4 or any(type(v) is not int for v in bbox):
        raise DataError('Crop uses four integer pixel-edge coordinates')
    left,top,right,bottom=bbox
    if not 0<=left<right<=width or not 0<=top<bottom<=height:
        raise DataError('Crop outside displayed image bounds')
    return list(bbox)


def extract_image(asset,report_dir,bbox=None,top_fraction=None):
    source=verify_asset(asset)
    if asset['metadata']['kind']!='image':raise DataError('Image extraction requires image media')
    Image,ImageOps,_,_,_=decoders()
    metadata=asset['metadata']
    bounds=crop_bounds(metadata['display_width'],metadata['display_height'],bbox,top_fraction)
    parameters={'kind':'image','displayed_bbox':bounds,'orientation':'exif_transpose',
                'coordinate_basis':'upright displayed pixel edges; right/bottom exclusive',
                'rounding':'floor retained height for a top fraction'}
    key=extraction_key(asset,parameters)
    directory=checked_output(asset,report_dir)/'derived'/asset['sha256'][:16]/key
    cached=cache_manifest(directory)
    if cached:return cached
    directory.mkdir(parents=True,exist_ok=True)
    with Image.open(source) as image:
        display=ImageOps.exif_transpose(image).convert('RGB')
        result=display.crop(tuple(bounds))
        file=directory/'image.png';result.save(file)
    artifact={'artifact_id':'image_'+key,'file':'image.png','sha256':file_hash(file),
              'path':str(file.resolve()),'width':result.width,'height':result.height,
              'displayed_bbox':bounds,'stored_to_display_matrix':metadata['stored_to_display_matrix']}
    return write_manifest(directory,{'extraction_key':key,'version':EXTRACTION_VERSION,'asset_sha256':asset['sha256'],
                                     'parameters':parameters,'artifacts':[artifact]})


def extract_video(asset,report_dir,requested_ms,window_ms=None):
    source=verify_asset(asset)
    if asset['metadata']['kind']!='video':raise DataError('Video extraction requires video media')
    requested=sorted(set(Fraction(str(t)) for t in requested_ms))
    if not requested or any(t<0 for t in requested):raise DataError('Nonnegative requested original timestamps required')
    if window_ms is not None:
        if len(window_ms)!=2 or not 0<=window_ms[0]<window_ms[1]:raise DataError('Invalid original-video window')
        if any(not window_ms[0]<=t<window_ms[1] for t in requested):raise DataError('Requested sample outside half-open window')
    parameters={'kind':'video','requested_ms':[str(t) for t in requested],
                'window_ms':list(window_ms) if window_ms else None,'timestamp_basis':'original video start',
                'selection':'first decoded frame at/after request within window; otherwise last available frame within window',
                'rotation_degrees':asset['metadata']['rotation_degrees']}
    key=extraction_key(asset,parameters)
    directory=checked_output(asset,report_dir)/'derived'/asset['sha256'][:16]/key
    cached=cache_manifest(directory)
    if cached:return cached
    directory.mkdir(parents=True,exist_ok=True)
    _,_,_,_,av=decoders()
    selected={};last=None
    with av.open(str(source)) as container:
        for frame in container.decode(video=0):
            if frame.pts is None:raise DataError('Decoded video frame has no original PTS')
            absolute=Fraction(frame.pts)*frame.time_base
            origin=Fraction(asset['metadata']['origin_pts'])*Fraction(asset['metadata']['time_base'])
            original_ms=(absolute-origin)*1000
            if window_ms and not window_ms[0]<=original_ms<window_ms[1]:
                continue
            last=(frame.to_image(),frame.pts,str(frame.time_base),original_ms)
            for index,target in enumerate(requested):
                if index not in selected and original_ms>=target:
                    selected[index]=last
            if len(selected)==len(requested):break
    if last is None:raise DataError('No decoded frame falls in the requested original window')
    artifacts=[]
    for index,target in enumerate(requested):
        image,pts,timebase,actual=selected.get(index,last)
        rotation=asset['metadata']['rotation_degrees']
        if rotation:image=image.rotate(rotation,expand=True)
        filename=f'frame_{index:02d}_pts_{pts}.png';path=directory/filename;image.save(path)
        artifacts.append({'artifact_id':f'frame_{key}_{index:02d}','file':filename,'path':str(path.resolve()),
                          'sha256':file_hash(path),'width':image.width,'height':image.height,
                          'requested_ms':str(target),'actual_original_ms':str(actual),
                          'original_ms_numerator':actual.numerator,'original_ms_denominator':actual.denominator,
                          'original_pts':pts,'time_base':timebase,'origin_pts':asset['metadata']['origin_pts'],
                          'selection_fallback':index not in selected,'rotation_degrees':rotation})
    return write_manifest(directory,{'extraction_key':key,'version':EXTRACTION_VERSION,'asset_sha256':asset['sha256'],
                                     'parameters':parameters,'artifacts':artifacts,'audio_status':'uninspected'})


def baseline_requests(asset):
    duration=Fraction(asset['metadata']['duration_ms_numerator'],asset['metadata']['duration_ms_denominator'])
    return [0,duration/4,duration/2,3*duration/4,max(Fraction(0),duration-150)]


def contact_sheet(items,output,tile=(240,240),columns=4):
    """Items contain an artifact file and a literal identity/timestamp label."""
    Image,_,Draw,_,_=decoders()
    rows=(len(items)+columns-1)//columns
    sheet=Image.new('RGB',(tile[0]*columns,tile[1]*rows),'#eeeeee')
    draw=Draw.Draw(sheet)
    for index,item in enumerate(items):
        with Image.open(item['path']) as image:
            preview=image.convert('RGB');preview.thumbnail((tile[0]-8,tile[1]-48))
            x,y=(index%columns)*tile[0],(index//columns)*tile[1]
            sheet.paste(preview,(x+4,y+4))
            for line,text in enumerate(item['label'].splitlines()[:3]):
                draw.text((x+4,y+tile[1]-43+line*13),text,fill='black')
    output=Path(output);output.parent.mkdir(parents=True,exist_ok=True);sheet.save(output)
    return {'path':str(output.resolve()),'sha256':file_hash(output),'items':items,'columns':columns,'tile_pixels':list(tile)}
