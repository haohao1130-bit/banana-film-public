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


if __name__ == '__main__':
    unittest.main()
