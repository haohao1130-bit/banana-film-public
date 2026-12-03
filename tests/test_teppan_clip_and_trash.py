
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

