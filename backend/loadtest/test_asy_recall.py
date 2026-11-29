"""문서 단위 정답 질문 150개의 검색 지표 시험 (r132 AR-1) - recall@5·MRR@10·그림 코드 유무 분할·정확 부호 검정·R132-4 판정"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import asy_recall  # noqa: E402


class RankMetricTest(unittest.TestCase):
    def test_정답이_5위면_recall5_는_맞고_6위면_틀린다(self):
        ranked = ["a", "b", "c", "d", "g", "f"]
        self.assertEqual(1.0, asy_recall.recall_at_k(ranked, {"g"}, 5))
        ranked = ["a", "b", "c", "d", "e", "g"]
        self.assertEqual(0.0, asy_recall.recall_at_k(ranked, {"g"}, 5))

    def test_정답이_6위면_mrr10_은_6분의_1(self):
        self.assertAlmostEqual(1 / 6, asy_recall.reciprocal_rank(["a", "b", "c", "d", "e", "g"], {"g"}, 10))

    def test_상위_10건에_정답이_없으면_0(self):
        ranked = [str(i) for i in range(10)] + ["g"]
        self.assertEqual(0.0, asy_recall.reciprocal_rank(ranked, {"g"}, 10))
        self.assertEqual(0.0, asy_recall.recall_at_k(ranked, {"g"}, 5))

    def test_정답이_둘이면_먼저_나온_쪽이_순위를_정한다(self):
        self.assertEqual(0.5, asy_recall.reciprocal_rank(["x", "g2", "g1"], {"g1", "g2"}, 10))

    def test_질문_묶음은_질문별_점수의_평균이고_질문이_없으면_None(self):
        runs = [(["g", "x"], {"g"}), (["x", "y", "g"], {"g"}), (["x", "y"], {"g"})]
        self.assertAlmostEqual(2 / 3, asy_recall.mean_metric(runs, asy_recall.recall_at_k, 5))
        self.assertAlmostEqual((1 + 1 / 3 + 0) / 3, asy_recall.mean_metric(runs, asy_recall.reciprocal_rank, 10))
        self.assertIsNone(asy_recall.mean_metric([], asy_recall.recall_at_k, 5))


class SplitTest(unittest.TestCase):
    def jsonl(self, lines):
        f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8")
        f.write("\n".join(lines) + "\n")
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_그림_코드가_있는_원본_줄_번호를_빈_줄까지_세어_돌려준다(self):
        path = self.jsonl([
            json.dumps({"problem_ko": "그림 [asy]x[/asy]", "solution_ko": "s"}),
            "",
            json.dumps({"problem_ko": "p", "solution_ko": "풀이 [asy]y[/asy]"}),
            json.dumps({"problem_ko": "p", "solution_ko": "s"}),
        ])
        self.assertEqual({1, 3}, asy_recall.asy_lines(path))

    def test_정답_청크의_줄이_그림_줄에_들면_그림_질문이다(self):
        qs = [{"id": "q1", "gold_ids": ["c1"]}, {"id": "q2", "gold_ids": ["c2"]}, {"id": "q3", "gold_ids": ["c3", "c4"]}]
        chunk_line = {"c1": 1, "c2": 2, "c3": 2, "c4": 3}
        asy, plain = asy_recall.split_questions(qs, chunk_line, {1, 3})
        self.assertEqual(["q1", "q3"], [q["id"] for q in asy])
        self.assertEqual(["q2"], [q["id"] for q in plain])

    def test_정답_청크의_줄을_모르면_조용히_일반으로_넣지_않고_멈춘다(self):
        with self.assertRaises(KeyError):
            asy_recall.split_questions([{"id": "q", "gold_ids": ["없음"]}], {}, {1})


class SignTestTest(unittest.TestCase):
    def test_6쌍이_모두_한_방향이면_p_는_0_03125(self):
        r = asy_recall.sign_test([(1.0, 0.5)] * 6)
        self.assertEqual(6, r["n_untied"])
        self.assertAlmostEqual(0.03125, r["p"], places=10)

    def test_비긴_쌍은_버리고_남은_쌍으로만_센다(self):
        r = asy_recall.sign_test([(1.0, 1.0)] * 10 + [(1.0, 0.5)] * 6 + [(0.0, 0.0)])
        self.assertEqual({"n_untied": 6, "a_better": 6, "b_better": 0}, {k: r[k] for k in ("n_untied", "a_better", "b_better")})
        self.assertAlmostEqual(0.03125, r["p"], places=10)

    def test_비기지_않은_쌍이_없으면_p_는_1(self):
        self.assertEqual(1.0, asy_recall.sign_test([(0.5, 0.5), (1.0, 1.0)])["p"])
        self.assertEqual(1.0, asy_recall.sign_test([])["p"])

    def test_반반이면_p_는_1로_잘리고_양쪽_꼬리를_함께_센다(self):
        self.assertEqual(1.0, asy_recall.sign_test([(1.0, 0.5)] * 3 + [(0.5, 1.0)] * 3)["p"])
        r = asy_recall.sign_test([(1.0, 0.5)] * 7 + [(0.5, 1.0)] * 3)
        self.assertAlmostEqual(2 * (120 + 45 + 10 + 1) / 1024, r["p"], places=10)

    def test_방향이_반대여도_p_는_같다(self):
        a = asy_recall.sign_test([(1.0, 0.5)] * 5 + [(0.5, 1.0)] * 1)
        b = asy_recall.sign_test([(0.5, 1.0)] * 5 + [(1.0, 0.5)] * 1)
        self.assertEqual(a["p"], b["p"])
        self.assertEqual((5, 1), (a["a_better"], a["b_better"]))
        self.assertEqual((1, 5), (b["a_better"], b["b_better"]))


class VerdictTest(unittest.TestCase):
    def test_R132_4_30문항_이상이고_격차_0_05_이상이고_p_미만이면_지지(self):
        v = asy_recall.verdict(n_subset=30, mrr_stripped=0.90, mrr_with_asy=0.80, p=0.04)
        self.assertTrue(v["supported"])
        self.assertFalse(v["no_verdict"])

    def test_30문항_미만이면_판정하지_않고_지지도_아니다(self):
        v = asy_recall.verdict(n_subset=29, mrr_stripped=0.99, mrr_with_asy=0.50, p=0.001)
        self.assertFalse(v["supported"])
        self.assertTrue(v["no_verdict"])

    def test_색인_방향이_거꾸로면_지지가_아니다(self):
        self.assertFalse(asy_recall.verdict(60, mrr_stripped=0.80, mrr_with_asy=0.90, p=0.001)["supported"])

    def test_격차가_0_05_미만이거나_p가_0_05_이상이면_지지가_아니다(self):
        self.assertFalse(asy_recall.verdict(60, 0.849, 0.80, 0.01)["supported"])
        self.assertFalse(asy_recall.verdict(60, 0.90, 0.80, 0.05)["supported"])
        self.assertTrue(asy_recall.verdict(60, 0.85, 0.80, 0.0499)["supported"])


class ArmTest(unittest.TestCase):
    QS = [{"id": "q1", "gold_ids": ["g1"]}, {"id": "q2", "gold_ids": ["g2"]}, {"id": "q3", "gold_ids": ["g3"]}]

    def test_순위는_1부터이고_상위_k_에_없으면_None(self):
        self.assertEqual(3, asy_recall.gold_rank(["a", "b", "g"], {"g"}, 10))
        self.assertIsNone(asy_recall.gold_rank(["a"] * 10 + ["g"], {"g"}, 10))

    def test_부분집합별로_n_과_두_지표를_센다(self):
        ranked = {"q1": ["g1"], "q2": ["x", "x", "x", "x", "x", "g2"], "q3": ["x", "g3"]}
        s = asy_recall.score_arm(self.QS, ranked, {"q1", "q2"})
        self.assertEqual({"n": 3, "recall_at_5": 2 / 3, "mrr_at_10": (1 + 1 / 6 + 1 / 2) / 3}, s["all"])
        self.assertEqual(2, s["asy_gold"]["n"])
        self.assertEqual(0.5, s["asy_gold"]["recall_at_5"])
        self.assertEqual(1, s["plain_gold"]["n"])
        self.assertEqual(1.0, s["plain_gold"]["recall_at_5"])

    def test_비교는_그림_질문만_짝지어_부호_검정하고_순위가_바뀐_질문을_적는다(self):
        stripped = {"q1": ["g1"], "q2": ["g2"], "q3": ["g3"]}
        with_asy = {"q1": ["x", "g1"], "q2": ["g2"], "q3": ["x", "x", "g3"]}
        r = asy_recall.compare(self.QS, stripped, with_asy, {"q1", "q2"})
        self.assertEqual({"n_untied": 1, "a_better": 1, "b_better": 0}, {k: r["sign_test"][k] for k in ("n_untied", "a_better", "b_better")})
        self.assertEqual([{"id": "q1", "rank_stripped": 1, "rank_with_asy": 2}], [c for c in r["changed_asy_gold"]])
        self.assertEqual(2, r["arms"]["stripped"]["asy_gold"]["n"])
        self.assertTrue(r["verdict"]["no_verdict"])

    def test_그림_질문이_아닌_질문의_순위_변화는_검정에_넣지_않는다(self):
        stripped = {"q1": ["g1"], "q2": ["g2"], "q3": ["g3"]}
        with_asy = {"q1": ["g1"], "q2": ["g2"], "q3": ["x", "g3"]}
        r = asy_recall.compare(self.QS, stripped, with_asy, {"q1", "q2"})
        self.assertEqual(0, r["sign_test"]["n_untied"])
        self.assertEqual([], r["changed_asy_gold"])


class SensitivityTest(unittest.TestCase):
    RANKS = [{"id": "a", "rank_stripped": 1, "rank_with_asy": 1}, {"id": "b", "rank_stripped": 2, "rank_with_asy": 1},
             {"id": "c", "rank_stripped": 6, "rank_with_asy": 3}, {"id": "d", "rank_stripped": None, "rank_with_asy": 1}]

    def test_sensitivity_아무것도_빼지_않으면_전체_비교와_같다(self):
        r = asy_recall.sensitivity(self.RANKS, set())
        self.assertEqual(4, r["n"])
        self.assertEqual((1 + 1 / 2 + 1 / 6 + 0) / 4, r["stripped"]["mrr_at_10"])
        self.assertEqual(1 / 4 * 2, r["stripped"]["recall_at_5"])
        self.assertEqual(1.0, r["with_asy"]["recall_at_5"])
        self.assertEqual((1 + 1 + 1 / 3 + 1) / 4, r["with_asy"]["mrr_at_10"])
        self.assertEqual({"n_untied": 3, "a_better": 0, "b_better": 3}, {k: r["sign_test"][k] for k in ("n_untied", "a_better", "b_better")})
        self.assertAlmostEqual(0.25, r["sign_test"]["p"], places=10)

    def test_sensitivity_순위가_바뀐_질문을_빼면_개수와_지표가_바뀐다(self):
        r = asy_recall.sensitivity(self.RANKS, {"b", "d"})
        self.assertEqual(2, r["n"])
        self.assertEqual(1, r["sign_test"]["n_untied"])
        self.assertEqual((1 + 1 / 6) / 2, r["stripped"]["mrr_at_10"])
        self.assertEqual(0.5, r["stripped"]["recall_at_5"])

    def test_sensitivity_남은_질문이_없으면_n_0_에_지표는_None_이고_오류가_아니다(self):
        r = asy_recall.sensitivity(self.RANKS, {"a", "b", "c", "d"})
        self.assertEqual(0, r["n"])
        self.assertIsNone(r["stripped"]["recall_at_5"])
        self.assertIsNone(r["with_asy"]["mrr_at_10"])
        self.assertEqual(1.0, r["sign_test"]["p"])

    def test_sensitivity_모르는_질문_id_를_빼라고_하면_멈춘다(self):
        with self.assertRaises(KeyError):
            asy_recall.sensitivity(self.RANKS, {"없음"})

    def test_sensitivity_상위_10건_밖은_순위_None_이고_6위는_recall5_에서_틀린다(self):
        r = asy_recall.sensitivity([{"id": "x", "rank_stripped": 6, "rank_with_asy": None}], set())
        self.assertEqual(0.0, r["stripped"]["recall_at_5"])
        self.assertEqual(0.0, r["with_asy"]["mrr_at_10"])
        self.assertAlmostEqual(1 / 6, r["stripped"]["mrr_at_10"])


class OverLimitTest(unittest.TestCase):
    def test_sensitivity_토큰_수가_한도를_넘는_줄만_골라_낸다(self):
        self.assertEqual({2, 5}, asy_recall.lines_over_limit({1: 800, 2: 801, 5: 4000}, 800))

    def test_sensitivity_다중_청크_정답은_정답_id_가_둘_이상인_질문이다(self):
        qs = [{"id": "q1", "gold_ids": ["a"]}, {"id": "q2", "gold_ids": ["b", "c"]}]
        self.assertEqual(["q2"], asy_recall.multi_chunk_questions(qs))


if __name__ == "__main__":
    unittest.main()
