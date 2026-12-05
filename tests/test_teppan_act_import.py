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

    def test_natural_script_import_reaches_the_27b_payload(self):
        import json
        from banana_mv import film, film_kitchen
        from film_v2 import teppan_h3

        cast = ('【固定角色設定】\n老爺爺：灰袍\n老奶奶：圍裙\n小女孩：紅衣\n座敷童子：短髮\n'
                '村長：木杖\n鄰居：草帽\n旅人：斗笠')
        first = ('畫面：老爺爺看向門口。\n小女孩（輕聲）：有人……可以給我一點吃的嗎？\n'
                 '座敷童子低聲說：\n「我來幫忙。」\nBGM：木笛\nSFX：風聲')
        source = '座敷童子的福報飯\n片長：180 秒\n' + cast + '\n'
        for i in range(18):
            start, end = i * 10, (i + 1) * 10
            source += (('第一幕：相遇\n' if not i else '')
                       + f'片段{i+1:02d}（{start//60:02d}:{start%60:02d}～{end//60:02d}:{end%60:02d}）\n'
                       + (first if not i else '老爺爺準備晚飯。') + '\n')
        source += '【全片AI影片生成限制】\n3D 動畫。'
        settings = dict(aspect='9:16', width=480, image_slots=[None]*9, mode='chain5', sound_mode='auto')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = board.begin(root, dict(action='import_script', table='table01',
                                 story=source, settings=settings), threading.Lock())
            current = result['current']
            shared = current['settings']['kitchen_shared_setup']
            self.assertEqual(current['windows'], board.timeline(180, 10))
            self.assertIn(cast, shared)
            self.assertIn('3D 動畫。', shared)
            self.assertNotIn('第一幕', shared)
            shot = current['acts'][0]['shots'][0]
            self.assertEqual(shot['action'], first)
            self.assertEqual(shot['cut'], '00:00–00:10（段內）')
            self.assertEqual(shot['spoken'], [
                {'name': '小女孩', 'delivery': '輕聲', 'line': '有人……可以給我一點吃的嗎？'},
                {'name': '座敷童子', 'delivery': '低聲說', 'line': '我來幫忙。'},
            ])
            request = board.build_request(current)
            request.update(fixed_reference_version=1, target_seconds=180, target_is_exact=True,
                           timeline_tolerance=0, h3_validation_version=1, visual_style='真人電影',
                           intensity='normal', rewrite_retries=0, genres=[], production='film')
            plan = film_kitchen.authored_act_plan(request, request['kitchen_menu'], shared, 0, '座敷童子')
            job = dict(plan, request=request, kitchen={}, id='fixture')
            guide = root / 'guide.md'
            guide.write_text('H3 guide', encoding='utf-8')
            h3 = ('subject_definitions:\n<Subject 1> is 小女孩, a young girl.\n'
                  '<Subject 2> is 座敷童子, a guest.\nsummary:\nTwo guests at a door.\n'
                  'retention_analysis:\nKeep their appearances consistent.\n'
                  'detailed_description:\n[Shot 1] <Subject 1> (S1) whispers, <d>[Chinese] 有人……可以給我一點吃的嗎？</d>. '
                  '<Subject 2> (S2) murmurs, <d>[Chinese] 我來幫忙。</d>.\n'
                  'overall_soundscape:\nWind.\nnon_diegetic_music:\nWooden flute.')
            def response(_endpoint, payload, **_kwargs):
                task = json.loads(payload['messages'][1]['content'][0]['text'])
                self.assertEqual(task['seconds'], 10)
                self.assertEqual(task['style'], '3D 動畫')
                self.assertEqual(task['fixed_reference_settings'],
                                 '【固定角色設定】\n老爺爺：灰袍\n小女孩：紅衣\n座敷童子：短髮\n\n'
                                 '【全片AI影片生成限制】\n3D 動畫。')
                self.assertEqual(task['authored_named_dialogue'], shot['spoken'])
                self.assertIn('BGM：木笛\nSFX：風聲', task['current_clip_commission'])
                return {'choices': [{'message': {'content': h3}}]}

            with patch.object(teppan_h3.agent, '_json_request', side_effect=response):
                result = film.write_prompt({'guides': {'ref': str(guide)}}, job, plan['segments'][0], [],
                                           dest=root, model_writer=teppan_h3.rewrite_bonsai)
            self.assertIn('<d>[Chinese] 有人……可以給我一點吃的嗎？</d>', result)
            for invalid in (result.replace('有人……', '有人…'), result.replace('<Subject 1> (S1)', '<Subject 2> (S2)')):
                with self.assertRaisesRegex(ValueError, '具名台詞'):
                    teppan_h3.validate_generated(invalid, job, plan['segments'][0])

    def test_act_three_wire_keeps_authored_voices_and_picture_ordinals(self):
        import json
        from PIL import Image
        from banana_mv import film, film_kitchen
        from film_v2 import teppan_h3

        names = ['小巫', '木匠', '店主', '村長', '鄰居', '老爺爺', '小女孩']
        cast = '\n'.join(f'<Picture {i+1}>={name}=S{i}\nS{i} {name}：角色衣著{i}。'
                         for i, name in enumerate(names, 1))
        shared = f'【固定角色設定】\n{cast}\n【場景】\n<Picture 1>=廚房\n道具：陶鍋\n【全片AI影片生成限制】\n3D 動畫。'
        lines = ('S6：「小巫今天沒有來。」', 'S7：「我來幫忙。」')
        action = '幕外 S7 回答。\nS6 端起陶鍋。\n' + '\n'.join(lines)
        source = 'ACT01｜00:00–00:10\n下雨。\nACT02｜00:10–00:20\n門開了。\nACT03｜00:20–00:30\n' + action
        settings = dict(aspect='9:16', width=480, segment_seconds=10, max_seconds=30, visual_style='真人電影', mode='chain', sound_mode='auto')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            windows, acts = parse(source, 15)
            req = board.build_request(dict(story=source, windows=windows, acts=acts, version='a'*32,
                                     imported_script=True, settings=dict(settings, kitchen_shared_setup=shared)))
            self.assertEqual(req['visual_style'], '動畫')
            req.update(visual_style='真人電影', authored_act_commissions=True, fixed_reference_version=1, target_seconds=30, target_is_exact=True,
                       timeline_tolerance=0, h3_validation_version=1, intensity='normal', rewrite_retries=0,
                       genres=[], production='film')
            plan = film_kitchen.authored_act_plan(req, req['kitchen_menu'], shared, 8, 'ACT03')
            paths = []
            for index in range(8):
                image = root / f'{index}.png'
                Image.new('RGB', (8, 8)).save(image)
                paths.append(image)
            seg = plan['segments'][2]
            self.assertEqual((seg['start'], seg['seconds']), (20, 10))
            guide = root / 'VIDEO_PROMPT_WRITING_GUIDE_ref_en.md'
            guide.write_text('Number voices in speaking order (S1), (S2). Example: <Subject 2> (S1).',
                             encoding='utf-8')
            h3 = ('subject_definitions:\n<Subject 1> is 老爺爺, <Picture 8>.\n'
                  '<Subject 2> is 小女孩, <Picture 9>.\nsummary:\nA grandfather lifts a clay pot.\n'
                  'retention_analysis:\nKeep both identities.\n'
                  'detailed_description:\n[Shot 1] <Subject 1> (S6) says, <d>[Chinese] 小巫今天沒有來。</d>. '
                  '<Subject 2> (S7) replies, <d>[Chinese] 我來幫忙。</d>.\n'
                  'overall_soundscape:\nQuiet kitchen.\nnon_diegetic_music:\nN/A.')
            def response(_endpoint, payload, **_kwargs):
                system, user = payload['messages']
                self.assertNotIn('Number voices in speaking order', system['content'])
                self.assertNotIn('<Subject 2> (S1)', system['content'])
                task = json.loads(user['content'][0]['text'])
                self.assertEqual(task['style'], '3D 動畫')
                self.assertEqual(task['seconds'], 10)
                self.assertIn('原稿未指定鏡頭或切點', task['current_clip_commission'])
                self.assertIn('幕外 S7 回答', task['current_clip_commission'])
                fixed = task['fixed_reference_settings']
                for text in ('<Picture 8>=老爺爺=S6', '<Picture 9>=小女孩=S7', '角色衣著6', '角色衣著7',
                             '<Picture 2>=廚房', '道具：陶鍋', '3D 動畫'):
                    self.assertIn(text, fixed)
                for i, name in enumerate(names[:5], 1):
                    self.assertNotIn(name, fixed)
                    self.assertNotIn(f'角色衣著{i}', fixed)
                self.assertEqual([item['text'] for item in user['content'][1:] if item['type'] == 'text'],
                                 ['<Picture 2>:', '<Picture 8>:', '<Picture 9>:'])
                self.assertEqual([(lock['role'], lock['reference'], lock['line']) for lock in task['authored_dialogue']],
                                 [('S6', '<Picture 8>', '小巫今天沒有來。'), ('S7', '<Picture 9>', '我來幫忙。')])
                return {'choices': [{'message': {'content': h3}}]}
            with patch.object(teppan_h3.agent, '_json_request', side_effect=response):
                film.write_prompt({'guides': {'ref': str(guide)}}, dict(plan, request=req, kitchen={'dishes': []}),
                                  seg, paths, dest=root, deferred_tail=True, model_writer=teppan_h3.rewrite_bonsai)

    def test_external_gpt_titles_clocks_local_shots_and_audio(self):
        def clock(t):
            return f'{t // 60:02d}:{t % 60:02d}'
        script = '\n'.join(
            f'━━━━━━━━━━\n【ACT{i:02d}｜自訂標題{i}】\n{clock((i-1)*10)}－{clock(i*10)}\n━━━━━━━━━━\n'
            '出場角色：S7\n場景：門邊。\n\n鏡頭01｜0.0－2.5秒\n窗內燈火晃動。\n'
            '鏡頭02｜2.5－10.0秒\n人物走到門口。\nAudio：\n'
            f'[S7｜語速偏慢、\n帶期待]\n「這是我的第{i}句話。」\n'
            '銜接：\n停在震動的木門。\n'
            for i in range(1, 19)
        ) + '\n━━━━━━━━━━\n【全片AI影片生成限制】\n━━━━━━━━━━\n統一聲線。\n【本集核心精神】\n分享。'
        source = dict(action='import_script', table='table01', story=script, preview=True,
                      settings=dict(aspect='9:16', width=480, kitchen_shared_setup='固定場景。',
                                    image_slots=[None]*9, fixed_segment_seconds=10))
        with tempfile.TemporaryDirectory() as folder, patch.object(board, '_start_simulation_locked') as prep:
            result = board.begin(Path(folder), source, threading.Lock())
            current = result['current']
            self.assertEqual(current['windows'], board.timeline(180, 10))
            self.assertEqual(len(current['acts']), 18)
            self.assertEqual(current['acts'][0]['title'], '自訂標題1')
            self.assertIn('場景：門邊。', current['acts'][0]['shots'][0]['action'])
            shot = current['acts'][-1]['shots'][1]
            self.assertEqual(shot['cut'], '00:02.5–00:10（段內）')
            self.assertEqual(shot['spoken'], [{'role':'S7','line':'這是我的第18句話。'}])
            self.assertNotIn('統一聲線', shot['action'])
            self.assertEqual(current['acts'][-1]['ending'], '停在震動的木門。')
            self.assertIn('統一聲線', current['settings']['kitchen_shared_setup'])
            self.assertNotIn('job_id', current)
            self.assertTrue(prep.call_args.kwargs['preview'])

    def test_bare_timecodes_and_prose_only_acts(self):
        source = ('ACT01｜下雨\n00:00－00:10\n出場：S1\n'
                  '00:00－00:03.5\n雨打在玻璃窗。\n'
                  '00:03.5－00:10\nS1：「等雨停。」\n'
                  'ACT02｜00:10–00:20\nS1把傘遞給鄰居，自己留在屋簷下。')
        w, acts = parse(source, 15)
        self.assertEqual(w, board.timeline(20, 10))
        self.assertEqual(acts[0]['shots'][1]['cut'], '00:03.5–00:10（段內）')
        self.assertEqual(acts[0]['shots'][1]['spoken'], [{'role':'S1','line':'等雨停。'}])
        self.assertTrue(acts[1]['script_only'])
        req = board.build_request(dict(story=source, windows=w, acts=acts, version='a'*32,
                         imported_script=True, settings=dict(kitchen_shared_setup='', sound_mode='auto')))
        last = req['kitchen_menu'].split('【0:10 - 0:20】', 1)[1]
        self.assertIn('原稿未指定鏡頭或切點', last)
        self.assertNotIn('鏡頭 1｜', last)

    def test_standalone_timed_shots_use_the_authored_import(self):
        story = ('【SHOT 01｜00:00–00:02.5】\n西索握住鋼管。\n'
                 'SHOT 02 (00:02.5–00:06)\n西索向上爬。')
        settings = dict(aspect='9:16', width=576, image_slots=[None]*9)
        with tempfile.TemporaryDirectory() as directory:
            result = board.begin(Path(directory), dict(action='import_script', table='table01',
                                 story=story, settings=settings), threading.Lock())
        current = result['current']
        self.assertEqual(current['story'], story)
        self.assertEqual(current['windows'], [{'start': 0, 'end': 6}])
        self.assertEqual([shot['cut'] for shot in current['acts'][0]['shots']],
                         ['00:00–00:02.5（段內）', '00:02.5–00:06（段內）'])
        commission = board.build_request(current)['kitchen_menu']
        prompt = ('detailed_description:\n[Shot 1] A\n[Shot 2] At 00:04.000, B\n'
                  'overall_soundscape:\nQuiet.')
        self.assertIn('[Shot 2] At 00:02.500, B', pin_imported_cuts(prompt, commission))

    def test_h3_uses_authored_cut_starts(self):
        commission = '鏡頭 1｜動作：A｜運鏡：B｜切點：00:00–00:03（段內）\n鏡頭 2｜動作：C｜運鏡：D｜切點：00:03–00:06（段內）'
        prompt = 'detailed_description:\n[Shot 1] A\n[Shot 2] At 00:04.000, B\noverall_soundscape:\nQuiet.'
        self.assertIn('[Shot 2] At 00:03.000, B', pin_imported_cuts(prompt, commission))

    def test_reference_free_dialogue_does_not_allow_new_words(self):
        from film_v2.teppan_h3 import _validate_scripted_text_dialogue as validate
        event = '鏡頭 2｜動作：NPC1（自然男童聲）：「你還好嗎？」｜運鏡：近景'
        validate('<d>你還好嗎？</d>', event, [], 'dialogue')
        with self.assertRaisesRegex(ValueError, '未經指定'):
            validate('<d>你還好嗎？我來幫你。</d>', event, [], 'dialogue')
        with self.assertRaisesRegex(ValueError, '漏掉'):
            validate('', event, [], 'dialogue')
        with self.assertRaisesRegex(ValueError, '未經指定'):
            validate('<d>你還好嗎？</d>', event, [], 'ambient')

    def test_plain_act_does_not_force_one_shot(self):
        from film_v2 import teppan_h3
        seg = {'director_plan':{'event':'當段劇情（原稿未指定鏡頭或切點，依動作與台詞安排分鏡）：\n人物推開門。'},'seconds':10}
        prompt='detailed_description:\n[Shot 1] A door moves.\n[Shot 2] A woman reacts.\noverall_soundscape:\nSilence.'
        with patch.object(teppan_h3, 'validate_h3_sections'), patch('banana_mv.film.validate_film_format'):
            teppan_h3.validate_generated(prompt, {'request':{'sound_mode':'auto'}}, seg, [])

    def test_chain_validation_uses_writer_picture_namespace(self):
        seg = {'index': 1, 'director_plan': {'event': '鏡頭 1｜動作：他開口｜運鏡：近景｜切點：0秒\n指定對白：S1：「先吃兩串吧？」'}}
        job = {'request': {'mode': 'chain', 'sound_mode': 'dialogue'}, 'shared_setup': '<Picture 1>＝楊過＝S1'}
        self.assertEqual(_locked_lines(job, seg)[0]['reference'], '<Picture 2>')
        self.assertEqual(_locked_lines(job, dict(seg,index=0))[0]['reference'], '<Picture 1>')
        job['request']['mode'] = 'chain5'
        self.assertEqual(_locked_lines(job, seg)[0]['reference'], '<Picture 1>')
