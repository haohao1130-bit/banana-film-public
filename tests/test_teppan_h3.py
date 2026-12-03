"""Regression tests for the confirmed-storyboard 27B-only H3 handoff."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from film_v2 import teppan_h3


def prompt(shot_count=2, action='A person walks toward a door.'):
    body = '[Shot 1] ' + action
    for n in range(2, shot_count + 1):
        body += f'\n[Shot {n}] At 00:0{n}.000, A person turns toward the doorway.'
    return (
        'subject_definitions:\nA named actor appears.\n'
        'summary:\nA continuous physical event.\n'
        'retention_analysis:\nPreserve the actor and props.\n'
        'detailed_description:\n' + body + '\n'
        'overall_soundscape:\nFootsteps and soft wind.\n'
        'non_diegetic_music:\nNo score.\n'
    )


class TestTeppanH3(unittest.TestCase):
    def make_job(self):
        segments = []
        for i in range(4):
            segments.append({
                'index': i, 'frames': 360, 'model_frames': 362, 'seconds': 15.0,
                'director_plan': {'event': f'ACT {i + 1:02d}\n鏡頭 1｜動作：向門走去\n鏡頭 2｜動作：轉身'},
            })
        return {
            'id': 'fake27b', 'request': {
                'teppan_h3_27b': True, 'storyboard_version': 'confirmed-v2',
                'production': 'film', 'mode': 'chain5', 'manual_h3': False,
                'sound_mode': 'ambient', 'visual_style': '真人電影', 'intensity': 'normal',
            },
            'segments': segments, 'shared_setup': 'A normal room.',
            'kitchen': {'dishes': [{'attempts': [{'clips': [0, 1, 2, 3]}]}]},
        }

    def test_four_prompts_saved_before_unload(self):
        events = []
        job = self.make_job()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guide = root / 'guide.md'
            guide.write_text('H3 guide', encoding='utf-8')

            def fake_write(_cfg, _job, seg, _originals, **kwargs):
                events.append('write_' + str(seg['index']))
                return prompt()

            def fake_unload():
                for i in range(4):
                    self.assertTrue((root / f'{i:02d}_prompt_v1.txt').is_file())
                    self.assertTrue((root / f'{i:02d}_prompt_27b.json').is_file())
                events.append('unload')

            with patch.object(teppan_h3.app, 'job_dir', return_value=root), \
                 patch.object(teppan_h3.app, 'write_state'), \
                 patch.object(teppan_h3.agent, 'ensure_bonsai_warm'), \
                 patch.object(teppan_h3, '_unload_verified', side_effect=fake_unload), \
                 patch('banana_mv.comfy.check_cancelled'):
                teppan_h3.prepare_all(job, {'guides': {'ref': str(guide)}}, [], fake_write)
            self.assertEqual(events, ['write_0', 'write_1', 'write_2', 'write_3', 'unload'])
            self.assertEqual(job['h3_prep']['status'], 'ready')

    def test_unbound_cast_with_dynamic_picture_addition_is_blocked(self):
        job = self.make_job()
        job['shared_setup'] = 'S6＝老人\n白髮老人，深色長袍'
        job['request']['cast_fitting'] = True
        job['segments'][0]['director_plan']['event'] += '\nS6走向門口'
        with self.assertRaisesRegex(ValueError, '新增角色圖'):
            teppan_h3.prepare_all(job, {'guides': {'ref': '/unused'}}, [], lambda *_a: prompt())

    def test_cjk_prose_rejected(self):
        job = self.make_job()
        text = prompt().replace('A person walks toward a door.', '主角走向門。')
        with self.assertRaisesRegex(ValueError, '中文導演描述'):
            teppan_h3.validate_generated(text, job, job['segments'][0])

    def test_extra_shot_rejected(self):
        job = self.make_job()
        with self.assertRaisesRegex(ValueError, '鏡數'):
            teppan_h3.validate_generated(prompt(3), job, job['segments'][0])

    def test_shot_references_outside_headings_are_not_counted(self):
        job = self.make_job()
        text = prompt(action='The actor from [Shot 2] reaches toward a door.')
        text = text.replace('A named actor appears.', 'An actor appears in [Shot 1] and [Shot 2].')
        text = text.replace('Footsteps and soft wind.', '[Shot 2] Footsteps and soft wind.')
        teppan_h3.validate_generated(text, job, job['segments'][0])

    def test_missing_duplicate_and_swapped_shot_headings_rejected(self):
        job = self.make_job()
        swapped = prompt().replace('[Shot 1]', '[Shot 9]').replace('[Shot 2]', '[Shot 1]').replace('[Shot 9]', '[Shot 2]')
        for text in (prompt(1), prompt().replace('[Shot 2]', '[Shot 1]'), swapped):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, '鏡數|Shot 編號'):
                teppan_h3.validate_generated(text, job, job['segments'][0])

    def test_confirmed_unbound_subject_label_is_not_prose(self):
        job = self.make_job()
        job['shared_setup'] = '舊車站；戴帽子的站長；無對白。'
        seg = job['segments'][0]
        seg['director_plan']['event'] += '\n站長走向門口'
        text = prompt().replace('A named actor appears.', '<Subject 1> is 站長, a stationmaster.')
        teppan_h3.validate_generated(text, job, seg)
        with self.assertRaisesRegex(ValueError, '中文導演描述'):
            teppan_h3.validate_generated(text.replace('walks toward', '走向'), job, seg)
        with self.assertRaisesRegex(ValueError, '中文導演描述'):
            teppan_h3.validate_generated(text.replace('站長', '乘客'), job, seg)

    def test_truncated_response_rejected(self):
        with patch.object(teppan_h3.agent, '_json_request',
                          return_value={'choices': [{'finish_reason': 'length',
                                                    'message': {'content': 'subject_definitions:'}}]}):
            with self.assertRaisesRegex(ValueError, '截斷'):
                teppan_h3.rewrite_bonsai({}, 'system', [('text', 'task')], 'x')

    def test_unload_failure_blocks_handoff(self):
        job = self.make_job()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            guide = root / 'guide.md'
            guide.write_text('H3 guide', encoding='utf-8')
            with patch.object(teppan_h3.app, 'job_dir', return_value=root), \
                 patch.object(teppan_h3.app, 'write_state'), \
                 patch.object(teppan_h3.agent, 'ensure_bonsai_warm'), \
                 patch.object(teppan_h3, '_unload_verified',
                              side_effect=RuntimeError('8297 occupied')), \
                 patch('banana_mv.comfy.check_cancelled'):
                with self.assertRaisesRegex(RuntimeError, '8297'):
                    teppan_h3.prepare_all(
                        job, {'guides': {'ref': str(guide)}}, [],
                        lambda *_a, **_k: prompt())


if __name__ == '__main__':
    unittest.main()
