import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from film_v2 import teppan_storyboard as board
from film_v2.teppan_act_import import parse
from film_v2.teppan_h3 import _locked_lines, pin_imported_cuts


SOURCE = """ACT01｜00:00–00:15
【SHOT 01｜0~3s】
A pauses at the hut.
【SHOT 02｜3~?s】
S1 擦掉眼淚。
他低聲說：
「先吃兩串吧？」
【SHOT 03｜00:08.5–00:15】
A sits at the fire.
"""
NEXT = """ACT02｜00:00–00:15
【SHOT 01｜00:00:00.000 ～ 00:00:15.000】
A picks up the skewer.
"""


class ActImportTest(unittest.TestCase):
    def test_compatibility_and_unchanged_dialogue(self):
        windows, acts = parse(SOURCE + NEXT, 15)
        self.assertEqual(windows, [{'start':0,'end':15},{'start':15,'end':30}])
        self.assertEqual(acts[0]['shots'][1]['cut'], '00:03–00:08.5（段內）')
        self.assertEqual(acts[0]['shots'][1]['spoken'], [{'role':'S1','line':'先吃兩串吧？'}])
        self.assertIn('他低聲說：', acts[0]['shots'][1]['action'])
        with self.assertRaisesRegex(ValueError, '最多 10'):
            parse(SOURCE, 10)
        with self.assertRaisesRegex(ValueError, '重疊'):
            parse(SOURCE.replace('3~?s', '2~?s'), 15)

    def test_import_appends_without_a_planner_or_render(self):
        settings = dict(aspect='9:16',width=576,kitchen_shared_setup='',image_slots=[None]*9)
        with tempfile.TemporaryDirectory() as folder, patch.object(board.agent, 'ensure_bonsai_warm',
                side_effect=AssertionError('No planning model on import')):
            root = Path(folder)
            lock = threading.Lock()
            lock.acquire()  # Import must be available without the GPU.
            body = dict(action='import_script', table='table01', settings=settings)
            a = board.begin(root, dict(body, story=SOURCE), lock)
            b = board.begin(root, dict(body, story=NEXT), lock)
            self.assertEqual(a['state'],'ready')
            self.assertEqual(b['current']['acts'][0],a['current']['acts'][0])
            self.assertIn('指定對白：S1：「先吃兩串吧？」',board.build_request(b['current'])['kitchen_menu'])
            self.assertNotIn('job_id',b['current'])
            self.assertEqual(len(b['history']),1)

    def test_numbered_chinese_segments_ignore_chapter_clocks(self):
        story = ('第一幕：等待（00:00～00:20）\n'
                 '片段01（00:00～00:10）\n畫面：窗邊的行人停下，等候公車進站。\n'
                 '---\n第二幕：回家（00:20～00:30）\n'
                 '片段02（00:10～00:20）\n畫面：乘客登上車。\n台詞：\n乘客：謝謝！\n'
                 '片段03（00:20～00:30）\n畫面：公車在逆光裡駛遠。')
        windows, acts = parse(story, 15, default_length=5)
        self.assertEqual(windows, board.timeline(30, 10))
        self.assertNotIn('第二幕', acts[0]['shots'][0]['action'])
        self.assertIn('乘客：謝謝！', acts[1]['shots'][0]['action'])
        self.assertEqual(acts[1]['shots'][0]['cut'], '00:00–00:10（段內）')
        with self.assertRaisesRegex(ValueError, '不連續'):
            parse(story.replace('00:10～00:20', '00:11～00:20'), 15)

    def test_h3_uses_authored_cut_starts(self):
        commission = '鏡頭 1｜動作：A｜運鏡：B｜切點：00:00–00:03（段內）\n鏡頭 2｜動作：C｜運鏡：D｜切點：00:03–00:06（段內）'
        prompt = 'detailed_description:\n[Shot 1] A\n[Shot 2] At 00:04.000, B\noverall_soundscape:\nQuiet.'
        self.assertIn('[Shot 2] At 00:03.000, B', pin_imported_cuts(prompt, commission))

    def test_chain_validation_uses_writer_picture_namespace(self):
        seg = {'index': 1, 'director_plan': {'event': '鏡頭 1｜動作：他開口｜運鏡：近景｜切點：0秒\n指定對白：S1：「先吃兩串吧？」'}}
        job = {'request': {'mode': 'chain', 'sound_mode': 'dialogue'}, 'shared_setup': '<Picture 1>＝楊過＝S1'}
        self.assertEqual(_locked_lines(job, seg)[0]['reference'], '<Picture 2>')
        self.assertEqual(_locked_lines(job, dict(seg,index=0))[0]['reference'], '<Picture 1>')
        job['request']['mode'] = 'chain5'
        self.assertEqual(_locked_lines(job, seg)[0]['reference'], '<Picture 1>')
