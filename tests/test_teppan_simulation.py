
from pathlib import Path
import tempfile, threading, unittest
from unittest.mock import patch
from banana_mv import film, server as app
from film_v2 import teppan_storyboard as board, teppan_h3

class SimulationTests(unittest.TestCase):
    def test_ready_simulation_refuses_formal_cook(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)
            row=dict(version='correct',prompt_test=True,settings={},acts=[],windows=[])
            board._write(path,'table01',dict(state='ready',current=row,history=[]))
            with self.assertRaisesRegex(ValueError, '試寫分鏡'):
                board.cook(path,dict(table='table01',version='correct'),lambda *_: self.fail('called renderer'))

    def test_worker_simulates_dependencies_without_comfy_or_video(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)
            segs=[dict(index=i,status='waiting',director_plan={'event':'同個舞台繼續跳舞'}) for i in range(3)]
            job=dict(id='test',prompt_test=True,request={'mode':'chain5'},segments=segs)
            log=[]
            def prepare(job,cfg,originals,writer):
                for i in range(3):
                    (path/f'{i:02d}_prompt_v1.txt').write_text(f'prepared {i}',encoding='utf-8')
            trap=AssertionError('production side effect')
            self.assertTrue(app.GPU_LOCK.acquire(False))
            with patch.object(app,'job_dir',return_value=path), patch.object(app,'write_state',side_effect=lambda j: log.append(j['status'])), \
                 patch.object(app,'emergency_config',side_effect=trap),patch.object(app.backend,'comfy',side_effect=trap), \
                 patch.object(app.backend,'queue_prompt',side_effect=trap),patch.object(app,'assemble',side_effect=trap), \
                 patch.object(teppan_h3,'prepare_all',side_effect=prepare):
                film.worker(job,{},[])
            self.assertEqual(log[-1],'simulation_ready')
            self.assertEqual([s['simulated_render']['previous_act'] for s in segs],[None,1,2])
            self.assertTrue(all(not s['simulated_render']['h3_submitted'] and s['status']=='waiting' for s in segs))
            self.assertFalse(list(path.glob('*.mp4')))
            self.assertFalse(app.GPU_LOCK.locked())

    def test_test_mode_builds_all_windows_and_launches_dry_run(self):
        class Inline:
            def __init__(self,target,args,daemon):self.fn,self.args=target,args
            def start(self):self.fn(*self.args)
        def reply(sys,ctx):
            if 'beats（' in sys:
                return {'outline':'空舞台上兩人對舞','beats':['互嗆','滑步','同拍']}
            return dict(title='舞步',shots=[dict(action='兩人換位',camera='中景',cut='本段六秒')],ending='並肩')
        with tempfile.TemporaryDirectory() as d, patch.object(board.threading,'Thread',Inline), \
             patch.object(board,'_ask',side_effect=reply),patch.object(board.agent,'ensure_bonsai_warm'), \
             patch.object(board,'_start_simulation_locked') as launch:
            path=Path(d)
            req=dict(action='start',table='table01',story='兩個人在舞台上對舞',prompt_test=True,
                     settings=dict(max_seconds=18,segment_seconds=6,kitchen_shared_setup='空舞台',image_slots=[None]*9))
            result=board.begin(path,req,threading.Lock())
            self.assertEqual(result['state'],'ready')
            self.assertEqual(result['current']['windows'],[{'start':0,'end':6},{'start':6,'end':12},{'start':12,'end':18}])
            self.assertEqual(len(result['current']['acts']),3)
            launch.assert_called_once()
