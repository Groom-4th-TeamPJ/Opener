#!/usr/bin/env python3
"""Voyage 무료 한도 확인 (r132 AR-3) - 작은 임베딩 요청을 쉬지 않고 보내 첫 429 나 8번째 응답에서 멈춘다 (키·헤더는 기록하지 않는다)
사용: voyage_probe_free.py OUT_JSON"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "eval", "rag"))
import ragio  # noqa: E402

key = ragio.load_key("VOYAGE_API_KEY")
recs = []
for i in range(8):
    status, vecs, tokens, _, body = ragio.voyage_embed(key, "voyage-4", ["프로브 문장 %d: 삼각형의 넓이를 구하는 방법" % i], "query")
    rec = {"request": i + 1, "status": status, "tokens": tokens}
    if status != 200:
        rec["body"] = body
        recs.append(rec)
        break
    recs.append(rec)
out = {"model": "voyage-4", "requests": len(recs), "records": recs,
       "free_allowance_confirmed": any(r["status"] == 429 and "not yet added your payment method" in json.dumps(r.get("body"), ensure_ascii=False) for r in recs)}
os.makedirs(os.path.dirname(os.path.abspath(sys.argv[1])), exist_ok=True)
json.dump(out, open(sys.argv[1], "w"), ensure_ascii=False, indent=2)
print(json.dumps(out, ensure_ascii=False))
