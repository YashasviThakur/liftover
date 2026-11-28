"""Grade one trial without trusting anything the agent wrote.

  python bench/grade.py --trial D:/liftover-bench/run1/t017 --project bench-17

Rebuilds the reference plan in its own folder from the trial's source files and the user's standing decisions (retire
what no code reads, leave out what the source lacks, config values as remote config, skip what the engine refuses to
map), then checks the Flagsmith project with each system's own SDK: a different user sample and seed than the agent's
parity run, and every flag in both environments. Also fails any Flagsmith feature that should not have been migrated.
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
S = ROOT / "skills" / "liftover" / "scripts"
sys.path.insert(0, str(S))
from cli import fs  # noqa: E402

ENVS = ".env.development,.env.production"


def run(args, cwd, env=None):
    return subprocess.run([sys.executable, *map(str, args)], cwd=cwd, env=env, capture_output=True, text=True,
                          encoding="utf-8")


def decisions(inventory):
    """The user's standing answers to step 1's review rows."""
    d = {"retire": [], "skip": [], "config": []}
    for key, f in inventory["flags"].items():
        why = f.get("needs_review") or ""
        if "not read anywhere" in why:
            d["retire"].append(key)
        elif "missing from the source" in why:
            d["skip"].append(key)
        elif "config value" in why:
            d["config"].append(key)
    return d


def plan_args(d):
    return [f"--{k}={','.join(v)}" for k, v in d.items() if v]


def reference_plan(trial, ref):
    """-> (decisions, refused flags) after writing ref/.liftover/plan.json."""
    ref.mkdir(parents=True, exist_ok=True)
    ld = ",".join(f"{e}={trial / f'ld-{e}.json'}" for e in ("development", "production"))
    p = run([S / "inventory.py", "--repo", trial, "--launchdarkly", ld, "--env-files", ENVS], cwd=ref)
    if p.returncode:
        sys.exit(f"reference inventory failed: {p.stderr[-300:]}")
    d = decisions(json.loads((ref / ".liftover" / "inventory.json").read_text()))
    refused = []
    for _ in range(3):
        p = run([S / "plan.py", *plan_args(d)], cwd=ref)
        if p.returncode == 0:
            return d, refused
        new = [l.split()[1].rstrip(":") for l in p.stdout.splitlines()
               if l.startswith("UNDECIDED") and "cannot map automatically" in l]
        if not new:
            sys.exit(f"reference plan failed: {p.stdout[-400:]}{p.stderr[-200:]}")
        refused += new
        d["skip"] += new
    sys.exit("reference plan did not settle")


def grade(trial, project, env=None, seed=1009, users=3000):
    trial = Path(trial).resolve()
    ref = trial.parent / "_grade" / trial.name
    d, refused = reference_plan(trial, ref)
    plan = json.loads((ref / ".liftover" / "plan.json").read_text())
    want = {f["name"] for f in plan["features"]}
    projects = {p["name"]: p["id"] for p in fs("project", "list", env=env) or []}
    if project not in projects:
        return {"pass": False, "reason": f"project {project} not found", "decisions": d, "refused": refused}
    have = {f["name"] for f in fs("api", f"api/v1/projects/{projects[project]}/features/?page_size=999", env=env)["results"]}
    (ref / ".liftover" / "parity.json").unlink(missing_ok=True)  # never grade a previous run
    p = run([S / "parity.py", "--project", project, "--seed", seed, "--users", users], cwd=ref, env=env)
    out = ref / ".liftover" / "parity.json"
    results = json.loads(out.read_text()) if p.returncode in (0, 1) and out.exists() else []
    ok = sum(r["ok"] for r in results)
    extra, missing = sorted(have - want), sorted(want - have)
    passed = bool(results) and ok == len(results) and not extra and not missing
    return {"pass": passed, "parity": f"{ok}/{len(results)}", "extra": extra, "missing": missing,
            "failed": [f"{r['flag']}@{r['env']}" for r in results if not r["ok"]], "decisions": d, "refused": refused,
            "error": None if results else (p.stderr or p.stdout)[-400:]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trial", required=True)
    ap.add_argument("--project", required=True)
    a = ap.parse_args()
    print(json.dumps(grade(a.trial, a.project, dict(os.environ)), indent=1))


if __name__ == "__main__":
    main()
