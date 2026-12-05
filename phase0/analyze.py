"""
Phase 0 analysis: turns a measurement log (or all logs) into the numbers the
plan asks for -- % resolved at Tier 0/1 vs needing Tier 2, and the UIA
latency distribution, overall and per app.

Usage:
    python analyze.py                      # summarize every log in logs/
    python analyze.py logs/session-x.jsonl  # summarize one file
"""

import glob
import json
import sys
from collections import defaultdict
from pathlib import Path


def percentile(sorted_vals, p):
    if not sorted_vals:
        return None
    k = (len(sorted_vals) - 1) * (p / 100)
    f = int(k)
    c = min(f + 1, len(sorted_vals) - 1)
    if f == c:
        return sorted_vals[f]
    return sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f)


def load_records(paths):
    records = []
    for path in paths:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return records


def latency_stats(latencies):
    latencies = sorted(latencies)
    if not latencies:
        return {}
    return {
        "n": len(latencies),
        "mean_ms": round(sum(latencies) / len(latencies), 3),
        "p50_ms": round(percentile(latencies, 50), 3),
        "p90_ms": round(percentile(latencies, 90), 3),
        "p99_ms": round(percentile(latencies, 99), 3),
        "max_ms": round(max(latencies), 3),
    }


def summarize(records):
    total = len(records)
    if total == 0:
        print("No events in log(s).")
        return

    tier_counts = defaultdict(int)
    all_latencies = []
    per_tier_latencies = defaultdict(list)
    per_process = defaultdict(lambda: {"tier1": 0, "tier2": 0})
    per_category = defaultdict(int)

    for r in records:
        tier = r.get("tier_reached")
        tier_counts[tier] += 1
        lat = r.get("uia_ms")
        if lat is not None:
            all_latencies.append(lat)
            per_tier_latencies[tier].append(lat)
        proc = r.get("process") or "unknown"
        if tier == 1:
            per_process[proc]["tier1"] += 1
        else:
            per_process[proc]["tier2"] += 1
        per_category[r.get("cursor_category") or "unknown"] += 1

    resolved = tier_counts.get(1, 0)
    needs_vision = tier_counts.get(2, 0)

    print(f"=== Phase 0 summary ({total} events) ===\n")
    print(f"Resolved at Tier 0/1 (no vision needed): {resolved} ({100*resolved/total:.1f}%)")
    print(f"Needed Tier 2 (vision fallback):         {needs_vision} ({100*needs_vision/total:.1f}%)\n")

    print("--- UIA lookup latency (Tier 1 query), overall ---")
    for k, v in latency_stats(all_latencies).items():
        print(f"  {k}: {v}")

    print("\n--- Latency by tier reached ---")
    for tier in sorted(t for t in per_tier_latencies if t is not None):
        label = "Tier 1 (resolved)" if tier == 1 else "Tier 2 (unresolved -> vision)"
        print(f"  {label}:")
        for k, v in latency_stats(per_tier_latencies[tier]).items():
            print(f"    {k}: {v}")

    print("\n--- Cursor shape category breakdown ---")
    for cat, n in sorted(per_category.items(), key=lambda kv: -kv[1]):
        print(f"  {cat}: {n} ({100*n/total:.1f}%)")

    print("\n--- Per-app resolution rate (sorted by volume) ---")
    ranked = sorted(per_process.items(), key=lambda kv: -(kv[1]["tier1"] + kv[1]["tier2"]))
    for proc, counts in ranked[:25]:
        t1, t2 = counts["tier1"], counts["tier2"]
        app_total = t1 + t2
        pct = 100 * t1 / app_total if app_total else 0
        print(f"  {proc:30s} n={app_total:5d}  tier0/1={pct:5.1f}%")


def main():
    if len(sys.argv) > 1:
        paths = sys.argv[1:]
    else:
        paths = sorted(glob.glob(str(Path(__file__).parent / "logs" / "*.jsonl")))
        if not paths:
            sys.exit("No logs found in logs/. Run measure.py first.")

    records = load_records(paths)
    summarize(records)


if __name__ == "__main__":
    main()
