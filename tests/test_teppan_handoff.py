"""Simulated CPU-only acceptance tests for teppan_agent diagnostics, truncation, and handoff."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from film_v2 import teppan_agent


class TeppanAgentHandoffTests(unittest.TestCase):
    def test_kitchen_chat_uses_4096_and_records_diagnostics(self):
        calls = []

        def fake_req(path, payload, timeout=120):
            calls.append((path, payload))
            return {
                'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': '好的，這是一般問答回覆。'}}],
                'usage': {'prompt_tokens': 512, 'completion_tokens': 24, 'total_tokens': 536},
            }

        with mock.patch.object(teppan_agent, 'ensure_bonsai_warm', return_value=True), \
                mock.patch.object(teppan_agent, '_token_count', return_value=800), \
                mock.patch.object(teppan_agent, '_json_request', side_effect=fake_req):
            res = teppan_agent.kitchen_chat({'history': [{'role': 'user', 'content': '這段怎麼拍比較好？'}]})

        self.assertEqual(res['reply'], '好的，這是一般問答回覆。')
        self.assertEqual(calls[0][1]['max_tokens'], 4096)
        diag = res['diagnostics']
        self.assertEqual(diag['reply_tokens'], 4096)
        self.assertEqual(diag['finish_reason'], 'stop')
        self.assertEqual(diag['usage']['completion_tokens'], 24)
        self.assertFalse(diag['retried'])

    def test_length_and_unclosed_fence_trigger_retry_and_fail_cleanly(self):
        responses = [
            {'choices': [{'finish_reason': 'length', 'message': {'role': 'assistant', 'content': '```draft\n【規格】：480p'}}]},
            {'choices': [{'finish_reason': 'length', 'message': {'role': 'assistant', 'content': '```draft\n【規格】：480p'}}]},
        ]
        with mock.patch.object(teppan_agent, 'ensure_bonsai_warm', return_value=True), \
                mock.patch.object(teppan_agent, '_token_count', return_value=800), \
                mock.patch.object(teppan_agent, '_json_request', side_effect=responses):
            with self.assertRaisesRegex(RuntimeError, 'length'):
                teppan_agent.kitchen_chat({'history': [{'role': 'user', 'content': '給我完整分鏡'}]})

        unclosed = [
            {'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': '```draft\n未閉合'}}]},
            {'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': '```draft\n還是未閉合'}}]},
        ]
        with mock.patch.object(teppan_agent, 'ensure_bonsai_warm', return_value=True), \
                mock.patch.object(teppan_agent, '_token_count', return_value=800), \
                mock.patch.object(teppan_agent, '_json_request', side_effect=unclosed):
            with self.assertRaisesRegex(RuntimeError, 'unclosed_fence'):
                teppan_agent.kitchen_chat({'history': [{'role': 'user', 'content': '給我完整分鏡'}]})

    def test_summary_preserves_early_constraints_when_trimming(self):
        long_history = [
            {'role': 'user', 'content': '固定椅子不要動，先不要拍'},
            {'role': 'assistant', 'content': '收到'},
            {'role': 'user', 'content': 'A' * 100},
            {'role': 'assistant', 'content': 'B' * 100},
            {'role': 'user', 'content': '把第 2 鏡改成特寫'},
        ]
        token_seq = iter([25000, 25000, 12000, 12000, 12000])

        with mock.patch.object(teppan_agent, 'ensure_bonsai_warm', return_value=True), \
                mock.patch.object(teppan_agent, '_token_count', side_effect=lambda *a, **k: next(token_seq, 12000)), \
                mock.patch.object(teppan_agent, '_summarize', return_value='保留：固定椅子不要動，先不要拍'), \
                mock.patch.object(teppan_agent, '_json_request', return_value={
                    'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': '已保留固定椅子限制。'}}]
                }):
            res = teppan_agent.kitchen_chat({'history': long_history})

        self.assertIn('固定椅子不要動', res['summary'])
        self.assertGreaterEqual(res['removed_turns'], 1)
        self.assertEqual(res['diagnostics']['summary_batches'], 1)

    def test_authored_draft_parses_losslessly_without_redundant_llm_calls(self):
        import tempfile
        import threading
        from film_v2 import teppan_storyboard as board

        draft = (
            '【規格】：480p, 9:16, 30s (10s/段), 8 步\n'
            '【共同設定】：@圖片1＝蕉大師＝S1；@圖片2＝小語＝S2。場景：古剎青石武道場。\n'
            '【0:00 - 0:10】 — 起勢：山風欲來\n'
            '- 0:00-0:05｜18mm 貼地滑軌仰拍：S1 沉入二字馬攤手邀橋。\n'
            '- 0:05-0:10｜50mm 越肩手持：S2 中線連出三記日字衝拳，S1 拍手膀手卸力。\n'
            '【0:10 - 0:20】 — 聽橋：連消帶打\n'
            '- 0:10-0:20｜85mm 微距：雙手橋接觸震顫，佛珠與流蘇隨氣浪翻飛。\n'
            '【0:20 - 0:30】 — 破陣：寸勁定乾坤\n'
            '- 0:20-0:30｜24mm 震鏡：S1 寸勁破陣，落葉靜懸收尾。'
        )
        self.assertIn('WING CHUN', teppan_agent.auto_matched_style_guide('詠春對練'))

        class InlineWorker:
            def __init__(self, target, args, daemon):
                self.target, self.args = target, args
            def start(self):
                self.target(*self.args)

        settings = {
            'max_seconds': 30, 'segment_seconds': 10,
            'kitchen_shared_setup': '@圖片1＝蕉大師＝S1', 'image_slots': [None] * 8,
            'sampling_steps': 8, 'width': 480, 'aspect': '9:16',
        }
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(board.threading, 'Thread', InlineWorker), \
                mock.patch.object(board.agent, 'ensure_bonsai_warm'), \
                mock.patch.object(board, '_ask', side_effect=AssertionError('Should not re-query LLM')):
            root = Path(tmp)
            lock = threading.Lock()
            out = board.begin(root, {'action': 'start', 'table': 'tbllossless', 'story': draft, 'settings': settings}, lock)
            self.assertEqual(out['state'], 'outlined')
            ready = board.begin(root, {'action': 'prepare', 'table': 'tbllossless', 'version': out['current']['version']}, lock)
            self.assertEqual(ready['state'], 'ready')
            self.assertEqual(len(ready['current']['acts']), 3)
            self.assertEqual(ready['current']['acts'][0]['shots'][0]['camera'], '18mm 貼地滑軌仰拍')


if __name__ == '__main__':
    unittest.main()
