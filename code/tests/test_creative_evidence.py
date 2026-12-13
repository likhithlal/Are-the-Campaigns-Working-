"""Generated local fixtures and real-source coverage checks; no provider calls."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from copy import deepcopy
from fractions import Fraction
from types import SimpleNamespace
import json
import tempfile
import unittest
from campaign_agent.creative_assets import build_inventory,contained_asset,decoders,gallery_paths,media_metadata,file_hash
from campaign_agent.creative_extract import extract_image,extract_video,crop_bounds,baseline_requests
from campaign_agent.creative_observations import validate_observation,observation_id,CreativeSourceRegistry,OBSERVATION_SCHEMA,INSPECTION_VERSION
from campaign_agent.creative_cache import ObservationCache,cache_key
from campaign_agent.creative_inspection import inspect_creative
from campaign_agent.loaders import Repository
from campaign_agent.models import DataError


class CreativeFixtureTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.dataset=self.root/'dataset';self.media=self.dataset/'media'
        self.media.mkdir(parents=True);self.work=self.root/'work'
        self.Image,_,_,_,self.av=decoders()
        self.path=self.media/'picture.jpg';self.Image.new('RGB',(64,48),'red').save(self.path)

    def ad(self,identifier='fixture_ad',path='media/picture.jpg',cta='Structured CTA',copy='Separate copy'):
        return SimpleNamespace(ad_id=identifier,campaign_id='fixture_campaign',brand='fixture_brand',ad_source='campaign',media_path=path,ad_copy=copy,cta=cta)

    def inventory(self,ads=None):return build_inventory(ads or [self.ad()],self.dataset)

    def observation(self):
        inventory=self.inventory();asset=inventory['assets'][0];manifest=extract_image(asset,self.work)
        artifact=manifest['artifacts'][0]
        event={'view_event_id':'synthetic_fixture_receipt','tool':'functions.view_image','artifact_ids':[artifact['artifact_id']],
               'artifact_records':[artifact], 'viewed_file':'synthetic-unit-fixture','viewed_file_sha256':'fixture-only', 'observed_at_utc':'fixture-only'}
        provenance={'method':'functions.view_image','inspection_version':INSPECTION_VERSION,'view_event_ids':[event['view_event_id']]}
        record={'asset_sha256':asset['sha256'],'relative_path':asset['relative_path'],'referencing_ad_ids':['fixture_ad'],
                'category':'composition','content':'Synthetic fixture annotation, never a real viewing claim.','literal_text':None,
                'visible_text_language':None,'status':'uncertain','limitations':['Synthetic unit fixture; not production observations.'],
                'coverage':{'type':'image_overview','parameters':manifest['parameters'],'extraction_key':manifest['extraction_key'],
                            'artifact_ids':[artifact['artifact_id']],'audio_status':'not_applicable'},
                'region':None,'provenance':provenance}
        self.reseal(record)
        return inventory,asset,manifest,event,record

    def reseal(self,record):
        record['cache_key']=cache_key(record['asset_sha256'],record['coverage']['parameters'],record['provenance'])
        record['observation_id']=observation_id(record)

    def cache_file(self,event,record):
        path=self.root/'observations.json'
        path.write_text(json.dumps({'schema_version':OBSERVATION_SCHEMA,'inspection_version':INSPECTION_VERSION,'view_events':[event],'observations':[record]}))
        return path

    def video(self):
        path=self.media/'variable.mp4'
        with self.av.open(str(path),'w') as container:
            stream=container.add_stream('mpeg4',rate=10)
            stream.codec_context.width=64;stream.codec_context.height=48;stream.codec_context.pix_fmt='yuv420p'
            stream.time_base=Fraction(1,1000);stream.codec_context.time_base=Fraction(1,1000)
            for pts,color in [(0,'red'),(100,'green'),(450,'blue'),(900,'white')]:
                image=self.Image.new('RGB',(64,48),color)
                if pts==0:image.paste('blue',(32,0,64,48))
                frame=self.av.VideoFrame.from_image(image)
                frame.pts=pts;frame.time_base=Fraction(1,1000)
                for packet in stream.encode(frame):container.mux(packet)
            for packet in stream.encode():container.mux(packet)
        return self.inventory([self.ad(path='media/variable.mp4')])['assets'][0]

    def test_gallery_newlines_and_order(self):
        self.assertEqual(gallery_paths('media/b.jpg\r\n\nmedia/a.jpg\n'),('media/b.jpg','media/a.jpg'))
        inv=self.inventory([self.ad(path='media/picture.jpg\nmedia/missing.jpg')])
        self.assertEqual([(a['position'],a['relative_path']) for a in inv['ads'][0]['assets']],[(1,'media/picture.jpg'),(2,'media/missing.jpg')])

    def test_duplicate_content_keeps_each_ad_and_card(self):
        (self.media/'copy.jpg').write_bytes(self.path.read_bytes())
        inv=self.inventory([self.ad(path='media/picture.jpg\nmedia/copy.jpg'),self.ad('second')])
        self.assertEqual(inv['counts']['unique_content_hashes'],1)
        self.assertEqual(len(inv['duplicate_content']),1)
        self.assertEqual(sum(len(a['references']) for a in inv['assets']),3)

    def test_empty_missing_and_decode_failure_are_distinct(self):
        (self.media/'bad.jpg').write_bytes(b'not an image')
        inv=self.inventory([self.ad('empty',''),self.ad('missing','media/no.jpg'),self.ad('bad','media/bad.jpg')])
        self.assertEqual(next(a for a in inv['ads'] if a['ad_id']=='empty')['media_status'],'empty')
        self.assertEqual(len(inv['missing_references']),1)
        self.assertEqual(inv['counts']['decode_failures'],1)

    def test_paths_cannot_escape_or_fetch(self):
        outside=self.root/'outside.jpg';outside.write_bytes(self.path.read_bytes())
        (self.media/'link.jpg').symlink_to(outside)
        for reference in ('../outside.jpg','/etc/passwd','https://example.test/a.jpg','media/link.jpg','media\\picture.jpg'):
            with self.subTest(reference=reference),self.assertRaises(DataError):contained_asset(self.dataset,self.media,reference)

    def test_derivatives_cannot_write_to_dataset_or_code(self):
        asset=self.inventory()['assets'][0]
        for directory in (self.dataset/'derived',self.root/'code'/'derived',self.root):
            with self.subTest(directory=directory),self.assertRaises(DataError):extract_image(asset,directory)

    def test_source_content_change_requires_new_inventory(self):
        asset=self.inventory()['assets'][0]
        self.Image.new('RGB',(64,48),'blue').save(self.path)
        with self.assertRaisesRegex(DataError,'changed'):extract_image(asset,self.work)

    def test_cache_content_and_parameter_invalidation(self):
        inv,asset,manifest,event,record=self.observation();path=self.cache_file(event,record)
        cache=ObservationCache(path,inv);self.assertEqual(len(cache.lookup(asset,manifest['parameters'])),1)
        self.assertEqual(cache.lookup(asset,dict(manifest['parameters'],displayed_bbox=[0,0,20,20])),[])
        self.Image.new('RGB',(64,48),'blue').save(self.path)
        changed=self.inventory();cache=ObservationCache(path,changed)
        self.assertEqual(cache.lookup(changed['assets'][0]),[]);self.assertEqual(len(cache.stale),1)

    def test_decoder_and_extraction_version_change_invalidate(self):
        inv,asset,manifest,event,record=self.observation();path=self.cache_file(event,record)
        changed=deepcopy(inv);changed['assets'][0]['metadata']['decoder']='new decoder'
        self.assertEqual(ObservationCache(path,changed).observations,[])
        record['coverage']['extraction_key']='wrong-version-key';self.reseal(record);path=self.cache_file(event,record)
        self.assertEqual(ObservationCache(path,inv).observations,[])

    def test_mutated_parameters_cannot_reuse_old_extraction(self):
        inv,asset,manifest,event,record=self.observation()
        record['coverage']['parameters']['displayed_bbox']=[0,0,10,10];self.reseal(record)
        self.assertEqual(ObservationCache(self.cache_file(event,record),inv).observations,[])

    def test_corrupt_derivative_is_regenerated(self):
        inv,asset,manifest,event,record=self.observation()
        Path(manifest['artifacts'][0]['path']).write_bytes(b'corrupt')
        regenerated=extract_image(asset,self.work)
        self.assertEqual(file_hash(regenerated['artifacts'][0]['path']),manifest['artifacts'][0]['sha256'])

    def test_cache_miss_returns_no_description(self):
        asset=self.inventory()['assets'][0]
        self.assertEqual(ObservationCache(self.root/'absent.json',self.inventory()).lookup(asset),[])

    def test_approval_is_not_an_intrinsic_observation(self):
        inv,asset,manifest,event,record=self.observation();record['approved']=True;self.reseal(record)
        with self.assertRaisesRegex(DataError,'approval'):validate_observation(record,inv,[event])

    def test_uncertain_text_stays_uncertain_and_cta_separate(self):
        inv,asset,manifest,event,record=self.observation();record['literal_text']=None
        self.reseal(record);validated=validate_observation(record,inv,[event])
        self.assertEqual(validated['status'],'uncertain');self.assertIsNone(validated['literal_text'])
        self.assertEqual(inv['ads'][0]['structured_cta'],'Structured CTA')
        self.assertNotIn('Structured CTA',validated['content'])

    def test_view_receipt_required_for_observation(self):
        inv,asset,manifest,event,record=self.observation()
        with self.assertRaisesRegex(DataError,'unregistered viewing'):validate_observation(record,inv,[])

    def test_region_and_transform_must_match_viewed_pixels(self):
        inv,asset,manifest,event,record=self.observation()
        record['region']={'coordinate_space':'upright_displayed_pixels','bbox':[0,0,65,48]}
        self.reseal(record)
        with self.assertRaisesRegex(DataError,'outside'):validate_observation(record,inv,[event])
        record['region']=None;record['coverage']['parameters']['displayed_bbox']=[0,0,20,20]
        self.reseal(record)
        with self.assertRaisesRegex(DataError,'transform differs'):validate_observation(record,inv,[event])

    def test_registry_resolves_ad_asset_observation_and_artifact(self):
        inv,asset,manifest,event,record=self.observation()
        registry=CreativeSourceRegistry(inv,[record],manifest['artifacts'])
        for identifier in ('fixture_ad',asset['asset_id'],record['observation_id'],manifest['artifacts'][0]['artifact_id']):
            self.assertIsNotNone(registry.resolve(identifier))
        self.assertIn(('code/resources/creative_observations.json',record['observation_id'],'content'),registry.text_sources())
        with self.assertRaises(DataError):CreativeSourceRegistry(inv,[record],[])
        with self.assertRaises(DataError):registry.resolve('nonexistent')

    def test_crop_bounds_rounding_and_orientation(self):
        exif=self.Image.Exif();exif[274]=6
        self.Image.new('RGB',(80,40),'blue').save(self.path,exif=exif)
        asset=self.inventory()['assets'][0]
        self.assertEqual((asset['metadata']['display_width'],asset['metadata']['display_height']),(40,80))
        m=extract_image(asset,self.work,top_fraction='0.76')
        self.assertEqual(m['artifacts'][0]['displayed_bbox'],[0,0,40,60])
        self.assertEqual((m['artifacts'][0]['width'],m['artifacts'][0]['height']),(40,60))
        self.assertEqual(asset['metadata']['stored_to_display_matrix'],[0,-1,40,1,0,0])
        for box in ([0,0,41,80],[0,-1,40,80],[0,0,0,1],[0,0,1.0,1]):
            with self.assertRaises(DataError):crop_bounds(40,80,box)

    def test_vfr_original_timestamps_window_and_audio(self):
        asset=self.video()
        manifest=extract_video(asset,self.work,[100,400,700],(100,850))
        frames=manifest['artifacts'];actual=[Fraction(f['actual_original_ms']) for f in frames]
        self.assertEqual(actual,[100,450,450]);self.assertTrue(frames[-1]['selection_fallback'])
        for f in frames:
            self.assertEqual(Fraction(f['actual_original_ms']),1000*(f['original_pts']-f['origin_pts'])*Fraction(f['time_base']))
            self.assertTrue(100<=Fraction(f['actual_original_ms'])<850)
        self.assertEqual(manifest['audio_status'],'uninspected')
        self.assertEqual(extract_video(asset,self.work,[100,400,700],(100,850)),manifest)
        with self.assertRaises(DataError):extract_video(asset,self.work,[1100],(1000,1200))

    def test_video_rotation_uses_display_matrix_direction(self):
        asset=self.video();asset['metadata']['rotation_degrees']=90
        manifest=extract_video(asset,self.work,[0])
        self.assertEqual((manifest['artifacts'][0]['width'],manifest['artifacts'][0]['height']),(48,64))
        with self.Image.open(manifest['artifacts'][0]['path']) as image:
            self.assertEqual(image.size,(48,64))
            top=image.getpixel((24,8));bottom=image.getpixel((24,56))
            self.assertGreater(top[2],top[0]);self.assertGreater(bottom[0],bottom[2])

    def test_video_annotation_cannot_alter_viewed_timestamp(self):
        asset=self.video();inv=self.inventory([self.ad(path='media/variable.mp4')]);manifest=extract_video(asset,self.work,[100])
        _,_,_,_,record=self.observation()
        artifact=manifest['artifacts'][0];event={'view_event_id':'synthetic_fixture_receipt','artifact_ids':[artifact['artifact_id']],'artifact_records':[artifact]}
        record.update(asset_sha256=asset['sha256'],relative_path=asset['relative_path'])
        record['coverage']={'type':'video_targeted_sampled','parameters':manifest['parameters'],'extraction_key':manifest['extraction_key'],'artifact_ids':[artifact['artifact_id']],'frames':[deepcopy(artifact)]}
        self.reseal(record);validate_observation(record,inv,[event])
        record['coverage']['frames'][0]['actual_original_ms']='0';self.reseal(record)
        with self.assertRaisesRegex(DataError,'differs'):validate_observation(record,inv,[event])


class RealCreativeEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo=Repository();cls.root=cls.repo.root
        cls.inventory=build_inventory(cls.repo.tables['ads'],cls.repo.dataset)
        cls.cache=ObservationCache(cls.root/'code/resources/creative_observations.json',cls.inventory)

    def test_every_actual_asset_has_registered_viewed_coverage(self):
        self.assertEqual(self.inventory['counts']['referenced_files'],88)
        self.assertEqual(self.inventory['counts']['images'],60);self.assertEqual(self.inventory['counts']['videos'],28)
        self.assertFalse(self.inventory['missing_references']);self.assertFalse(self.cache.stale)
        for asset in self.inventory['assets']:
            with self.subTest(asset=asset['relative_path']):
                records=self.cache.lookup(asset);self.assertTrue(records)
                self.assertTrue(any(o['status']=='observed' for o in records))
                if asset['metadata']['kind']=='video':self.assertTrue(all(o['coverage']['audio_status']=='uninspected' for o in records))

    def test_shared_image_no_case_approval_leaks_and_copy_stays_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            a=inspect_creative(self.repo,'ad_71',tmp,case_id='case_638')
            b=inspect_creative(self.repo,'ad_188',tmp,case_id='case_639')
            self.assertNotEqual(a['ad_copy'],b['ad_copy'])
            self.assertEqual(a['ordered_assets'][0]['observations'],b['ordered_assets'][0]['observations'])
            self.assertTrue(a['ordered_assets'][0]['supplemental_region_observations'])
            self.assertFalse(any('approved' in o for o in a['ordered_assets'][0]['observations']))
            self.assertFalse(any(o['coverage']['type']=='crop_view' for o in a['ordered_assets'][0]['observations']))

    def test_gallery_and_empty_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            gallery=inspect_creative(self.repo,'ad_36',tmp)
            self.assertEqual([a['position'] for a in gallery['ordered_assets']],list(range(1,9)))
            ids=[{o['observation_id'] for o in a['observations']} for a in gallery['ordered_assets']]
            self.assertTrue(ids[0].isdisjoint(ids[1]))
            empty=inspect_creative(self.repo,'ad_12',tmp)
            self.assertEqual(empty['visual_status'],'unavailable_empty_media');self.assertEqual(empty['ordered_assets'],[])
            self.assertEqual(empty['structured_cta'],'Install Now');self.assertTrue(empty['ad_copy'])

    def test_targeted_cache_cutoff_and_delivery_segment_provenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            result=inspect_creative(self.repo,'ad_13',tmp,[(4000,7800)],'case_34')
            card=result['ordered_assets'][0];self.assertEqual(card['state'],'cached_observed')
            self.assertEqual([f['actual_original_ms'] for f in card['extractions'][0]['artifacts']],['4000','14900/3','5900','20600/3','23300/3'])
            self.assertIn('video-segment_473',{s.segment_report_id for s in result['video_segment_evidence']})
            self.assertTrue(all(s.reported_on<=self.repo.request('case_34').as_of for s in result['video_segment_evidence']))
            early=inspect_creative(self.repo,'ad_13',tmp,case_id='case_01')
            self.assertNotIn('video-segment_473',{s.segment_report_id for s in early['video_segment_evidence']})

    def test_actual_footer_and_source_crop_rules(self):
        asset=next(a for a in self.inventory['assets'] if a['relative_path']=='media/amul/nashik-scooping-parlour-1931441694681199.jpg')
        footer=next(o for o in self.cache.lookup(asset) if o['coverage']['type']=='image_region')
        self.assertIn('WALUJ',footer['literal_text']);self.assertIn('SAMBHAJINAGAR',footer['literal_text'])
        self.assertGreaterEqual(footer['region']['bbox'][1],crop_bounds(480,600,top_fraction='.76')[3])
        self.assertIn('display only the top 76%',self.repo.request('case_638').question)
        self.assertIn('No alternate artwork, crop, or text-only version',self.repo.request('case_639').question)

    def test_actual_language_cta_and_media_identity(self):
        ads={a.ad_id:a for a in self.repo.tables['ads']}
        self.assertEqual(ads['ad_85'].media_path,ads['ad_189'].media_path)
        self.assertEqual(ads['ad_189'].media_path,ads['ad_190'].media_path)
        self.assertEqual(ads['ad_189'].ad_copy,ads['ad_190'].ad_copy)
        self.assertEqual(ads['ad_85'].cta,ads['ad_189'].cta);self.assertNotEqual(ads['ad_85'].cta,ads['ad_190'].cta)
        self.assertTrue(any(c.comparison_id=='ab-test_641' and 'CTA changed' in c.changed_element for c in self.repo.tables['ab_tests']))
