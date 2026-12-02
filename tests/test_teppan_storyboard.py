import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from film_v2 import teppan_storyboard as board


class StoryboardTest(unittest.TestCase):
    def test_twelve_acts_resume_and_versioned_cook(self):
        settings = dict(max_seconds=180, segment_seconds=15, kitchen_shared_setup='西索繞椅',
                        image_slots=['img'] + [None] * 8, sampling_steps=8, width=480, aspect='9:16')
        calls = {}
        shots = dict(action='轉身', camera='側面跟拍', cut='本段第 5 秒')
        checkpoints = []
        failures = True
        lock = threading.Lock()

        def model(system, context):
            if 'beats（' in system:
                return {'outline': '開場一路拍到收尾', 'beats': ['跳舞'] * 12}
            if '指定鏡頭' in system:
                return dict(shots, action='繞椅轉身', cut='改成 9 秒')
            start = context['window']['start']
            calls[start] = calls.get(start, 0) + 1
            if failures and start == 105:
                raise ValueError('截斷')
            if start:
                self.assertEqual(context['incoming'], '手扶椅背')
            return {'title': str(start), 'shots': [shots], 'ending': '手扶椅背'}

        class InlineWorker:
            def __init__(self, target, args, daemon):
                self.target, self.args = target, args
            def start(self):
                self.target(*self.args)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original_save = board._save
            def checkpoint(path, table, data):
                original_save(path, table, data)
                checkpoints.append(len(board.status(path, table)['current']['acts']))

            with patch.object(board.threading, 'Thread', InlineWorker), patch.object(board, '_ask', model), \
                    patch.object(board.agent, 'ensure_bonsai_warm'), patch.object(board.agent, 'stop_bonsai'), \
                    patch.object(board, '_save', checkpoint):
                start = dict(action='start', story='西索椅舞', settings=settings)
                pre = board.begin(root, dict(start, table='table01'), lock)
                self.assertEqual(pre['state'], 'outlined')
                self.assertFalse(pre['current']['acts'])
                ver = pre['current']['version']
                failed = board.begin(root, dict(action='prepare', table='table01', version=ver), lock)
                self.assertEqual(failed['state'], 'failed')
                self.assertEqual(len(board.status(root, 'table01')['current']['acts']), 7)
                self.assertEqual(calls[105], 2)
                failures = False
                ready = board.begin(root, dict(action='resume', table='table01'), lock)
                self.assertEqual(ready['state'], 'ready')
                self.assertEqual(len(ready['current']['acts']), 12)
                self.assertEqual(calls[0], 1)
                self.assertIn(3, checkpoints)
                other = board.begin(root, dict(start, table='table02'), lock)
                self.assertEqual(other['state'], 'outlined')
                self.assertEqual(len(board.status(root, 'table01')['current']['acts']), 12)
                revised = board.begin(root, dict(action='revise', table='table01', version=ver,
                                                   act=2, shot=0, instruction='改成繞椅'), lock)
                plan = revised['current']
                self.assertNotEqual(plan['version'], ver)
                self.assertEqual(plan['acts'][2]['shots'][0]['action'], '繞椅轉身')
                self.assertEqual(plan['acts'][2]['shots'][0]['cut'], shots['cut'])
                self.assertEqual(revised['history'][-1]['acts'][2]['shots'][0]['action'], '轉身')
                reqs = []
                def launch(req):
                    reqs.append(req)
                    return {'id': 'mock-job'}
                with self.assertRaises(ValueError):
                    board.cook(root, dict(table='table01', version=ver), launch)
                shipped = board.cook(root, dict(table='table01', version=plan['version']), launch)
                self.assertEqual(shipped['id'], 'mock-job')
                self.assertEqual(reqs, [board.build_request(plan)])
                board.begin(root, dict(action='stale', table='table01'), lock)
                with self.assertRaises(ValueError):
                    board.cook(root, dict(table='table01', version=plan['version']), launch)
                self.assertEqual(len(reqs), 1)
                request = board.build_request(plan)
                self.assertEqual(request['storyboard_version'], plan['version'])
                self.assertEqual(request['image_slots'], settings['image_slots'])
                self.assertEqual(request['max_seconds'], 180)
                self.assertEqual(request['kitchen_menu'].count('【'), 12)
