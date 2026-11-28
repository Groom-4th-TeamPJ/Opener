"""첫 토큰과 답변 완료 시간 도출 시험 (r132 FT-1) - 측정 구간 안에서 끝난 턴만, 완료 시간이 없는 턴은 분위수에서 빼고 따로 센다"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import first_token  # noqa: E402

WINDOW = {"hold_start": 100.0, "hold_end": 200.0}


def turn(t_end, ttft, total, ok=True):
    return {"t_end": t_end, "ttft_ms": ttft, "turn_ms": total, "ok": ok}


class FirstTokenTest(unittest.TestCase):
    def test_r132_측정_구간_밖에서_끝난_턴은_뺀다(self):
        turns = [turn(99.9, 1, 10), turn(100.0, 2, 20), turn(150, 3, 30), turn(200.0, 4, 40), turn(200.1, 5, 50)]
        r = first_token.derive(turns, WINDOW)
        self.assertEqual(3, r["turns"]["n"])
        self.assertEqual(30, r["completion_ms"]["p50"])

    def test_r132_시작이_구간_앞이어도_구간_안에서_끝났으면_센다(self):
        turns = [{"t_start": 90.0, **turn(105.0, 1, 15000)}]
        self.assertEqual(1, first_token.derive(turns, WINDOW)["turns"]["n"])

    def test_r132_완료_시간이_없는_턴은_incomplete_로_세고_분위수에는_넣지_않는다(self):
        turns = [turn(110, 5, 50), turn(120, 6, None), turn(130, 7, 70, ok=False), turn(140, 9, 90)]
        r = first_token.derive(turns, WINDOW)
        self.assertEqual(2, r["turns"]["n"])
        self.assertEqual(2, r["turns"]["incomplete"])
        self.assertEqual(90, r["completion_ms"]["p95"])
        self.assertEqual(9, r["first_token_ms"]["p95"])

    def test_r132_분위수는_가장_가까운_순위_방식이고_첫_토큰은_완료보다_작다(self):
        turns = [turn(110 + i * 0.01, 100 + i, 1000 + i) for i in range(100)]
        r = first_token.derive(turns, WINDOW)
        self.assertEqual(149, r["first_token_ms"]["p50"])
        self.assertEqual(194, r["first_token_ms"]["p95"])
        self.assertEqual(1049, r["completion_ms"]["p50"])
        self.assertLess(r["first_token_ms"]["p95"], r["completion_ms"]["p50"])

    def test_r132_구간_안에_턴이_없으면_분위수는_None(self):
        r = first_token.derive([turn(10, 1, 2)], WINDOW)
        self.assertEqual(0, r["turns"]["n"])
        self.assertIsNone(r["first_token_ms"]["p50"])

    def test_r132_실행_폴더의_turns_파일들과_window_json_을_읽는다(self):
        with tempfile.TemporaryDirectory() as d:
            json.dump(WINDOW, open(os.path.join(d, "window.json"), "w"))
            for i, rows in enumerate(([turn(110, 1, 10)], [turn(120, 3, 30), turn(500, 9, 90)])):
                with open(os.path.join(d, f"turns-{i}.jsonl"), "w") as f:
                    f.write("".join(json.dumps(r) + "\n" for r in rows))
            r = first_token.derive_run(d)
            self.assertEqual(os.path.basename(d), r["source_run"])
            self.assertEqual(2, r["turns"]["n"])
            self.assertEqual(30, r["completion_ms"]["p95"])


if __name__ == "__main__":
    unittest.main()
