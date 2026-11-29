#!/usr/bin/env python3
"""그림 코드 유무 검색 정확도 비교 실행 (r132 AR-2·AR-3) - 질문 150개와 r129 에 저장된 질문 임베딩을 스크래치 DB r132_asy 의 vector_store 에 정확 검색으로 돌린다

  stripped : 복사한 그대로의 색인 (그림 코드를 걷어낸 본문) - 임베딩 요청 0
  compare  : 한 번에 전부 - 스크래치 DB 를 원본에서 새로 복사, 추가 질문 14개의 질문 임베딩(요청), 걷어낸 갈래 검색, 그림 코드 775 레코드를 원문으로 임베딩(요청),
             같은 청크 id 의 행을 제자리에서 바꾼 with_asy 갈래 검색, 점수·부호 검정·R132-4 판정을 result.json 에 쓴다 (키는 backend/.env 에서 읽고 출력하지 않는다)
             --fake-embeddings 는 요청 없이 가짜 벡터로 같은 길을 돌려 본다 (결과는 점검용 폴더에만)
DB 접근은 docker exec r125s1-db psql 뿐이고 호스트 포트를 쓰지 않는다
사용: asy_recall_run.py stripped OUT_DIR [--limit N] [--shuffle-gold]
      asy_recall_run.py compare OUT_DIR [--request-tokens N] [--min-interval S] [--fake-embeddings]
"""
import argparse
import hashlib
import json
import os
import random
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, "backend", "eval", "rag"))
import asy_experiment  # noqa: E402
import asy_recall  # noqa: E402
import ragio  # noqa: E402

QUESTIONS = os.path.join(REPO, "backend", "eval", "rag", "retrieval_eval.jsonl")
EXTRA = os.path.join(REPO, "backend", "eval", "rag", "retrieval_eval_asy_extra.jsonl")
LOCK = "/Users/mskim/Desktop/PJ/Opener/.cascade/r130/cpu-lock.sh"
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


def psql_admin(sql):
    p = subprocess.run(["docker", "exec", "-i", CONTAINER, "psql", "-U", "dev", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-qAt", "-f", "-"], input=sql, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("psql 실패: " + p.stderr.strip()[:400])
    return p.stdout


def prepare_db():
    """스크래치 DB 를 원본 opener_vec_gold 에서 새로 복사한다 (이전 복사본은 DROP DATABASE, FORCE 없음) - voyage-4 표만 vector_store 로 남긴다"""
    psql_admin(f"DROP DATABASE IF EXISTS {DB}")
    p = subprocess.run(["bash", LOCK, "t2", "docker", "exec", CONTAINER, "psql", "-U", "dev", "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-qc", f"CREATE DATABASE {DB} TEMPLATE opener_vec_gold"],
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("CREATE DATABASE 실패: " + p.stderr.strip()[-400:])
    psql("DROP TABLE vector_store_voyage_4_lite; DROP TABLE vector_store_voyage_4_large; ALTER TABLE vector_store_voyage_4 RENAME TO vector_store; "
         "ALTER TABLE vector_store ALTER COLUMN id SET DEFAULT gen_random_uuid();")
    rows = int(psql("SELECT count(*) FROM vector_store").strip())
    asy_rows = int(psql("SELECT count(*) FROM vector_store WHERE content LIKE '%[asy]%'").strip())
    if (rows, asy_rows) != (5152, 0):
        raise RuntimeError(f"복사본이 예상과 다르다: 행 {rows}, [asy] 행 {asy_rows}")
    return rows


def fake_vectors(texts):
    """--fake-embeddings 점검용 - 글에서 정해지는 의사 난수 단위 벡터 (실제 의미와 무관)"""
    out = []
    for t in texts:
        rng = random.Random(int(hashlib.sha256(t.encode()).hexdigest()[:12], 16))
        v = [rng.gauss(0, 1) for _ in range(ragio.DIM)]
        n = sum(x * x for x in v) ** 0.5
        out.append([x / n for x in v])
    return out


def first_chunks():
    """레코드 줄 번호 -> (첫 청크 id, 나머지 청크 id 목록) - chunk_index 가 가장 작은 청크가 첫 청크"""
    out = psql("SELECT (metadata->>'line_number') || '|' || string_agg(id::text, ',' ORDER BY (metadata->>'chunk_index')::int) FROM vector_store "
               "WHERE metadata->>'source'='MATH-ko-test.jsonl' GROUP BY metadata->>'line_number'")
    res = {}
    for l in out.splitlines():
        if "|" in l:
            line, ids = l.split("|")
            ids = ids.split(",")
            res[int(line)] = (ids[0], ids[1:])
    return res


def replace_in_place(recs, embeddings, firsts):
    """그림 코드를 남긴 원문 한 행으로 첫 청크 행의 본문과 벡터를 바꾸고(id 유지), 같은 레코드의 나머지 청크 행은 지운다
    shortcut: 진짜 TokenTextSplitter 로 원문을 다시 나누지 않고 레코드 한 건을 한 행으로 둔다 - 정확히 맞추려면 Java 로더로 원문을 적재한다
    -> (바뀐 레코드 수, 지운 행 수)"""
    changed = deleted = 0
    for i in range(0, len(recs), 100):
        stmts = ["BEGIN;"]
        for rec, emb in zip(recs[i:i + 100], embeddings[i:i + 100]):
            first, rest = firsts[rec["line"]]
            tag = "$a1$"
            assert tag not in rec["with_asy"]
            stmts.append(f"UPDATE vector_store SET content = {tag}{rec['with_asy']}{tag}, embedding = '{asy_experiment.vec(emb)}'::vector WHERE id = '{first}';")
            if rest:
                stmts.append("DELETE FROM vector_store WHERE id IN (%s);" % ",".join(f"'{r}'" for r in rest))
                deleted += len(rest)
            changed += 1
        stmts.append("COMMIT;")
        psql("\n".join(stmts))
    return changed, deleted


def embed_all(embedder, texts, input_type, fake):
    return fake_vectors(texts) if fake else embedder.embed(texts, input_type)


def tokens_of(embedder):
    return sum(r["tokens"] for r in embedder.ledger if r["status"] == 200)


def run_compare(a):
    fake = a.fake_embeddings
    os.makedirs(a.out, exist_ok=True)
    questions = load_questions() + [json.loads(l) for l in open(EXTRA, encoding="utf-8") if l.strip()]
    base_ids = {q["id"] for q in load_questions()}
    key = None if fake else ragio.load_key("VOYAGE_API_KEY")
    model = json.load(open(os.path.join(ragio.OUT_DIR, "models.json")))["chosen"]["model"]
    qemb_cache = load_query_embeddings([q for q in questions if q["id"] in base_ids])
    extra_qs = [q for q in questions if q["id"] not in base_ids]
    q_embedder = asy_experiment.Embedder(key, model, a.request_tokens, a.min_interval)
    qemb = {**qemb_cache, **dict(zip((q["id"] for q in extra_qs), embed_all(q_embedder, [q["query"] for q in extra_qs], "query", fake)))}
    rows = prepare_db()
    lines = chunk_lines()
    asy_q, _ = asy_recall.split_questions(questions, lines, asy_recall.asy_lines(RAW))
    asy_qids = {q["id"] for q in asy_q}
    ranked_stripped = search(questions, qemb)
    recs, unclosed = asy_experiment.asy_records()
    docs_path = os.path.join(a.out, "doc-embeddings.json")
    d_embedder = asy_experiment.Embedder(key, model, a.request_tokens, a.min_interval)
    if os.path.exists(docs_path) and not fake:
        stored = json.load(open(docs_path))
        doc_emb = [stored[str(r["line"])] for r in recs]
    else:
        doc_emb = embed_all(d_embedder, [r["with_asy"] for r in recs], "document", fake)
        if not fake:
            json.dump({str(r["line"]): e for r, e in zip(recs, doc_emb)}, open(docs_path, "w"))
    changed, deleted = replace_in_place(recs, doc_emb, first_chunks())
    ranked_with = search(questions, qemb)
    extra_ids = {q["id"] for q in extra_qs}
    sets = {"original_150": [q for q in questions if q["id"] in base_ids], "extra_14": extra_qs}
    out = {"rule": "R132-4", "questions": len(questions), "model": model, "fake_embeddings": fake, "search": "exact", "top_k_fetched": TOP, "similarity_threshold": 0.0,
           "question_sets": {"retrieval_eval": len(sets["original_150"]), "asy_extra": len(sets["extra_14"])},
           "sets": {k: {"n": len(v), "asy_gold": sum(1 for q in v if q["id"] in asy_qids)} for k, v in sets.items()},
           **asy_recall.compare(questions, ranked_stripped, ranked_with, asy_qids),
           "by_set": {k: asy_recall.compare(v, ranked_stripped, ranked_with, asy_qids) for k, v in sets.items()},
           "doc_embedding": {"requests": d_embedder.requests, "tokens": tokens_of(d_embedder), "inputs": d_embedder.inputs, "records": len(recs), "embedding_429": sum(1 for r in d_embedder.ledger if r["status"] == 429)},
           "query_embedding_requests": q_embedder.requests, "query_embedding_tokens": tokens_of(q_embedder), "query_embedding_inputs": q_embedder.inputs,
           "scratch": {"db": DB, "corpus_rows_stripped": rows, "records_replaced": changed, "chunk_rows_deleted_for_multi_chunk_records": deleted, "unclosed_asy_blocks": unclosed},
           "supported": None}
    out["supported"] = out["verdict"]["supported"]
    out["per_question_asy_gold"] = [{"id": q["id"], "rank_stripped": asy_recall.gold_rank(ranked_stripped[q["id"]], set(q["gold_ids"])),
                                     "rank_with_asy": asy_recall.gold_rank(ranked_with[q["id"]], set(q["gold_ids"])), "set": "extra_14" if q["id"] in extra_ids else "original_150"} for q in asy_q]
    with open(os.path.join(a.out, "result.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: out[k] for k in ("questions", "sets", "arms", "sign_test", "verdict", "doc_embedding", "query_embedding_requests", "supported")}, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["stripped", "compare"])
    ap.add_argument("--request-tokens", type=int, default=80_000, help="Voyage 한 요청의 글자 수 상한(토큰 어림)")
    ap.add_argument("--min-interval", type=float, default=0.0)
    ap.add_argument("--fake-embeddings", action="store_true")
    ap.add_argument("out")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--shuffle-gold", action="store_true")
    a = ap.parse_args()
    if a.mode == "compare":
        return run_compare(a)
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
