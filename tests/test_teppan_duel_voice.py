
import unittest
from banana_mv.direction_contract import authored_dialogue, fix_speaker_tags, validate_authored_dialogue
from film_v2.teppan_storyboard import _parse_authored_draft, timeline

SETUP = '<Picture 1>＝西索＝S1\n<Picture 2>＝酷洛洛＝S2\nS1＝妖艷男聲\nS2＝低沉男聲'
PREFIX = ('subject_definitions:\n<Subject 1> is 西索 in <Picture 1>.\n'
          '<Subject 2> is 酷洛洛 in <Picture 2>.\nsummary:\nDance duel.\n'
          'detailed_description:\n[Shot 1] ')

class TeppanDuelVoice(unittest.TestCase):
    def test_voice_locks_recover_simplified_speech(self):
        locks = authored_dialogue('西索开口：「那就一起。」', SETUP)
        self.assertEqual([(line['speaker'], line['role']) for line in locks], [('西索','S1')])
        text, repaired = fix_speaker_tags(PREFIX + '西索 says, <d>[Chinese] 那就一起。</d>', locks, pin_authored_role=True)
        self.assertEqual(repaired, ['那就一起。'])
        self.assertIn('<Subject 1> (S1) says, <d>', text)
        validate_authored_dialogue(text, locks)

    def test_same_actor_wrong_tag_uses_pinned_role(self):
        locks = authored_dialogue('酷洛洛開口：「你慢了。」', SETUP)
        text, repaired = fix_speaker_tags(PREFIX + '酷洛洛 (S1) says, <d>[Chinese] 你慢了。</d>', locks, pin_authored_role=True)
        self.assertNotIn('(S1)', text)
        self.assertIn('<Subject 2> (S2) says, <d>', text)
        validate_authored_dialogue(text, locks)

    def test_next_stage_does_not_add_a_phantom_shot_for_unquoted_voice_line(self):
        story = '【00:00 - 00:06】起勢\n00:00-00:06｜中景：酷洛洛向前滑步。\nS2：你慢了。'
        _, _, acts = _parse_authored_draft(story, timeline(6, 6))
        shots = acts[0]['shots']
        self.assertEqual(len(shots), 1)
        self.assertEqual(shots[0]['action'],'酷洛洛向前滑步。S2：「你慢了。」')
        self.assertEqual(authored_dialogue(shots[0]['action'], SETUP)[0]['role'],'S2')
