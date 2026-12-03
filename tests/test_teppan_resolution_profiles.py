import json
import tempfile
import threading
import unittest
from pathlib import Path

from banana_mv.core import dimensions, output_dimensions
from banana_mv.teppan_timing import estimate_menu
from film_v2.teppan_specs import shooting_settings, cap_for_width
from film_v2.teppan_storyboard import begin, timeline
from film_v2.teppan_quick import quick_reply


class ResolutionProfiles(unittest.TestCase):
    def test_576_delivery_dimensions(self):
        for aspect, target in {'16:9': (1024,576), '9:16': (576,1024),
                               '4:5': (576,720), '1:1': (576,576)}.items():
            self.assertEqual(output_dimensions(aspect, target[0]), target)
            self.assertTrue(all(model >= exact for model,exact in zip(dimensions(aspect,target[0]),target)))
            self.assertEqual(cap_for_width(aspect, target[0]), 15)

    def test_resolution_changes_estimates_and_model_context(self):
        expected = [(480, 854, 15, 2), (576, 1024, 15, 2), (720, 1280, 10, 3)]
        for resolution, width, cap, count in expected:
            with self.subTest(resolution=resolution):
                spec,_ = shooting_settings(dict(resolution=resolution, sampling_steps=6, aspect='16:9',
                    sound_mode='auto', mode='chain5', seconds=30), '交稿')
                self.assertEqual(cap_for_width('16:9', width), cap)
                self.assertEqual(spec['segment_seconds'], cap)
                self.assertEqual(len(timeline(30, cap)), count)
                self.assertEqual(estimate_menu('總長 30 秒，人物在雨中等車。', cap)['windows'], [cap]*count)
                beat=dict(action='等', line='', motion=2, pause=1, overlap=False)
                data=dict(opening='等車',turn='雨停了',ending='上車',beats=[beat,beat])
                fake=lambda *_: {'choices':[{'message':{'content':json.dumps(data)}}]}
                answer=quick_reply([{'role':'user','content':'給我大綱'}], 'outline', fake,
                                   segment_profile=(resolution,cap))
                self.assertIn(f'{resolution}P，建議每段最多 {cap} 秒', answer['reply'])

    def test_short_and_maximum_timeline(self):
        self.assertEqual(timeline(5, 15), [{'start': 0, 'end': 5}])
        self.assertEqual(len(timeline(300, 15)), 20)
        self.assertEqual(len(timeline(300, 10)), 30)
        with self.assertRaises(ValueError):
            timeline(301, 15)

    def test_invalid_plan_rejected_before_writing_or_rendering(self):
        for aspect,width in [('9:16',720),('16:9',1280)]:
            with tempfile.TemporaryDirectory() as directory:
                root=Path(directory)
                with self.assertRaisesRegex(ValueError,'每段最多 10 秒'):
                    begin(root, {'action':'start','table':'abc123', 'story':'試片',
                                 'settings':{'aspect':aspect,'width':width,'max_seconds':30,
                                             'segment_seconds':15}}, threading.Lock())
                self.assertEqual(list(root.iterdir()), [])

