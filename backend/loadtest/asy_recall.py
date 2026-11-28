#!/usr/bin/env python3
"""문서 단위 정답 질문 150개로 그림 코드 유무의 검색 정확도를 비교하는 지표와 검정 (r132 AR-1)

질문 묶음과 정답 청크 id 는 backend/eval/rag/retrieval_eval.jsonl, 질문 임베딩은 r129 의 저장 파일을 쓴다 (요청 없음)
지표는 recall@5(정답 청크가 상위 5건에 하나라도 있는 질문의 비율, evalkit.recall_at_k 와 같은 정의)와 MRR@10
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from asy_experiment import has_asy  # noqa: E402

MIN_SUBSET, MIN_GAP, ALPHA = 30, 0.05, 0.05  # Ruling R132-4


# ---------- 순수 함수 (시험 대상) ----------
def reciprocal_rank(ranked_ids, gold_ids, k=10):
    for rank, cid in enumerate(ranked_ids[:k], start=1):
        if cid in gold_ids:
            return 1 / rank
    return 0.0


def recall_at_k(ranked_ids, gold_ids, k=5):
    return 1.0 if any(cid in gold_ids for cid in ranked_ids[:k]) else 0.0


def mean_metric(runs, metric, k):
    """runs: [(ranked_ids, gold_ids)] -> 질문별 점수의 평균, 질문이 없으면 None"""
    return sum(metric(r, g, k) for r, g in runs) / len(runs) if runs else None


def asy_lines(path):
    """원본 jsonl 에서 [asy] 를 가진 레코드의 줄 번호 - 로더의 line_number 처럼 빈 줄도 세는 1부터의 번호"""
    out = set()
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            if line.strip() and has_asy(json.loads(line)):
                out.add(n)
    return out


def split_questions(questions, chunk_line, asy_line_set):
    """정답 청크 중 하나라도 그림 코드를 가진 레코드의 줄이면 그림 질문 -> (그림 질문들, 나머지)
    청크의 줄을 모르면 KeyError (일반으로 조용히 넣으면 부분집합이 오염된다)"""
    asy, plain = [], []
    for q in questions:
        (asy if any(chunk_line[c] in asy_line_set for c in q["gold_ids"]) else plain).append(q)
    return asy, plain


def sign_test(pairs):
    """pairs: [(a, b)] 짝지은 점수 -> 비기지 않은 쌍만 센 정확한 양측 부호 검정"""
    a_better = sum(1 for a, b in pairs if a > b)
    b_better = sum(1 for a, b in pairs if a < b)
    n = a_better + b_better
    if n == 0:
        return {"n_untied": 0, "a_better": 0, "b_better": 0, "p": 1.0}
    tail = sum(math.comb(n, i) for i in range(max(a_better, b_better), n + 1)) / 2 ** n
    return {"n_untied": n, "a_better": a_better, "b_better": b_better, "p": min(1.0, 2 * tail)}


def verdict(n_subset, mrr_stripped, mrr_with_asy, p):
    """Ruling R132-4: 부분집합 30문항 이상 · 걷어낸 색인의 MRR@10 이 0.05 이상 높음 · 부호 검정 p < 0.05 - 30문항 미만이면 판정하지 않는다"""
    if n_subset < MIN_SUBSET:
        return {"supported": False, "no_verdict": True, "mrr_gap": None}
    gap = mrr_stripped - mrr_with_asy
    return {"supported": round(gap, 10) >= MIN_GAP and p < ALPHA, "no_verdict": False, "mrr_gap": gap}


def gold_rank(ranked_ids, gold_ids, k=10):
    """정답 청크가 처음 나온 순위(1부터), 상위 k 건에 없으면 None"""
    for rank, cid in enumerate(ranked_ids[:k], start=1):
        if cid in gold_ids:
            return rank
    return None


def score_arm(questions, ranked, asy_qids):
    """ranked: {질문 id: [청크 id ...]} -> 전체·그림 질문·일반 질문별 {n, recall_at_5, mrr_at_10}"""
    out = {}
    for name, qs in (("all", questions), ("asy_gold", [q for q in questions if q["id"] in asy_qids]),
                     ("plain_gold", [q for q in questions if q["id"] not in asy_qids])):
        runs = [(ranked[q["id"]], set(q["gold_ids"])) for q in qs]
        out[name] = {"n": len(qs), "recall_at_5": mean_metric(runs, recall_at_k, 5), "mrr_at_10": mean_metric(runs, reciprocal_rank, 10)}
    return out


def compare(questions, ranked_stripped, ranked_with_asy, asy_qids):
    """두 갈래를 같은 질문으로 점수 매기고 그림 질문의 역순위를 짝지어 부호 검정한다 (a = 걷어낸 색인, b = 그림 코드를 남긴 색인)"""
    arms = {"stripped": score_arm(questions, ranked_stripped, asy_qids), "with_asy": score_arm(questions, ranked_with_asy, asy_qids)}
    asy_qs = [q for q in questions if q["id"] in asy_qids]
    pairs, changed = [], []
    for q in asy_qs:
        gold = set(q["gold_ids"])
        a, b = gold_rank(ranked_stripped[q["id"]], gold), gold_rank(ranked_with_asy[q["id"]], gold)
        pairs.append((reciprocal_rank(ranked_stripped[q["id"]], gold), reciprocal_rank(ranked_with_asy[q["id"]], gold)))
        if a != b:
            changed.append({"id": q["id"], "rank_stripped": a, "rank_with_asy": b})
    test = sign_test(pairs)
    v = verdict(len(asy_qs), arms["stripped"]["asy_gold"]["mrr_at_10"], arms["with_asy"]["asy_gold"]["mrr_at_10"], test["p"]) if asy_qs else \
        {"supported": False, "no_verdict": True, "mrr_gap": None}
    return {"arms": arms, "sign_test": test, "changed_asy_gold": changed, "verdict": v}
