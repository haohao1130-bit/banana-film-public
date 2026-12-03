import json
import unittest
from unittest.mock import patch
from film_v2 import teppan_agent as agent
from film_v2.teppan_specs import shooting_settings, shooting_context, finalize_chat

BASE=dict(resolution=480, sampling_steps=6, aspect='16:9', sound_mode='auto',
          mode='chain',seconds=6,locked=False)
def draft(*windows,extra=''):
    return '完成了\n\n'+'\x60'*3+'draft\n【規格】：999p, 4:5, 999s (999s/段), 2 步\n'+'\n'.join(w+' 試片\n0:00-0:03 車窗上的雨滴往下滑，鏡頭平視靠近水滴。\n0:03-0:06 公車停穩，乘客抬頭看窗外，定鏡。' for w in windows)+'\n'+extra+'\n'+'\x60'*3

class Specs(unittest.TestCase):
    def test_01_compares_recorded_defaults_and_explicit_settings(self):
        cases=[
          ('交稿',{},'sampling_steps',6), ('交稿',{'sampling_steps':8},'sampling_steps',8),
          ('改成 8 步',{},'sampling_steps',8), ('改成 6 步',{'sampling_steps':8},'sampling_steps',6),
          ('拍直的',{},'aspect','9:16'), ('拍橫的',{'aspect':'9:16'},'aspect','16:9'),
          ('改成 4:5',{},'aspect','4:5'), ('改成 1:1',{},'aspect','1:1'),
          ('用 720P',{},'resolution',720), ('用 720P',{},'segment_seconds',10),
          ('改成 480P',{'resolution':720},'resolution',480),
          ('只留環境音',{},'sound_mode','ambient'), ('不要對白',{},'sound_mode','ambient'),
          ('角色往前走 2 步再停下',{},'sampling_steps',6),
          ('480p 6秒 8步',{},'sampling_steps',8),
          ('加入對白',{},'sound_mode','dialogue'), ('用末五幀',{},'mode','chain5'),
          ('用首尾幀',{'mode':'chain5'},'mode','chain'), ('改成 20 秒',{},'seconds',20),
          ('全片 20 秒，每段最多 10 秒',{},'segment_seconds',10),
          ('你覺得 8 步如何？',{},'sampling_steps',6),
          ('先聊，不要出稿。改成 8 步之後會怎樣',{},'sampling_steps',6),
        ]
        for msg,override,key,value in cases:
            with self.subTest(msg=msg,override=override):
                actual,only=shooting_settings({**BASE,**override},msg)
                self.assertEqual(actual[key],value)
    def test_02_conflicts_hold_instead_of_faking_values(self):
        for msg,override in [
            ('用 720P，每段 15 秒',{}), ('改成 2 步',{}), ('改成 1080P',{}),
            ('改成 21:9',{}), ('全片 4 秒',{}), ('全片 30.5 秒',{}),
            ('全片 301 秒',{}), ('全片 25 秒，每段 6 秒',{}),
            ('拍直的，16:9',{}), ('全片 8 秒，改成 12 秒',{}),
            ('改成 8 步',{'locked':True}), ('交稿',{'sampling_steps':True}),
        ]:
            with self.subTest(msg=msg,override=override), self.assertRaises(ValueError):
                shooting_settings({**BASE,**override},msg)
    def test_03_four_generated_deliveries(self):
        spec,_=shooting_settings(BASE,'現在交稿')
        msg,status,fields=finalize_chat(draft('【00:00-00:06】'),spec,False,[])
        self.assertEqual(status,'draft')
        self.assertIn('480p, 16:9, 6s (15s/段), 6 步',msg)
        self.assertNotIn('999',msg)
        noisy = draft('【00:00-00:06】').replace('【規格】','【规格】').replace('【00:00','【共同设定】：車窗玻璃\n【00:00')
        clean,status,_=finalize_chat(noisy,spec,False,[])
        self.assertEqual(status,'draft')
        self.assertEqual(clean.count('【規格】'),1)
        self.assertNotIn('【规格】',clean)
        self.assertIn('【共同設定】',clean)
        self.assertEqual(fields['total_seconds'],6)
        for w in ['【00:00-00:10】','【00:01-00:06】','【00:00-00:05】']:
            with self.subTest(window=w):
                self.assertEqual(finalize_chat(draft(w),spec,False,[])[1:],
                                 ('clarify',None))
        self.assertEqual(finalize_chat(draft('【00:00-00:06】',extra='從 @圖片2 取材'),spec,False,[True,None])[1],
                         'clarify')
        self.assertEqual(finalize_chat(draft('【00:00-00:06】',extra='從 @圖片2 取材'),spec,False,[None,True])[1],
                         'draft')
        self.assertEqual(finalize_chat(draft('【00:00-00:06】'),spec,True,[])[1:],
                         ('chat',None))
        self.assertEqual(finalize_chat('@KEEP_PROMPT',spec,True,[])[1:],
                         ('chat',None))
        self.assertEqual(finalize_chat('普通聊天，不動上一版。',spec,False,[]),
                         ('普通聊天，不動上一版。','chat',None))
        self.assertEqual(finalize_chat('交稿\n'+'\x60'*3+'draft\n【00:00-00:06】',spec,False,[])[1:],
                         ('clarify',None))
    def test_bracketed_inner_timecodes_are_not_new_acts(self):
        spec,_=shooting_settings(BASE,'現在交稿')
        text=draft('【00:00-00:06】').replace('0:00-0:03','【00:00-00:03】').replace('0:03-0:06','【00:03-00:06】')
        result,status,_=finalize_chat(text,spec,False,[])
        self.assertEqual(status,'draft')
        self.assertIn('[00:03-00:06]',result)
        self.assertEqual(finalize_chat(text.replace('03-00:06','03-00:07'),spec,False,[])[1],'clarify')

    def test_fixed_segment_selector_preserves_multiple_acts(self):
        from film_v2.teppan_storyboard import timeline
        for cap in (5, 10, 15):
            def clock(t):
                return f'{t//60:02d}:{t%60:02d}'
            spec, _ = shooting_settings({**BASE, 'seconds':'auto', 'segment_seconds':cap,
                                          'fixed_segment_seconds':cap}, '交稿')
            candidates = draft(*(f'【{clock(i*cap)}-{clock((i+1)*cap)}】' for i in range(3)))
            # Two nested shots remain shots, not extra ACT headers.
            candidates = candidates.replace('0:00-0:03', '第一鏡') if cap == 5 else candidates
            _, state, fields = finalize_chat(candidates, spec, False, [])
            self.assertEqual(state, 'draft', cap)
            self.assertEqual(fields['total_seconds'], cap * 3)
            self.assertEqual(fields['fixed_segment_seconds'], cap)
        self.assertEqual(len(timeline(300, 5)), 60)

    def test_04_api_multiturn_baseline_replay(self):
        request={'shooting':{**BASE,'aspect':'4:5'},'history':[
            {'role':'user','content':'雨夜公車，先聊。'},
            {'role':'assistant','content':'先從車窗拍。'},
            {'role':'user','content':'照這桌設定交稿，不要開拍。'},
        ], 'draft':'上一稿', 'image_slots':[]}
        model={'reply':draft('【00:00-00:06】'),'summary':'保留設定','removed_turns':0}
        with patch.object(agent,'chat',return_value=model) as call:
            r=agent.kitchen_chat(request)
            self.assertEqual(r['draft_status'],'draft')
            self.assertEqual(r['shooting']['sampling_steps'],6)
            self.assertIn('480p, 4:5',r['reply'])
            data=json.loads(call.call_args.kwargs['kitchen_setup'])
            self.assertEqual(data['當前待開炒稿'],'上一稿')
            self.assertEqual(data['經驗證的拍攝規格']['sampling_steps'],6)
            self.assertEqual(data['從程式取得的分段時間表'],['【00:00 - 00:06】'])
        request['history'][-1]['content']='改 720P，每段 15 秒'
        with patch.object(agent,'chat') as call:
            r=agent.kitchen_chat(request)
            self.assertEqual(r['draft_status'],'clarify')
            self.assertIsNone(r['shooting'])
            call.assert_not_called()
