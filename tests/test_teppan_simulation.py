
from pathlib import Path
import copy, hashlib, json, tempfile, threading, unittest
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

    def test_resume_reuses_same_job_and_skips_completed_prompt_files(self):
        class Inline:
            def __init__(self, target, args, daemon): self.fn, self.args = target, args
            def start(self): self.fn(*self.args)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            guide = root/'guide.txt'
            guide.write_text('staging guide', encoding='utf-8')
            req = dict(teppan_h3_27b=True, storyboard_version='correct', mode='chain',
                       sound_mode='auto', visual_style='真人電影', intensity='normal')
            segs = [dict(index=i, status='waiting', seconds=10, frames=240, model_frames=243,
                         director_plan={'event':f'Approved act {i}'}) for i in range(5)]
            job = dict(id='checkpoint01',status='error',prompt_test=True,request=req,segments=segs,
                       images_comfy=[],sources={'images':[]},
                       kitchen={'dishes':[{'attempts':[{'clips':list(range(5))}]}]},
                       h3_prep={'completed':3,'total':5,'current_act':4})
            latest = copy.deepcopy(job)
            created, before_warm = [], []
            def write(s):
                nonlocal latest
                latest = copy.deepcopy(s)
            def writer(cfg, j, seg, refs, **unused):
                created.append(seg['index'])
                return f'written {seg["index"]}'
            for seg in segs[:3]:
                ix = seg['index']
                (root/f'{ix:02d}_prompt_v1.txt').write_text(f'cached {ix}',encoding='utf-8')
                fingerprint = teppan_h3._fingerprint(job,seg,[],{},hashlib.sha256(guide.read_bytes()).hexdigest())
                (root/f'{ix:02d}_prompt_27b.json').write_text(json.dumps({'fingerprint':fingerprint}),encoding='utf-8')
            row=dict(version='correct',imported_script=True,preview_job_id=job['id'])
            board._write(root,'table01',dict(state='ready',current=row,history=[]))
            trap = AssertionError('not allowed to submit or make a replacement job')
            with patch.object(app,'job_dir',return_value=root), patch.object(app,'read_state',side_effect=lambda _:copy.deepcopy(latest)), \
                 patch.object(app,'write_state',side_effect=write), patch.object(app.backend,'project_config',return_value={'guides':{'ref':str(guide)}}), \
                 patch.object(app.backend,'queue_prompt',side_effect=trap),patch.object(app.backend,'comfy',side_effect=trap), \
                 patch.object(film,'start',side_effect=trap),patch.object(film,'inputs',side_effect=trap), \
                 patch.object(film,'write_prompt',side_effect=writer),patch.object(film.threading,'Thread',Inline), \
                 patch.object(teppan_h3,'opens_with_cut',return_value=False),patch.object(teppan_h3,'fit_chain5_delivery',return_value=False), \
                 patch.object(teppan_h3,'motion_prefix',return_value=0),patch.object(teppan_h3,'validate_generated'), \
                 patch.object(teppan_h3,'_unload_verified'), \
                 patch.object(board.agent,'ensure_bonsai_warm',side_effect=lambda:before_warm.append(latest['h3_prep']['completed'])):
                result=board.begin(root,dict(action='preview_h3',table='table01',version='correct'),threading.Lock())
            self.assertEqual(result['current']['preview_job_id'],job['id'])
            self.assertEqual(result['simulation']['status'],'simulation_ready')
            self.assertEqual(before_warm,[3])
            self.assertEqual(created,[3,4])
            self.assertEqual(result['simulation']['acts'][0]['prompt'],'cached 0')
            self.assertEqual(result['simulation']['acts'][3]['prompt'],'written 3')
            self.assertEqual((root/'00_prompt_v1.txt').read_text(encoding='utf-8'),'cached 0')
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
