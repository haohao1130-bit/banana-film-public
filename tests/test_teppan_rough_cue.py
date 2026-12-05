"""Real RTX5070 HTTP handlers, planning and H3 validation with external services stubbed."""
from contextlib import ExitStack
from http.server import HTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image

from banana_mv import film, film_kitchen, server as app
from banana_mv.film_continuity import motion_prefix, previous_clip_index
from film_v2 import teppan_h3
with patch.dict(os.environ):
    from film_v2.local_classic_server import Handler

FIRST = '西索正在跳鋼管舞，他現在抓著鋼管緩緩往上。'
SECOND = '接著上一段，西索開始慢慢在鋼管上轉圈然後慢慢落下。'
SHARED = '@圖片1=西索=S1'


class RoughCueTest(unittest.TestCase):
    def test_manual_entry_adopt_and_continue(self):
        for mode in ('chain', 'chain5'):
            with self.subTest(mode=mode):
                self.exercise_table(mode)

    def exercise_table(self, mode):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            image = root / 'reference.png'
            Image.new('RGB', (8, 8)).save(image)
            guide = root / 'guide.md'
            guide.write_text('Native H3 test guide.', encoding='utf-8')
            cfg = {'guides': {'ref': str(guide)}}
            http = stack.enter_context(HTTPServer(('127.0.0.1', 0), Handler))
            thread = threading.Thread(target=http.serve_forever)
            thread.start()
            stack.callback(thread.join)
            stack.callback(http.shutdown)

            def post(endpoint, body):
                origin = 'http://127.0.0.1:' + str(http.server_port)
                request = Request(origin + '/api/film/kitchen/' + endpoint, json.dumps(body).encode(),
                                  {'Origin': origin, 'X-Banana-Control': 'teppan-chat',
                                   'Content-Type': 'application/json'})
                try:
                    with urlopen(request, timeout=5) as response:
                        return response.status, json.load(response)
                except HTTPError as error:
                    return error.code, json.load(error)

            stack.enter_context(patch.object(app, 'RUNS', root))
            stack.enter_context(patch.object(app.backend, 'LIBRARY', root))
            stack.enter_context(patch.object(app.backend, 'asset', return_value={
                'kind': 'image', 'file': image.name, 'comfy_name': image.name}))
            stack.enter_context(patch.object(app.backend, 'project_config', return_value=cfg))
            stack.enter_context(patch.object(app.backend, 'upload_comfy_image', return_value=image.name))
            stack.enter_context(patch.object(app, 'build_workflow'))
            stack.enter_context(patch.object(app, 'preflight'))
            stack.enter_context(patch.object(app.backend, 'comfy', return_value={
                'queue_running': [], 'queue_pending': []}))
            for name in ('queue_prompt', 'rewrite_local'):
                stack.enter_context(patch.object(app.backend, name, side_effect=AssertionError(name)))
            worker = stack.enter_context(patch.object(film.threading, 'Thread'))
            stack.callback(lambda: app.GPU_LOCK.release() if app.GPU_LOCK.locked() else None)
            warm = stack.enter_context(patch.object(teppan_h3.agent, 'ensure_bonsai_warm'))
            stack.enter_context(patch.object(teppan_h3, '_unload_verified'))
            stack.enter_context(patch('banana_mv.comfy.check_cancelled'))

            settings = {'kitchen_menu': FIRST, 'kitchen_shared_setup': SHARED, 'max_seconds': 'auto',
                        'segment_seconds': 15, 'width': 854, 'mode': mode, 'sound_mode': 'ambient',
                        'image_slots': ['image'] + [None] * 8}
            check = {'action': 'validate', 'rough': True, 'settings': settings}
            self.assertEqual(post('native', check), (200, {
                'valid': True, 'segments': 1, 'duration': 6.0, 'llm': False}))
            self.assertEqual(set(root.iterdir()), {image, guide})
            rejected = dict(check, action='start', settings=dict(settings, kitchen_menu=SECOND))
            status, result = post('native', rejected)
            self.assertEqual(status, 400)
            self.assertIn('請先採用上一段毛片', result['error'])
            worker.assert_not_called()
            warm.assert_not_called()
            for cue in (FIRST, SECOND):
                status, result = post('estimate', {'menu': cue, 'segment_seconds': 15})
                self.assertEqual((status, result['seconds']), (200, 6))

            status, response = post('native', dict(check, action='start'))
            self.assertEqual(status, 200, response)
            job = app.read_state(response['id'])
            app.GPU_LOCK.release()
            self.assertTrue(job['request']['teppan_h3_27b'])
            self.assertEqual(job['shared_setup'], '<Picture 1>=西索=S1')
            self.assertEqual(job['duration'], 6)
            self.assertFalse(job['kitchen']['auto_first_assembly'])
            work = app.job_dir(job['id'])
            originals = [work / name for name in job['sources']['images']]

            tasks = []
            def model(_cfg, _system, parts, _request_id):
                task = json.loads(parts[0][1])
                tasks.append(task)
                picture = 2 if 'continuity_reference' in task else 1
                action = ('Hisoka gradually climbs the pole.' if len(tasks) == 1 else
                          'Hisoka slowly circles the pole, then descends.')
                return (f'subject_definitions:\n<Subject 1> is Hisoka, bound to <Picture {picture}>.\n'
                        'summary:\nA solo pole performance.\nretention_analysis:\nPreserve the performer.\n'
                        f'detailed_description:\n[Shot 1] {action}\noverall_soundscape:\nRoom tone.\n'
                        'non_diegetic_music:\nN/A')
            stack.enter_context(patch.object(teppan_h3, 'rewrite_bonsai', side_effect=model))
            teppan_h3.prepare_all(job, cfg, originals, film.write_prompt)

            media = work / '00_part_v1.mp4'
            media.write_bytes(b'adopted media fixture')
            prompt = work / '00_prompt_v1.txt'
            original_prompt = prompt.read_bytes()
            job['segments'][0]['status'] = 'done'
            job['status'] = 'kitchen_ready'
            self.assertFalse(film_kitchen.auto_adopt_first(job))
            app.write_state(job)
            append = {'action': 'append', 'id': job['id'], 'menu': SECOND, 'seconds': 'auto'}
            self.assertEqual(post('native', append)[0], 400)
            status, result = post('native', dict(append, action='repeat'))
            self.assertEqual(status, 400)
            self.assertIn('請先採用上一段毛片', result['error'])
            self.assertEqual(app.read_state(job['id'])['kitchen']['dishes'], job['kitchen']['dishes'])
            self.assertEqual(worker.call_count, 1)
            self.assertEqual(post('adopt', {'id': job['id'], 'attempt': 0})[0], 200)
            status, response = post('native', append)
            self.assertEqual(status, 200, response)
            app.GPU_LOCK.release()
            job = app.read_state(job['id'])
            seg = job['segments'][1]
            self.assertEqual((previous_clip_index(seg), seg['start'], seg['seconds']), (0, 6, 6))
            self.assertEqual(motion_prefix(job, seg), 5 if mode == 'chain5' else 0)
            self.assertEqual(app.adopted_part(job, job['segments'][0]), media)
            self.assertNotIn('selected', job['kitchen']['dishes'][1])

            teppan_h3.prepare_all(job, cfg, originals, film.write_prompt)
            self.assertEqual(len(tasks), 2)
            self.assertIn(FIRST, tasks[0]['current_clip_commission'])
            self.assertIn(SECOND, tasks[1]['current_clip_commission'])
            self.assertNotIn(FIRST, tasks[1]['current_clip_commission'])
            self.assertEqual(tasks[1]['clip_opening']['position'], 'continuation')
            self.assertEqual('continuity_reference' in tasks[1], mode == 'chain')
            self.assertEqual('motion_context' in tasks[1], mode == 'chain5')
            self.assertEqual(prompt.read_bytes(), original_prompt)
            self.assertEqual(media.read_bytes(), b'adopted media fixture')
            self.assertIn('then descends', (work / '01_prompt_v1.txt').read_text(encoding='utf-8'))
