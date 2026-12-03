import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from film_v2 import teppan_storyboard as board, teppan_notebook as notes, teppan_drama as drama


class NotebookTest(unittest.TestCase):
    def test_saved_notes_survive_and_reach_native_prompt(self):
        coat = 'The red coat hangs on the stage-left chair back.'
        glove = 'Chrollo wears the sole silver glove on his left hand; Hisoka has bare hands.'
        one = notes.entry({'red coat': 'Hisoka wears the red coat.'}, {'red coat': coat})
        two = notes.entry(one['end'], {'silver glove': glove})
        three = notes.entry(two['end'], {})
        self.assertEqual(three['end'], {'red coat': coat, 'silver glove': glove})
        plan = {'version':'fixture','settings':{'kitchen_shared_setup':'','sound_mode':'dialogue'},
                'windows':board.timeline(18,6),'acts':[
                    dict(title='Act',shots=[dict(action='Dance',camera='Wide',cut='0-6')],ending='Done',continuity=n)
                    for n in (one,two,three)]}
        req=board.build_request(plan)
        self.assertNotIn(coat,req['kitchen_menu'])
        segments=[{} for _ in plan['windows']]
        notes.assign_segments(segments,req['storyboard_continuity'])
        restored=segments[2]['physical_continuity']
        self.assertEqual(restored, three)
        with self.assertRaises(ValueError):
            notes.assign_segments(segments,[])
        native=('subject_definitions:\nHisoka, appearance and costume exactly as in <Picture 2>.\n'
                'detailed_description:\n[Shot 1] Dance.\noverall_soundscape:\nQuiet.')
        imprinted=notes.imprint(native,restored)
        self.assertIn('identity matches <Picture 2>',imprinted)
        self.assertIn(coat,imprinted)
        self.assertIn(glove,imprinted)
        self.assertEqual(notes.imprint(native,None),native)
        with self.assertRaises(ValueError):
            notes.entry({}, {'coat': '<Picture 1>'})

    def test_scoped_revision_repairs_only_downstream(self):
        lock = threading.Lock()
        initial = {'coat': 'Hisoka wears the red coat.', 'glove': 'Hisoka wears the glove on his right hand.'}
        coat = 'The red coat hangs on the stage-left chair back.'
        moved = 'Chrollo wears the glove on his left hand.'
        calls=[]
        def act(text, delta):
            return dict(title='Scene',shots=[dict(action=text,camera='Wide',cut='0-6')],ending=text,
                        continuity_changes=delta)
        def llm(sys, ctx):
            if sys.startswith('你是場記稽核員'):
                return dict(opening_conflict='',continuity_changes=ctx['proposed_changes'])
            if 'beats（' in sys:
                self.assertIn(drama.OUTLINE, sys)
                return dict(outline='dance',beats=['A','B','C'],continuity_start=initial,
                            stage_anchor='Hisoka stands on the stage-left mark.')
            if sys.startswith('修訂指定 ACT'):
                return act('Hisoka keeps it',{})
            if sys.startswith('只修訂與新場記衝突'):
                calls.append(ctx['window']['start'])
                self.assertEqual(ctx['incoming_continuity']['glove'],initial['glove'])
                return act('Hisoka snaps with the glove',{})
            n=ctx['window']['start']
            self.assertIn(drama.ACT,sys)
            self.assertEqual(ctx['stage_anchor'],'Hisoka stands on the stage-left mark.')
            if n:
                self.assertEqual(ctx['incoming_continuity']['coat'],coat)
            return (act('Coat moves',{'coat':coat}) if n==0 else
                    act('Glove moves',{'glove':moved}) if n==6 else act('Chrollo snaps',{}))

        class Worker:
            def __init__(self,target,args,daemon):
                self.target,self.args=target,args
            def start(self):
                self.target(*self.args)
        conf=dict(max_seconds=18,segment_seconds=6,image_slots=[],kitchen_shared_setup='')
        with tempfile.TemporaryDirectory() as d, patch.object(board.threading,'Thread',Worker), \
                patch.object(board.agent,'ensure_bonsai_warm'), patch.object(board.agent,'resolve_slot_images',return_value=[]), \
                patch.object(board,'_ask',llm):
            root=Path(d)
            a=board.begin(root,dict(action='start',table='fixture',story='Dance',settings=conf), lock)
            v=a['current']['version']
            old=board.begin(root,dict(action='prepare',table='fixture',version=v),lock)
            self.assertEqual(old['state'],'ready')
            req=board.build_request(old['current'])
            self.assertEqual(req['teppan_drama_card'],drama.VERSION)
            self.assertEqual(req['teppan_stage_anchor'],'Hisoka stands on the stage-left mark.')
            self.assertNotIn(drama.OUTLINE,req['kitchen_menu'])
            self.assertNotIn(drama.ACT,req['kitchen_menu'])
            self.assertLess(len(drama.OUTLINE)+len(drama.ACT),360)
            self.assertEqual(len(drama.anchor('A'*700)),drama.ANCHOR_MAX)
            self.assertEqual(old['current']['acts'][2]['continuity']['start']['glove'],moved)
            new=board.begin(root,dict(action='revise',table='fixture',version=v,act=1,shot=None,
                                     instruction='Glove never leaves Hisoka'),lock)
            self.assertEqual(new['state'],'ready')
            self.assertEqual(calls,[12])
            self.assertEqual(new['current']['acts'][0],old['current']['acts'][0])
            self.assertEqual(new['history'][-1]['acts'],old['current']['acts'])
            new_last=new['current']['acts'][2]
            self.assertEqual(new_last['continuity']['start']['glove'],initial['glove'])
            self.assertEqual(new_last['continuity']['end']['coat'],coat)
            self.assertEqual(new_last['shots'][0]['action'],'Hisoka snaps with the glove')


    def test_audit_catches_missing_in_progress_prop_and_rejects_conflict(self):
        start = {'banana': 'The banana lies on the red velvet cushion.'}
        holding = 'The inked banana is held in the clamp, above the still unstamped document.'
        act = {'title':'Seal', 'ending':'The banana has ink but has not touched the paper.',
               'shots':[{'action':'The clerk holds the inked banana in the clamp.'}]}
        board._record(act, start)
        with patch.object(board, '_ask', return_value={'opening_conflict':'','continuity_changes':{'banana':holding}}):
            result = board._audit_handoff(act,start)
        self.assertEqual(result['continuity']['end']['banana'],holding)
        with patch.object(board, '_ask', return_value={'opening_conflict':'The opening wrongly resets the banana to its cushion.','continuity_changes':{}}):
            with self.assertRaisesRegex(ValueError, '跨段接縫'):
                board._audit_handoff(act,start)
        def make(feedback):
            if not feedback:
                raise ValueError('state conflict')
            return feedback
        self.assertEqual(board._retry_handoff(make), 'state conflict')
