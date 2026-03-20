#!/usr/bin/env python3
"""Analyze arb opportunities CSV for patterns."""
import csv
from collections import Counter, defaultdict
from datetime import datetime

rows = []
with open("user_data/arb-opportunities.csv") as f:
    reader = csv.DictReader(f)
    for row in reader:
        try:
            row["net_profit_pct"] = float(row["net_profit_pct"])
            row["spread_pct"] = float(row["spread_pct"])
            row["ts"] = float(row["timestamp"])
            rows.append(row)
        except (ValueError, KeyError):
            continue

print(f"Total opportunities: {len(rows)}")
t0 = datetime.fromtimestamp(rows[0]["ts"])
t1 = datetime.fromtimestamp(rows[-1]["ts"])
print(f"Time span: {t0:%Y-%m-%d %H:%M} to {t1:%Y-%m-%d %H:%M}")
hours = (rows[-1]["ts"] - rows[0]["ts"]) / 3600
print(f"Duration: {hours:.1f} hours")
print(f"Rate: {len(rows)/max(hours,1):.1f} opportunities/hour")
print()

# By type
type_counts = Counter(r["type"] for r in rows)
print("=== By Type ===")
for t, c in type_counts.most_common():
    avg_net = sum(r["net_profit_pct"] for r in rows if r["type"] == t) / c
    print(f"  {t}: {c} opportunities, avg net profit: {avg_net:.4f}%")

# By route (top 10)
route_counts = Counter(r["route"] for r in rows)
print("\n=== Top 10 Routes ===")
for route, count in route_counts.most_common(10):
    route_rows = [r for r in rows if r["route"] == route]
    avg_net = sum(r["net_profit_pct"] for r in route_rows) / len(route_rows)
    max_net = max(r["net_profit_pct"] for r in route_rows)
    print(f"  {route:50s} count={count:4d}  avg={avg_net:.4f}%  max={max_net:.4f}%")

# By pair
pairs = defaultdict(list)
for r in rows:
    pair = r["route"].split(":")[0]
    pairs[pair].append(r)

print("\n=== By Pair ===")
for pair in sorted(pairs.keys()):
    rr = pairs[pair]
    avg_net = sum(r["net_profit_pct"] for r in rr) / len(rr)
    max_net = max(r["net_profit_pct"] for r in rr)
    print(f"  {pair:15s} count={len(rr):4d}  avg={avg_net:.4f}%  max={max_net:.4f}%")

# Distribution of net profit
print("\n=== Net Profit Distribution ===")
brackets = [(0, 0.01), (0.01, 0.05), (0.05, 0.1), (0.1, 0.5), (0.5, 1.0), (1.0, 100)]
for lo, hi in brackets:
    c = sum(1 for r in rows if lo <= r["net_profit_pct"] < hi)
    pct = c / len(rows) * 100
    print(f"  {lo:.2f}% - {hi:.2f}%: {c:4d} ({pct:.1f}%)")

# Fee impact
avg_spread = sum(r["spread_pct"] for r in rows) / len(rows)
avg_net = sum(r["net_profit_pct"] for r in rows) / len(rows)
print(f"\n=== Fee Impact ===")
print(f"  Avg gross spread: {avg_spread:.4f}%")
print(f"  Avg net profit:   {avg_net:.4f}%")
print(f"  Avg fee drag:     {avg_spread - avg_net:.4f}%")
