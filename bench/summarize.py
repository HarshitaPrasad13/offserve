"""Turns a benchmark's raw data (reports/bench-*.jsonl, written by bench/run.sh) into the
Markdown report: a header with the hardware and versions, one table per model version, the
gateway's extra time, and memory. Standard library only.

    python3 -I bench/summarize.py reports/bench-YYYYMMDD-HHMMSS.jsonl > report.md

Percentiles use the nearest-rank method: p is the value at position ceil(p/100 * n) in the
sorted list, so it is always a time that was really measured. Only successful requests count
towards the times; failed ones are counted in the "OK / failed" column.
"""

from __future__ import annotations

import json
import math
import sys
from collections import defaultdict


def nearest_rank(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(1, math.ceil(p / 100 * len(ordered))) - 1]


def fmt(value: float | None, scale: float = 1.0, digits: int = 1) -> str:
    return "-" if value is None else f"{value * scale:.{digits}f}"


def spread(values: list[float], digits: int) -> str:
    values = [v for v in values if v is not None]
    if not values:
        return "-"
    return f"{min(values):.{digits}f}-{max(values):.{digits}f}"


def row_stats(reqs: list[dict], repeats: dict[int, float]) -> dict:
    ok = [r for r in reqs if r["ok"]]
    rates = [
        (r["completion_tokens"] - 1) / r["decode_time"]
        for r in ok
        if r["decode_time"] and r["completion_tokens"] > 1
    ]
    per_repeat_p50 = []
    per_repeat_tput = []
    for rep, wall in sorted(repeats.items()):
        rep_ok = [r for r in ok if r["repeat"] == rep]
        per_repeat_p50.append(nearest_rank([r["latency"] for r in rep_ok], 50))
        per_repeat_tput.append(sum(r["completion_tokens"] for r in rep_ok) / wall if wall else None)
    total_wall = sum(repeats.values())
    return {
        "ok": len(ok),
        "failed": len(reqs) - len(ok),
        "ttft": [r["ttft"] for r in ok],
        "tbt": [g for r in ok for g in r["tbt"]],
        "latency": [r["latency"] for r in ok],
        "rate_p50": nearest_rank(rates, 50),
        "throughput": sum(r["completion_tokens"] for r in ok) / total_wall if total_wall else None,
        "spread_p50": per_repeat_p50,
        "spread_tput": per_repeat_tput,
    }


def main(path: str) -> int:
    lines = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    meta = next((x for x in lines if x["type"] == "meta"), {})
    versions = [x for x in lines if x["type"] == "version"]
    memory = {x["version"]: x for x in lines if x["type"] == "memory"}
    reqs: dict[tuple, list[dict]] = defaultdict(list)
    repeats: dict[tuple, dict[int, float]] = defaultdict(dict)
    for x in lines:
        if x["type"] == "request":
            reqs[(x["version"], x["path"], x["users"])].append(x)
        elif x["type"] == "repeat":
            repeats[(x["version"], x["path"], x["users"])][x["repeat"]] = x["wall"]

    out = []
    w = out.append
    w(f"# Benchmark: {meta.get('model', '?')}, {meta.get('started', '?')}")
    w("")
    w("**CPU only, no GPU.** Measured by `bench/run.sh`; raw data: "
      f"`{path.rsplit('/', 1)[-1]}`.")
    w("")
    w(f"- CPU: {meta.get('cpu', '?')} ({meta.get('cores', '?')} cores, "
      f"{meta.get('threads', '?')} threads)")
    w(f"- Memory Linux can use: {meta.get('mem_total_gib', '?')} GiB")
    w(f"- Kernel: {meta.get('kernel', '?')}; Docker: {meta.get('docker', '?')}")
    w(f"- Model server: {meta.get('llamacpp_image', '?')}")
    dirty = " (with uncommitted changes)" if meta.get("dirty") else ""
    w(f"- Commit: {meta.get('commit', '?')}{dirty}")
    w(f"- Settings: users {meta.get('users')}, {meta.get('repeats')} repeats of "
      f"{meta.get('requests')} requests, max_tokens {meta.get('max_tokens')}, temperature 0, "
      "thinking off, 2 warm-up requests per path not counted")
    for v in versions:
        w(f"- Version {v['version']}: {v['file']}, SHA-256 {v['sha256']}, "
          f"llama.cpp slots: {v['slots']}")
    w("")
    w("TTFT = time to first token; TBT = time between tokens; latency = whole answer. "
      "p50/p95 by nearest rank over all repeats. Tokens/s per request = (tokens - 1) / time "
      "from first to last token. Throughput = all tokens / all wall time. Spread = lowest and "
      "highest value of the single repeats.")

    for v in versions:
        ver = v["version"]
        w("")
        w(f"## Version {ver} ({v['file']})")
        w("")
        w("| Path | Users | OK / failed | TTFT p50 (ms) | TTFT p95 (ms) | TBT p50 (ms) "
          "| TBT p95 (ms) | Latency p50 (s) | Latency p95 (s) | Tokens/s per request (median) "
          "| Throughput (tokens/s) | Spread of p50 latency (s) | Spread of throughput |")
        w("|" + " --- |" * 13)
        users_seen = sorted({k[2] for k in reqs if k[0] == ver})
        p50 = {}
        for users in users_seen:
            for p in ("gateway", "direct"):
                key = (ver, p, users)
                if key not in reqs:
                    continue
                s = row_stats(reqs[key], repeats.get(key, {}))
                p50[(p, users)] = (nearest_rank(s["ttft"], 50), nearest_rank(s["latency"], 50))
                w(f"| {p} | {users} | {s['ok']} / {s['failed']} "
                  f"| {fmt(nearest_rank(s['ttft'], 50), 1000)} "
                  f"| {fmt(nearest_rank(s['ttft'], 95), 1000)} "
                  f"| {fmt(nearest_rank(s['tbt'], 50), 1000)} "
                  f"| {fmt(nearest_rank(s['tbt'], 95), 1000)} "
                  f"| {fmt(nearest_rank(s['latency'], 50), digits=2)} "
                  f"| {fmt(nearest_rank(s['latency'], 95), digits=2)} "
                  f"| {fmt(s['rate_p50'])} | {fmt(s['throughput'])} "
                  f"| {spread(s['spread_p50'], 2)} | {spread(s['spread_tput'], 1)} |")
        w("")
        w("Gateway minus direct (p50):")
        w("")
        w("| Users | TTFT extra (ms) | Latency extra (s) |")
        w("| --- | --- | --- |")
        for users in users_seen:
            g, d = p50.get(("gateway", users)), p50.get(("direct", users))
            if not g or not d or None in g or None in d:
                w(f"| {users} | - | - |")
                continue
            w(f"| {users} | {(g[0] - d[0]) * 1000:+.1f} | {g[1] - d[1]:+.2f} |")

    w("")
    w("## Memory")
    w("")
    w("Container = the model container's peak in `docker stats`, sampled about once a second "
      "while it ran. Docker leaves out only the file cache Linux has not used lately, so this "
      "counts llama.cpp's own memory plus the recently used part of the model file (which "
      "llama.cpp maps into memory); it grows with load. Available = MemAvailable in "
      "/proc/meminfo (all of WSL2): the whole machine's view.")
    w("")
    w("| Version | Container peak | Available before deploy | Available, loaded and idle "
      "| Available, lowest during the run |")
    w("| --- | --- | --- | --- | --- |")
    for v in versions:
        m = memory.get(v["version"])
        if not m:
            w(f"| {v['version']} | - | - | - | - |")
            continue
        mib = lambda x, d=0: "-" if x is None else f"{x:.{d}f} MiB"
        w(f"| {v['version']} | {mib(m['container_peak_mib'], 1)} | {mib(m['avail_before_mib'])} "
          f"| {mib(m['avail_idle_mib'])} | {mib(m['avail_min_mib'])} |")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
