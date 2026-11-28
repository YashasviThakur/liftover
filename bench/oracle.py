"""Engine study, no model: run the skill's own scripts on many generated jobs and grade each one independently.

  python bench/oracle.py --seeds 1-60 --workers 4 --out D:/liftover-bench/oracle

Each worker owns one sandbox organisation (a free organisation holds one project). Per seed: generate the job, then
inventory -> plan (the user's standing decisions; refused flags skipped) -> apply dry run -> --execute (non-production,
then the production rehearsal on a throwaway clone) -> --confirm-production -> parity, then grade.py with its own user
sample, then roll the project back. One JSON line per trial in <out>/results.jsonl.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
S = ROOT / "skills" / "liftover" / "scripts"
sys.path.insert(0, str(ROOT / "sandbox"))
sys.path.insert(0, str(HERE))
from bootstrap import call, load_env  # noqa: E402
import grade  # noqa: E402


def org_pool(n, path):
    """n bench organisations, each with an admin API key; secrets kept in path (outside the repo), never printed."""
    pool = json.loads(path.read_text()) if path.exists() else []
    if len(pool) < n:
        env = load_env()
        token = call("POST", "/auth/login/", {"email": env["FLAGSMITH_ADMIN_EMAIL"],
                                              "password": env["FLAGSMITH_ADMIN_PASSWORD"]})["key"]
        orgs = {o["name"]: o for o in call("GET", "/organisations/", token=token)["results"]}
        for i in range(len(pool), n):
            name = f"Liftover Bench {i + 1}"
            org = orgs.get(name) or call("POST", "/organisations/", {"name": name}, token=token)
            key = call("POST", f"/organisations/{org['id']}/master-api-keys/",
                       {"name": "liftover-bench", "is_admin": True}, token=token)["key"]
            pool.append({"org": org["id"], "key": key})
        path.write_text(json.dumps(pool))
    return pool[:n]


def trial_env(org):
    env = {k: v for k, v in os.environ.items() if not k.startswith("FLAGSMITH_")}
    env.update(FLAGSMITH_API_URL="http://localhost:8000", FLAGSMITH_API_KEY=org["key"],
               FLAGSMITH_API_KEY_localhost_8000=org["key"], FLAGSMITH_ORGANISATION=str(org["org"]),
               PYTHONIOENCODING="utf-8")
    return env


def step(rec, name, args, cwd, env, ok=(0,)):
    t = time.time()
    p = subprocess.run([sys.executable, *map(str, args)], cwd=cwd, env=env, capture_output=True, text=True,
                       encoding="utf-8")
    rec["steps"][name] = round(time.time() - t, 1)
    if p.returncode not in ok:
        raise RuntimeError(f"{name} exit {p.returncode}: {(p.stdout + p.stderr).strip()[-500:]}")
    return p.stdout


def one(seed, org, out):
    d, project, env = out / f"t{seed:03d}", f"bench-{seed}", trial_env(org)
    rec = {"seed": seed, "org": org["org"], "steps": {}}
    t0 = time.time()
    try:
        subprocess.run([sys.executable, str(HERE / "gen.py"), "--seed", str(seed), "--out", str(d)], check=True,
                       capture_output=True)
        step(rec, "inventory", [S / "inventory.py", "--repo", ".", "--launchdarkly",
                                "development=ld-development.json,production=ld-production.json",
                                "--env-files", grade.ENVS], d, env)
        dec = grade.decisions(json.loads((d / ".liftover" / "inventory.json").read_text()))
        for _ in range(3):
            o = step(rec, "plan", [S / "plan.py", *grade.plan_args(dec)], d, env, ok=(0, 2))
            refused = [l.split()[1].rstrip(":") for l in o.splitlines() if "cannot map automatically" in l]
            if not refused:
                break
            dec["skip"] += refused
        rec["decisions"] = dec
        dry = step(rec, "dry_run", [S / "apply.py", "--project", project], d, env)
        tok = re.search(r"confirm-production ([0-9a-f]{8})", dry)
        step(rec, "execute", [S / "apply.py", "--project", project, "--execute"], d, env)
        rec["rehearsal"] = json.loads((d / ".liftover" / "rehearsal.json").read_text()) if tok else None
        if tok:
            step(rec, "production", [S / "apply.py", "--project", project, "--execute", "--confirm-production",
                                     tok[1]], d, env)
        o = step(rec, "parity", [S / "parity.py", "--project", project], d, env, ok=(0, 1))
        rec["own_parity"] = o.strip().splitlines()[-1].split()[0]
        rec["grade"] = grade.grade(d, project, env)
    except Exception as e:  # one broken trial must not stop the study
        rec["error"] = str(e)[-600:]
    finally:
        if (d / ".liftover" / "applied.json").exists():
            subprocess.run([sys.executable, S / "apply.py", "--rollback", "--execute"], cwd=d, env=env,
                           capture_output=True)
    rec["seconds"] = round(time.time() - t0, 1)
    rec["pass"] = bool(rec.get("grade", {}).get("pass"))
    with open(out / "results.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    print(f"seed {seed}: {'PASS' if rec['pass'] else 'FAIL'} {rec.get('grade', {}).get('parity', '')} "
          f"{rec['seconds']}s {rec.get('error', '') or rec.get('grade', {}).get('failed', '')}", flush=True)
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="1-10", help="a-b")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", type=Path, default=Path("D:/liftover-bench/oracle"))
    a = ap.parse_args()
    lo, hi = map(int, a.seeds.split("-"))
    a.out.mkdir(parents=True, exist_ok=True)
    pool = org_pool(a.workers, a.out.parent / "orgs.json")
    seeds = list(range(lo, hi + 1))
    with ThreadPoolExecutor(a.workers) as ex:
        # worker i always uses organisation i: a free organisation holds one project at a time
        lanes = [seeds[i::a.workers] for i in range(a.workers)]
        list(ex.map(lambda i: [one(s, pool[i], a.out) for s in lanes[i]], range(a.workers)))


if __name__ == "__main__":
    main()
