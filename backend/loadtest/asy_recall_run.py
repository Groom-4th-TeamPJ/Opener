#!/usr/bin/env python3
"""그림 코드 유무 검색 정확도 비교 실행 (r132 AR-2·AR-3) - 질문 150개와 r129 에 저장된 질문 임베딩을 스크래치 DB r132_asy 의 vector_store 에 정확 검색으로 돌린다

  stripped : 복사한 그대로의 색인 (그림 코드를 걷어낸 본문) - 임베딩 요청 0
  compare  : with_asy 갈래(그림 코드를 남긴 본문을 다시 임베딩해 같은 청크 id 로 바꾼 색인)까지 점수 매겨 result.json 에 쓴다
DB 접근은 docker exec r125s1-db psql 뿐이고 호스트 포트를 쓰지 않는다
사용: asy_recall_run.py stripped OUT_DIR [--limit N] [--shuffle-gold]
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import asy_recall  # noqa: E402

QUESTIONS = os.path.join(REPO, "backend", "eval", "rag", "retrieval_eval.jsonl")
RAW = os.path.join(REPO, "backend", "src", "main", "resources", "documents", "MATH-ko-test.jsonl")
QUERY_EMB = "/Users/mskim/Desktop/PJ/Opener/.cascade/r129/measure/rag-eval/query-embeddings-voyage-4.json"
CONTAINER, DB = "r125s1-db", "r132_asy"
TOP = 10


def psql(sql):
    p = subprocess.run(["docker", "exec", "-i", CONTAINER, "psql", "-U", "dev", "-d", DB, "-v", "ON_ERROR_STOP=1", "-At", "-f", "-"],
                       input=sql, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("psql 실패: " + p.stderr.strip()[:400])
    return p.stdout


def load_questions(limit=None):
    with open(QUESTIONS, encoding="utf-8") as f:
        qs = [json.loads(l) for l in f if l.strip()]
    return qs[:limit] if limit else qs


def load_query_embeddings(questions):
    with open(QUERY_EMB) as f:
        cache = json.load(f)
    missing = [q["id"] for q in questions if q["id"] not in cache]
    if missing:
        raise SystemExit("저장된 질문 임베딩에 없는 질문 %d건 (새 요청은 하지 않는다)" % len(missing))
    return {q["id"]: cache[q["id"]] for q in questions}


def chunk_lines():
    out = psql("SELECT id || '|' || coalesce(metadata->>'line_number','') FROM vector_store")
    return {a: int(b) for a, b in (l.split("|") for l in out.splitlines() if l.count("|") == 1 and l.split("|")[1])}


def search(questions, embeddings):
    """질문마다 코사인 거리 오름차순 상위 TOP 건의 청크 id - 색인 대신 순차 검색(정확), 유사도 임계값 없음"""
    parts = ["SET enable_indexscan = off; SET enable_bitmapscan = off;"]
    for q in questions:
        lit = "[" + ",".join(repr(x) for x in embeddings[q["id"]]) + "]"
        parts.append(f"SELECT 'Q {q['id']} ' || string_agg(id::text, ',' ORDER BY d) FROM "
                     f"(SELECT id, embedding <=> '{lit}'::vector AS d FROM vector_store ORDER BY d LIMIT {TOP}) s;")
    ranked = {}
    for line in psql("\n".join(parts)).splitlines():
        if line.startswith("Q "):
            _, qid, ids = line.split(" ", 2)
            ranked[qid] = ids.split(",")
    short = [q["id"] for q in questions if len(ranked.get(q["id"], [])) != TOP]
    if short:
        raise RuntimeError("검색 결과가 %d건이 아닌 질문 %d건" % (TOP, len(short)))
    return ranked


def shuffled_gold(questions):
    """정답 id 를 다음 질문의 것으로 돌려 맞춘다 - 지표가 틀릴 수 있음을 보이는 대조 (모두 틀린 정답)"""
    return [{**q, "gold_ids": questions[(i + 1) % len(questions)]["gold_ids"]} for i, q in enumerate(questions)]


def arm_file(questions, ranked, asy_qids, extra):
    s = asy_recall.score_arm(questions, ranked, asy_qids)
    return {"questions": len(questions), "embedding_requests": 0, "search": "exact", "top_k_fetched": TOP, "similarity_threshold": 0.0, **s, **extra}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["stripped"])
    ap.add_argument("out")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--shuffle-gold", action="store_true")
    a = ap.parse_args()
    qs = load_questions(a.limit)
    emb = load_query_embeddings(qs)
    lines = chunk_lines()
    asy_set = asy_recall.asy_lines(RAW)
    asy_q, _ = asy_recall.split_questions(qs, lines, asy_set)
    ranked = search(qs, emb)
    scored_qs = shuffled_gold(qs) if a.shuffle_gold else qs
    extra = {"corpus_rows": len(lines), "scratch_db": DB, "scratch_filled_by": "CREATE DATABASE TEMPLATE opener_vec_gold, tables of the other two models dropped, vector_store_voyage_4 renamed vector_store",
             "query_embeddings": os.path.basename(QUERY_EMB), "gold_shuffled": a.shuffle_gold}
    out = arm_file(scored_qs, ranked, {q["id"] for q in asy_q}, extra)
    os.makedirs(a.out, exist_ok=True)
    name = "tiny-shuffled.json" if a.limit and a.shuffle_gold else "tiny.json" if a.limit else "stripped.json"
    with open(os.path.join(a.out, name), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: out[k] for k in ("questions", "all", "asy_gold", "plain_gold")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
