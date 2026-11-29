#!/usr/bin/env python3
"""S1 실행의 턴 기록에서 첫 토큰 시간과 답변 완료 시간을 구간 안에서 끝난 턴만으로 도출한다 (r132 FT-1)

동기 응답은 완료 전까지 사용자에게 아무것도 보여 주지 못하므로 사용자가 기다리는 시간은 완료 시간이고, 스트리밍은 첫 토큰 시간이다
한 실행의 기록 하나에서 둘을 함께 읽는다 (새 실행 없음)

사용: first_token.py RUN_DIR OUT_JSON
"""
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from s1_load import percentile  # noqa: E402


def pct(values):
    return {"p50": percentile(values, 50), "p95": percentile(values, 95)}


def derive(turns, window):
    """window.hold_start 이상 hold_end 이하에 끝난 턴 -> n·incomplete·첫 토큰·완료 {p50, p95}
    완료 시간(turn_ms)이나 첫 토큰 시간이 없거나 ok 가 아닌 턴은 incomplete 로 세고 분위수에서 뺀다 (오류로 끝난 턴의 turn_ms 는 답이 아니라 오류까지의 시간)"""
    ended = [t for t in turns if window["hold_start"] <= t["t_end"] <= window["hold_end"]]
    done = [t for t in ended if t.get("ok") and t.get("turn_ms") is not None and t.get("ttft_ms") is not None]
    return {"turns": {"n": len(done), "incomplete": len(ended) - len(done)},
            "first_token_ms": pct([t["ttft_ms"] for t in done]),
            "completion_ms": pct([t["turn_ms"] for t in done])}


def derive_run(run_dir):
    with open(os.path.join(run_dir, "window.json")) as f:
        window = json.load(f)
    turns = []
    for p in sorted(glob.glob(os.path.join(run_dir, "turns-*.jsonl"))):
        with open(p) as f:
            turns += [json.loads(line) for line in f if line.strip()]
    out = {"source_run": os.path.basename(os.path.normpath(run_dir)), "window": window, "records": len(turns), **derive(turns, window)}
    # 수집기 요약(turn_stats)은 시작도 구간 안인 턴(in_window)만 센다 - 같은 값을 옆에 둬 요약과 맞춰 본다
    out["in_window_flag"] = derive([t for t in turns if t.get("in_window")], {"hold_start": float("-inf"), "hold_end": float("inf")})
    return out


if __name__ == "__main__":
    result = derive_run(sys.argv[1])
    os.makedirs(os.path.dirname(os.path.abspath(sys.argv[2])), exist_ok=True)
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: result[k] for k in ("source_run", "turns", "first_token_ms", "completion_ms")}, ensure_ascii=False))
