
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
from banana_mv import film, server, takes


class TeppanClipAndTrashTests(TestCase):
    def test_one_segment_prompt_does_not_write_project_or_queue(self):
        job = {"id":"abcdef123456","status":"kitchen_ready","kitchen":{"dishes":[]},
               "request":{"production":"film","mode":"single"},
               "sources":{"images":[]},"segments":[{"index":0,"status":"done","seconds":10,"frames":240,"model_frames":243,
               "director_plan":{"event":"原始中文分鏡"}, "fixed_reference_settings":"固定角色"}]}
        with TemporaryDirectory() as td, patch.object(server,"RUNS",Path(td)), \
                patch.object(server,"read_state",return_value=job), \
                patch.object(server.backend,"project_config",return_value={}), \
                patch.object(takes,"require_idle"), patch.object(takes,"take_source"), \
                patch.object(film,"write_prompt",return_value="checked prompt") as writer, \
                patch.object(server,"write_state") as write_state, \
                patch.object(server.backend,"queue_prompt") as queue:
            text="【0:00 - 0:10】\n鏡頭一：小語看電腦。"
            self.assertEqual(takes.prepare_clip_prompt(job["id"],0,text),{"index":0,"base":"original","prompt":"checked prompt"})
            changed=writer.call_args.args[2]
            self.assertEqual(changed["director_plan"]["event"],text)
            self.assertEqual(changed["seconds"],10)
            self.assertEqual(changed["fixed_reference_settings"],"固定角色")
            self.assertEqual(job["segments"][0]["director_plan"]["event"],"原始中文分鏡")
            with self.assertRaisesRegex(ValueError,"一次只能"):
                takes.prepare_clip_prompt(job["id"],0,text+"\n【0:10 - 0:20】\n鏡頭二")
            write_state.assert_not_called()
            queue.assert_not_called()

    def test_trash_moves_project_and_managed_exports_only_and_restores(self):
        with TemporaryDirectory() as td:
            base=Path(td).resolve()
            runs=base/"projects"
            pid="abcdef123456"
            folder=runs/pid
            folder.mkdir(parents=True)
            exported=base/"videos"
            exported.mkdir()
            (folder/"status.json").write_text(json.dumps({"id":pid,"status":"kitchen_ready","kitchen":{"dishes":[]}}))
            (folder/"02_part_v1.mp4").write_bytes(b"clip")
            (folder/"final.mp4").write_bytes(b"master")
            main=exported/f"test_{pid}_v001.mp4"
            hd=exported/f"test_{pid}_v001_1440p_v002.mp4"
            unrelated=exported/"other_000000000001_v001.mp4"
            for path in (main,hd,unrelated): path.write_bytes(b"video")
            with patch.object(server,"RUNS",runs), patch.dict("os.environ",{"BANANA_FINISHED_VIDEOS":str(exported)}):
                receipt=server.trash_kitchen_project(pid)
                self.assertFalse(folder.exists())
                self.assertFalse(main.exists())
                self.assertFalse(hd.exists())
                self.assertTrue(unrelated.exists())
                self.assertEqual(server.restore_kitchen_project(receipt["trash_token"]),{"id":pid})
                self.assertEqual((folder/"02_part_v1.mp4").read_bytes(),b"clip")
                self.assertEqual((folder/"final.mp4").read_bytes(),b"master")
                self.assertTrue(main.is_file() and hd.is_file() and unrelated.is_file())



    def test_auto_initial_assembly_scope(self):
        from banana_mv.film_kitchen import auto_adopt_first
        job={"kitchen":{"auto_first_assembly":True,"dishes":[{"attempts":[{"clips":[0,1]}]}]},
             "segments":[{"frames":240,"status":"done"},{"frames":238,"status":"waiting"}]}
        self.assertFalse(auto_adopt_first(job))
        job["segments"][1]["status"]="done"
        self.assertTrue(auto_adopt_first(job))
        self.assertEqual(job["kitchen"]["dishes"][0]["selected"],0)
        self.assertEqual(job["duration"],478/24)
        self.assertFalse(auto_adopt_first(job))

    def test_native_bridge_pins_two_neighbors_and_delivered_tail(self):
        job={"kitchen":{"dishes":[{"selected":0,"attempts":[{"clips":[0,2,4]},{"clips":[1,3]}]}]},
             "request":{"production":"film","mode":"chain5"},
             "segments":[{"status":"done","selected_take":f"saved-{i}"} for i in range(5)]}
        with patch.object(takes,"take_source") as source:
            self.assertEqual(takes.bridge_neighbors(job,2),(0,4))
            self.assertEqual([call.args[1:] for call in source.call_args_list],[(0,"saved-0"),(4,"saved-4")])
            with self.assertRaises(ValueError):takes.bridge_neighbors(job,0)
        graph={"9":{"inputs":{"conditioning":["7",0]}}}
        takes.build_bridge_workflow(graph,"previous-tail.png","following-head.png",
                                    "Match <Picture 1>.\n<d>好</d>",864,480,243,238)
        self.assertEqual(graph["7"]["class_type"],"MiniMaxH3ImageToVideo")
        self.assertEqual(graph["7"]["inputs"]["first_frame"],["bridge_head",0])
        self.assertEqual(graph["7"]["inputs"]["last_frame"],["bridge_tail",0])
        self.assertEqual(graph["bridge_tail"]["inputs"]["image"],"following-head.png")
        self.assertEqual(graph["bridge_delivery_tail"]["inputs"]["frame_idx"],237)
        self.assertIn("<d>好</d>",graph["7"]["inputs"]["prompt"])

    def test_cascade_scope_excludes_unadopted_and_does_not_replace_master(self):
        job={"kitchen":{"dishes":[{"selected":0,"attempts":[{"clips":[0,2,4]},{"clips":[1,3]}]}]},
             "request":{"production":"film","mode":"chain5"},
             "segments":[{"status":"done"} for _ in range(5)],
             "selection_revision":"rev","pending_takes":{"0":"new"},"video":"existing"}
        self.assertEqual(takes.cascade_indices(job,0,"rev"),[2,4])
        with self.assertRaises(ValueError):takes.cascade_indices(job,0,"stale")
        self.assertEqual(job["video"],"existing")

