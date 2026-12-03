
import unittest
from pathlib import Path
import tempfile
from unittest.mock import patch
from banana_mv import film, server as app

RAW = '''subject_definitions:
<Subject 1> is Hisoka, bound to <Picture 1>.
summary:
A solo wrist turn on stage.
retention_analysis:
Preserve the appearance in <Picture 1>.
detailed_description:
[Shot 1] Hisoka turns his wrist.
overall_soundscape:
Room tone.
non_diegetic_music:
N/A'''

class NativeKitchenTest(unittest.TestCase):
    def spec(self, raw=RAW, seconds=6):
        return {'kitchen_menu':raw, 'max_seconds':seconds, 'width':854, 'aspect':'16:9',
                'mode':'chain5','sound_mode':'auto','sampling_steps':6,'image_slots':['a']+[None]*8}

    def check(self, request):
        trap=AssertionError('preflight must not contact Comfy or LLM')
        with patch.object(app.backend,'project_config',return_value={}), \
             patch.object(app.backend,'asset',return_value=dict(kind='image',file='fake.png')), \
             patch.object(app,'preflight',side_effect=trap), patch.object(app.backend,'comfy',side_effect=trap), \
             patch.object(app.backend,'rewrite_local',side_effect=trap):
            return film.start(request,native_kitchen=True,validate_only=True)

    def test_valid_direct_single_and_multi(self):
        one=self.check(self.spec())
        self.assertEqual(one['segments'],1)
        self.assertEqual(one['llm'],False)
        multi=self.check(self.spec('=== CLIP 1 (6s) ===\n'+RAW+'\n=== CLIP 2 (6s) ===\n'+RAW,'auto'))
        self.assertEqual(multi['segments'],2)

    def test_five_seconds_and_576_cap(self):
        self.assertEqual(self.check(self.spec(seconds=5))['duration'], 5)
        self.assertEqual(self.check(dict(self.spec(seconds=15), width=1024))['duration'], 15)
        with self.assertRaisesRegex(ValueError, '上限 10 秒'):
            self.check(dict(self.spec(seconds=15), width=1280))

    def test_incomplete_and_bad_reference_never_fall_back(self):
        for text,expected in [(RAW.split('non_diegetic_music:')[0],'六個區塊'),
                              (RAW.replace('Picture 1','Picture 2'),'未連接的圖片'),
                              (RAW.replace('Picture 1','Audio 1'),'不可引用')]:
            with self.assertRaisesRegex(ValueError,expected):
                self.check(self.spec(text))

    def test_duration_not_silently_split(self):
        with self.assertRaisesRegex(ValueError,'請分別標 CLIP'):
            self.check(self.spec(seconds=18))
        with self.assertRaisesRegex(ValueError,'合計'):
            self.check(self.spec('=== CLIP 1 (6s) ===\n'+RAW,10))

    def test_explicit_start_preserves_raw_body_and_disables_all_writers(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/'input.png').write_bytes(b'reference')
            with patch.object(app,'RUNS',root),patch.object(app.backend,'LIBRARY',root), \
                 patch.object(app.backend,'asset',return_value=dict(kind='image',file='input.png',comfy_name='input.png')), \
                 patch.object(app.backend,'project_config',return_value={}),patch.object(app,'preflight'), \
                 patch.object(app.backend,'comfy',return_value={'queue_running':[],'queue_pending':[]}), \
                 patch.object(film,'inputs',return_value=([],None,None)),patch.object(app,'build_workflow'), \
                 patch.object(app,'graph_options'),patch.object(film.threading,'Thread') as worker:
                job=film.start(self.spec(),native_kitchen=True)
                try:
                    self.assertTrue(job['request']['manual_h3'])
                    self.assertFalse(job['request']['auto_director'])
                    self.assertFalse(job['request']['teppan_h3_27b'])
                    self.assertEqual(job['segments'][0]['manual_h3_prompt'],RAW)
                    self.assertTrue(job['kitchen']['dishes'][0]['attempts'][0]['native_h3'])
                    worker.return_value.start.assert_called_once()
                finally:
                    app.GPU_LOCK.release()
