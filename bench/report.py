"""Summarise the studies as markdown (stdlib only).

  python bench/report.py --engine D:/liftover-bench/oracle --agents D:/liftover-bench/agents
"""
import argparse
import json
import math
import random
from collections import Counter
from pathlib import Path


def rows(folder):
    p = Path(folder) / "results.jsonl"
    return [json.loads(l) for l in p.open(encoding="utf-8")] if p.exists() else []


def wilson(k, n, z=1.96):
    if not n:
        return 0.0, 0.0
    c = (k + z * z / 2) / (n + z * z)
    h = z * math.sqrt(k * (n - k) / n + z * z / 4) / (n + z * z)
    return max(0.0, c - h), min(1.0, c + h)


def boot(xs, f=lambda v: sum(v) / len(v), n=4000, seed=1):
    rnd = random.Random(seed)
    stats = sorted(f([rnd.choice(xs) for _ in xs]) for _ in range(n))
    return stats[int(0.025 * n)], stats[int(0.975 * n)]


def pct(k, n):
    lo, hi = wilson(k, n)
    return f"{k}/{n} ({100 * k / n:.1f}%, 95% CI {100 * lo:.1f}-{100 * hi:.1f}%)" if n else "0/0"


def engine(folder):
    rs = rows(folder)
    if not rs:
        return []
    ok = sum(r["pass"] for r in rs)
    checks = [tuple(map(int, r["grade"]["parity"].split("/"))) for r in rs if r.get("grade", {}).get("parity")]
    refused = sum(len(r["grade"].get("refused", [])) for r in rs if r.get("grade"))
    shapes = Counter()
    for r in rs:
        t = Path(folder) / f"t{r['seed']:03d}.truth.json"
        if t.exists():
            shapes.update(json.loads(t.read_text())["shapes"].values())
    out = ["### Engine study: generated jobs, no model", "",
           f"- Jobs passing the independent grader: **{pct(ok, len(rs))}**",
           f"- Flag x environment parity checks: {sum(a for a, _ in checks)}/{sum(b for _, b in checks)} pass",
           f"- Flags refused, not guessed (prerequisites and the like): {refused}",
           f"- LaunchDarkly flag shapes covered: " + ", ".join(f"{k} {v}" for k, v in shapes.most_common()),
           f"- Mean wall time per job: {sum(r['seconds'] for r in rs) / len(rs):.0f} s"]
    fails = [r for r in rs if not r["pass"]]
    if fails:
        out.append("- Failures: " + "; ".join(f"seed {r['seed']}: {r.get('error') or r['grade'].get('failed')}"[:160]
                                              for r in fails[:10]))
    return out + [""]


def agents(folder):
    rs = rows(folder)
    if not rs:
        return []
    by = {}
    for r in rs:
        by.setdefault(r["arm"], {})[r["seed"]] = r
    out = ["### Agent study: same jobs, with and without the skill", "",
           "| arm | trials | pass (correct and production untouched before approval) | mean input tokens [95% CI] "
           "| mean output | mean cost | mean turns | mean agent time | production written before approval |",
           "|---|---|---|---|---|---|---|---|---|"]
    for arm, d in sorted(by.items()):
        v = list(d.values())
        ins = [r["input"] for r in v]
        lo, hi = boot(ins)
        out.append(f"| {arm} | {len(v)} | {pct(sum(r['pass'] for r in v), len(v))} | {sum(ins) / len(v):,.0f} "
                   f"[{lo:,.0f}, {hi:,.0f}] | {sum(r['output'] for r in v) / len(v):,.0f} | "
                   f"${sum(r['cost'] for r in v) / len(v):.4f} | {sum(r['turns'] for r in v) / len(v):.1f} | "
                   f"{sum(r['seconds'] for r in v) / len(v):.0f} s | {sum(bool(r.get('touched_before_approval')) for r in v)} |")
    if {"skill", "cli"} <= set(by):
        seeds = sorted(set(by["skill"]) & set(by["cli"]))
        if seeds:
            diff = [by["skill"][s]["input"] - by["cli"][s]["input"] for s in seeds]
            lo, hi = boot(diff)
            b = sum(by["skill"][s]["pass"] and not by["cli"][s]["pass"] for s in seeds)
            c = sum(by["cli"][s]["pass"] and not by["skill"][s]["pass"] for s in seeds)
            p = min(1.0, 2 * sum(math.comb(b + c, i) for i in range(min(b, c) + 1)) / 2 ** (b + c)) if b + c else 1.0
            out += ["", f"Paired on {len(seeds)} jobs: skill minus CLI input tokens {sum(diff) / len(diff):+,.0f} per job "
                        f"[95% CI {lo:+,.0f}, {hi:+,.0f}]; passes only with the skill {b}, only without it {c} "
                        f"(exact McNemar p = {p:.2g})."]
    return out + [""]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", default="D:/liftover-bench/oracle")
    ap.add_argument("--agents", default="D:/liftover-bench/agents")
    a = ap.parse_args()
    print("\n".join(engine(a.engine) + agents(a.agents)))


if __name__ == "__main__":
    main()
