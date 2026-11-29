#!/usr/bin/env python3
"""그림 코드 갈래 구성 방식에 대한 비교의 민감도 (r132 AR-4, Ruling R132-15) - 새 검색·임베딩·LLM 요청 없음
입력: result.json 의 per_question_asy_gold(저장된 순위) · 질문 파일 둘 · 원본 레코드 파일 · gold-lines.json(정답 청크 id -> 원본 줄 번호, 읽기 전용 SELECT 한 번으로 받은 것)
  multi_chunk_gold   : 정답 청크가 둘 이상인 그림 질문 (색인이 그 레코드를 여러 행으로 들고 있어 갈래에서 행이 지워진 레코드)
  loader_would_split : 그림 코드를 남긴 원문이 로더 분할기의 한도(800 토큰)를 넘는 레코드가 정답인 그림 질문
토큰 수는 TokenCount.java(jtokkit cl100k_base, Spring AI TokenTextSplitter 와 같은 계수기)를 java 단일 파일 실행으로 돌린다
사용: asy_sensitivity.py OUT_JSON
"""
import base64
import glob
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import asy_experiment  # noqa: E402
import asy_recall  # noqa: E402

R = "/Users/mskim/Desktop/PJ/Opener/.cascade/r132/measure/asy-recall/"
RAG = os.path.join(os.path.dirname(os.path.dirname(HERE)), "backend", "eval", "rag")
LIMIT = 800
LIMIT_SOURCE = "backend/src/main/java/spring/backend/domain/chat/config/SpringAiConfig.java:16,22-23 (new TokenTextSplitter(), default 800 tokens), applied at DocumentServiceImpl.java:126"
UNIT = "tokens (cl100k_base by jtokkit 1.1.0, the counter of Spring AI's TokenTextSplitter), counted on the loader's content string of the raw record with figure code"


def token_counts(records):
    jar = sorted(glob.glob(os.path.expanduser("~/.gradle/caches/modules-2/files-2.1/com.knuddels/jtokkit/*/*/jtokkit-*.jar")))
    jar = [j for j in jar if not j.endswith("-sources.jar")]
    if not jar:
        raise SystemExit("jtokkit jar not in the local Gradle cache")
    stdin = "".join(f"{line}\t{base64.b64encode(text.encode()).decode()}\n" for line, text in records.items())
    p = subprocess.run(["java", "-cp", jar[-1], os.path.join(HERE, "TokenCount.java")], input=stdin, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("TokenCount: " + p.stderr[:300])
    return {int(a): int(b) for a, b in (l.split("\t") for l in p.stdout.splitlines())}


def main():
    out_path = sys.argv[1]
    res = json.load(open(R + "result.json"))
    ranks = res["per_question_asy_gold"]
    qs = {q["id"]: q for f in ("retrieval_eval.jsonl", "retrieval_eval_asy_extra.jsonl")
          for q in (json.loads(l) for l in open(os.path.join(RAG, f), encoding="utf-8") if l.strip())}
    gold_line = json.load(open(R + "gold-lines.json"))
    recs, _ = asy_experiment.asy_records()
    counts = token_counts({r["line"]: r["with_asy"] for r in recs})
    over = asy_recall.lines_over_limit(counts, LIMIT)
    by_id = {q["id"]: q for q in ranks}
    multi = [i for i in asy_recall.multi_chunk_questions([qs[q["id"]] for q in ranks])]
    lines_of = {i: sorted({gold_line[g] for g in qs[i]["gold_ids"]}) for i in by_id}
    split_ids = [i for i in by_id if any(l in over for l in lines_of[i])]
    out = {
        "rule": "R132-15", "asy_gold_questions": len(ranks),
        "multi_chunk_gold": {"n": len(multi), "ids": multi, "ranks": {i: {"stripped": by_id[i]["rank_stripped"], "with_asy": by_id[i]["rank_with_asy"]} for i in multi}},
        "single_chunk_gold": {"n": len(ranks) - len(multi), **{k: v for k, v in asy_recall.sensitivity(ranks, set(multi)).items() if k != "n"}},
        "loader_would_split": {"limit": LIMIT, "limit_source": LIMIT_SOURCE, "unit": UNIT, "n": len(split_ids), "ids": split_ids,
                               "ranks": {i: {"stripped": by_id[i]["rank_stripped"], "with_asy": by_id[i]["rank_with_asy"]} for i in split_ids},
                               "records_over_limit_of_775": len(over), "records": len(counts)},
        "loader_unsplit_gold": {"n": len(ranks) - len(split_ids), **{k: v for k, v in asy_recall.sensitivity(ranks, set(split_ids)).items() if k != "n"}},
        "multi_or_split_left_out": {"n_left_out": len(set(multi) | set(split_ids)), **asy_recall.sensitivity(ranks, set(multi) | set(split_ids))},
        "rows": {"stripped": res["scratch"]["corpus_rows_stripped"], "with_asy": res["scratch"]["corpus_rows_stripped"] - res["scratch"]["chunk_rows_deleted_for_multi_chunk_records"],
                 "deleted": res["scratch"]["chunk_rows_deleted_for_multi_chunk_records"]},
        "embedding_requests": 0,
        "inputs": {"result": "measure/asy-recall/result.json (per_question_asy_gold)", "gold_lines": "measure/asy-recall/gold-lines.json (one read-only SELECT on opener_vec_gold.vector_store_voyage_4)"},
    }
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: out[k] for k in ("asy_gold_questions", "multi_chunk_gold", "single_chunk_gold", "loader_would_split", "loader_unsplit_gold", "rows")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
