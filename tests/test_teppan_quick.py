import json
import unittest
from film_v2.teppan_quick import estimate_beats, quick_reply

def beat(action='舉勺', line='我在驗湯', motion=2, pause=0, overlap=True):
    return dict(action=action, line=line, motion=motion, pause=pause, overlap=overlap)

class QuickTeppanTests(unittest.TestCase):
    def test_overlap_reduces_duration(self):
        concurrent = [beat(), beat(), beat()]
        sequential = [dict(b, overlap=False) for b in concurrent]
        self.assertLess(estimate_beats(concurrent)[1], estimate_beats(sequential)[1])

    def test_rejects_invalid_motion_and_overlap(self):
        for entry in (beat(motion=True), beat(motion=0), beat(line='')):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                estimate_beats([beat(), entry])

    def test_outline_text_and_manual_duration(self):
        def fake(path, payload):
            self.assertEqual(path, '/v1/chat/completions')
            self.assertFalse(payload['chat_template_kwargs']['enable_thinking'])
            self.assertIn('response_format', payload)
            data = dict(opening='客人拎空衣架', turn='影子跑向打卡機', ending='影子先打卡下班',
                        beats=[beat(line='', overlap=False), beat()])
            return {'choices':[{'message':{'content':json.dumps(data)}}]}
        for seconds, expected in (('auto', '建議片長'), (20, '20 秒')):
            actual = quick_reply([{'role':'user','content':'先給我看大綱'}], 'outline', fake, seconds=seconds)
            self.assertIn(expected, actual['reply'])
            self.assertIn('影子先打卡下班', actual['reply'])
            self.assertIsNone(actual['shooting'])
            self.assertEqual(actual['draft_status'], 'chat')

    def test_invalid_output_does_not_pass_as_draft(self):
        def fake(path, payload):
            return {'choices':[{'message':{'content':'not json'}}]}
        actual = quick_reply([{'role':'user','content':'看大綱'}], 'outline', fake)
        self.assertIn('原本的故事還在', actual['reply'])
        self.assertIsNone(actual['shooting'])

    def test_outline_ignores_unaccepted_brainstorm_but_keeps_user_premise(self):
        history = [{'role':'user','content':'客人拿著空衣架'},
                   {'role':'assistant','content':'不如客人拿一整箱影子進來'},
                   {'role':'user','content':'先看大綱'}]
        def fake(path, payload):
            turn_text = [m['content'] for m in payload['messages'] if m['role'] != 'system']
            self.assertIn('客人拿著空衣架', turn_text)
            self.assertNotIn('不如客人拿一整箱影子進來', turn_text)
            return {'choices':[]}
        quick_reply(history, 'outline', fake)
