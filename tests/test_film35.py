import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image

from banana_mv import film35, services



class Film5070BonsaiTests(unittest.TestCase):
    def test_5070_legacy_settings_use_bonsai_without_h3_contract(self):
        from film_v2 import teppan_agent

        image = Image.new('RGB', (8, 8))
        parts = [('text', 'Plot'), ('image', image)]
        with mock.patch.dict(os.environ, {'BANANA_FILM_PROFILE': '5070'}), \
                mock.patch.object(teppan_agent, '_server_healthy', return_value=False), \
                mock.patch.object(teppan_agent, 'ensure_bonsai_warm') as warm, \
                mock.patch.object(services, 'comfy', side_effect=[{}, {}]) as comfy, \
                mock.patch.object(services, 'use_35b') as legacy, \
                mock.patch.object(teppan_agent, '_json_request', return_value={
                    'choices': [{'finish_reason': 'stop', 'message': {'content': '{"beats": []}'}}]
                }) as call:
            for engine in ('35b', '9b'):
                result = services.rewrite_local({'rewriter': {'engine': engine}}, 'Return JSON.', parts, 'test')
                self.assertEqual(result, '{"beats": []}')
                payload = call.call_args.args[1]
                self.assertEqual(payload['model'], 'bonsai27b')
                self.assertEqual(payload['messages'][0]['content'], 'Return JSON.')
                self.assertTrue(payload['messages'][1]['content'][1]['image_url']['url'].startswith('data:image/jpeg'))
                self.assertEqual([entry.args[1] for entry in comfy.call_args_list], ['/queue', '/free'])
                comfy.reset_mock(side_effect=True)
                comfy.side_effect = [{}, {}]
            self.assertEqual(warm.call_count, 2)
            legacy.assert_not_called()


class FakeLab:
    BASE = 'http://127.0.0.1:8091'
    MM = 'mmproj.gguf'
    BRIDGE_VERSION = 2

    def __init__(self, root):
        self.ROOT = root
        self.PROC = None
        self.OPENER = None
        self.saved = {}

    def executable(self):
        return Path('/fake/llama-server')

    def args_for(self, o, executable):
        return ['llama-server', '--no-mmproj', '-c', str(o['ctx'])]

    def runtime_env(self, executable):
        return {}

    def port_in_use(self, port):
        return False

    def gpu(self):
        return {'free_mib': 11000}

    def local_json(self, path, timeout=2):
        return {'status': 'ok'}

    def save(self, path, data):
        self.saved[path.name] = data

    def stop_process(self):
        self.stopped = True

    def check_gguf(self, path):
        return None


class Film35Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.run_root = Path(self.tmp) / 'runs'

    def cfg(self, thinking=True, engine='auto'):
        return {'comfy_url': 'http://127.0.0.1:8000', 'rewriter': {
            'thinking': thinking, 'engine': engine, 'temperature': 1.0, 'top_p': 0.95, 'top_k': 20}}

    def test_defaults_follow_thinking(self):
        think = film35.options(self.cfg(True))
        self.assertEqual((think['ctx'], think['max_tokens'], think['reasoning_budget']), (32768, 16384, 4096))
        plain = film35.options(self.cfg(False))
        self.assertEqual((plain['ctx'], plain['max_tokens'], plain['reasoning_budget']), (16384, 4096, -1))

    def test_invalid_budget_is_rejected(self):
        cfg = self.cfg(True)
        cfg['film35'] = {'reasoning_budget': 12288, 'max_tokens': 8192}
        with self.assertRaises(ValueError):
            film35.options(cfg)

    def test_routing(self):
        with mock.patch.object(film35, 'installed', return_value=True):
            self.assertTrue(services.use_35b(self.cfg(True, 'auto')))
            self.assertFalse(services.use_35b(self.cfg(False, 'auto')))
            self.assertFalse(services.use_35b(self.cfg(True, '9b')))
            self.assertTrue(services.use_35b(self.cfg(False, '35b')))
        with mock.patch.object(film35, 'installed', return_value=False):
            self.assertFalse(services.use_35b(self.cfg(True, 'auto')))

    def test_messages_text_and_image(self):
        text = film35.messages('SYS', [('text', 'a'), ('text', 'b')])
        self.assertEqual(text[1]['content'], 'a\nb')
        image = film35.messages('SYS', [('text', 'a'), ('image', Image.new('RGB', (4, 4)))])
        self.assertEqual(image[1]['content'][1]['type'], 'image_url')

    def test_rewrite_retries_without_thinking_then_stops_server(self):
        lab = FakeLab(Path(self.tmp))
        calls = []

        def fake_chat(_lab, msg, o, thinking, seed, sampling):
            calls.append(thinking)
            return ('', 'length') if thinking else ('最終稿', 'stop')

        fake_popen = mock.Mock(return_value=SimpleNamespace(poll=lambda: None))
        with mock.patch.object(film35, 'load', return_value=lab), \
                mock.patch.object(film35, 'RUNS', self.run_root), \
                mock.patch.object(film35, 'sys', SimpleNamespace(platform='win32')), \
                mock.patch.object(film35.subprocess, 'Popen', fake_popen), \
                mock.patch.object(film35, '_chat', side_effect=fake_chat), \
                mock.patch('banana_mv.comfy.comfy', return_value={'queue_running': [], 'queue_pending': []}):
            out = film35.rewrite(self.cfg(True), 'SYS', [('text', 'x')], 'job1')
        self.assertEqual(out, '最終稿')
        self.assertEqual(calls, [True, False])
        self.assertTrue(getattr(lab, 'stopped', False))
        self.assertFalse(film35.LOCK.locked())


if __name__ == '__main__':
    unittest.main()
