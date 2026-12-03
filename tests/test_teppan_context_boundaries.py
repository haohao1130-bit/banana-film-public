
import unittest
from banana_mv.direction_contract import authored_dialogue, clean_h3_non_shot_dialogue, fix_speaker_tags, validate_authored_dialogue
from film_v2.teppan_storyboard import _authored_segment_hints, build_request
from film_v2.teppan_specs import shooting_settings

class ContextTest(unittest.TestCase):
    def test_discussion_does_not_use_quoted_or_hypothetical_parameters(self):
        s={'resolution':480,'sampling_steps':6,'aspect':'16:9','mode':'chain5','sound_mode':'auto','seconds':10}
        current, chat=shooting_settings(s,'如果改成720P和15秒，構圖會好一點嗎？',discussion=True)
        self.assertTrue(chat)
        self.assertEqual((current['resolution'],current['seconds']),(480,10))
        _,chat=shooting_settings(s,'粗 CUE：西索說「不用寫稿」然後走開。')
        self.assertFalse(chat)

    def test_lock_only_content_spoken_in_the_action_field(self):
        brief='鏡頭 2｜動作：酷洛洛閉嘴肩停，西索用妖艷男聲說「跟得上嗎？」｜運鏡：低角度｜切點：西索說「跟得上嗎？」後切。\n段尾接續：西索說「跟得上嗎？」'
        setup='<Picture 1>＝西索＝S1\n<Picture 2>＝酷洛洛＝S2'
        locks=authored_dialogue(brief,setup)
        self.assertEqual(locks,[dict(line='跟得上嗎？',speaker='西索',role='S1',reference='<Picture 1>')])
        raw='subject_definitions:\n<Subject 1> is 西索 in <Picture 1>.\n<Subject 2> is 酷洛洛 in <Picture 2>.\nsummary:\nDance.\ndetailed_description:\n[Shot 1] <Subject 1> says, <d>[Chinese] 跟得上嗎？</d>'
        fixed,_=fix_speaker_tags(raw,locks,pin_authored_role=True)
        self.assertNotIn('<Subject 1> says, <Subject 1>',fixed)
        validate_authored_dialogue(fixed,locks)

    def test_labeled_cues_stay_in_their_own_windows(self):
        src='同片舞台。第一段西索翻腕。第二段酷洛洛滑步。第三段一起落地。'
        self.assertEqual(_authored_segment_hints(src,3),['西索翻腕。','酷洛洛滑步。','一起落地。'])
        self.assertEqual(_authored_segment_hints('第一段舞步。第三段收尾。',3),[])

    def test_user_dialogue_is_locked_even_when_model_omits_speaker(self):
        plan=dict(version='test', story='第一段西索說「跟得上嗎？」。第二段酷洛洛說「你慢了。」',
                  windows=[dict(start=0,end=6),dict(start=6,end=12)],
                  settings=dict(sound_mode='dialogue', kitchen_shared_setup='@圖片1＝西索＝S1\n@圖片2＝酷洛洛＝S2'),
                  acts=[dict(title='起勢',shots=[dict(action='有人開口',camera='中景',cut='0-6')],ending='停住'),
                        dict(title='回擊',shots=[dict(action='有人口播',camera='近景',cut='0-6')],ending='收勢')])
        menu=build_request(plan)['kitchen_menu']
        self.assertIn('指定對白：S1：「跟得上嗎？」',menu)
        self.assertIn('指定對白：S2：「你慢了。」',menu)
        self.assertEqual(menu.index('指定對白：S1') < menu.index('指定對白：S2'), True)

    def test_summary_does_not_repeat_a_line_before_its_shot(self):
        cue = '<Subject 2> (S2) says, <d>[Chinese] 你慢了。</d>'
        src = 'summary:\n'+cue+'\ndetailed_description:\n[Shot 1] '+cue+'\noverall_soundscape:\n'+cue
        cooked = clean_h3_non_shot_dialogue(src)
        self.assertEqual(cooked.count('<d>'),1)
        self.assertIn('[Shot 1] '+cue,cooked)
