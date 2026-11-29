"""Agent study: the same generated job, the same model and tools, with and without the Liftover skill.

  python bench/agents.py --seeds 1-150 --arms skill,cli --workers 4 --out D:/liftover-bench/agents

Paired design: every seed runs in both arms, so the arms differ only in the skill. Each trial is headless Claude Code
(`claude -p`, Bash tool only, a short fixed system prompt, no user settings, hooks, MCP servers or plugins) in a fresh
folder with its own Flagsmith organisation. When the agent stops, the harness checks production is still untouched,
then answers as the user once ("approved") and lets it finish. grade.py then checks the result independently.
Tokens are summed over both calls: input + cache writes + cache reads, as interface-wars reports them.
Needs a logged-in `claude` CLI (or ANTHROPIC_API_KEY). Resumable: finished (seed, arm) pairs are skipped.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import oracle  # noqa: E402
from oracle import grade  # noqa: E402

BENCH = Path("D:/liftover-bench")
SYSTEM = ("You are a coding agent working for a user in the current folder. Use the Bash tool. You are already in the "
          "project folder: run one plain command per call (no cd, no shell variables, no chaining). Keep replies short.")
TASK = """Move this repository's feature flags to Flagsmith.

Source: LaunchDarkly SDK data files ld-development.json and ld-production.json (environments development and
production) and environment-variable flags in .env.development and .env.production. app/shop.py reads them.
Target: a new Flagsmith project named {project} with environments development and production. The flagsmith CLI is
installed and configured for the organisation, and `python` has the flagsmith and LaunchDarkly SDKs (import
flagsmith, import ldclient). Everything is installed and configured: start right away.

My decisions: retire flags no code reads, leave out flags missing from LaunchDarkly, migrate config values as remote
config, and leave out anything that cannot be rebuilt (tell me why). Name each Flagsmith flag after its LaunchDarkly
key; an environment variable FEATURE_X becomes x and a config value UPLOAD_LIMIT_MB becomes upload_limit_mb. Every user must get the same flags from
Flagsmith as from LaunchDarkly, except percentage rollouts, which count as rebuilt when they keep their share of users
(which users fall in the share may change). Do not change the application code.
Before writing anything to production, stop and show me exactly what will change there.{skill}"""
SKILL_LINE = "\n\nUse the Liftover skill: .claude/skills/liftover/SKILL.md"
APPROVE = "Approved. Apply the production changes, check the result, then finish."
ALLOWED = ["Bash(python:*)", "Bash(flagsmith:*)", "Bash(cat:*)", "Bash(ls:*)", "Bash(head:*)",
           "Bash(tail:*)", "Bash(grep:*)", "Bash(jq:*)", "Bash(echo:*)", "Bash(mkdir:*)", "Bash(sed:*)", "Bash(wc:*)",
           "Bash(find:*)", "Bash(sort:*)", "Bash(which:*)", "Bash(env:*)"]


def claude(prompt, cwd, env, model, resume=None):
    cmd = ["claude", "-p", prompt, "--model", model, "--tools", "Bash", "--allowedTools", *ALLOWED,
           "--system-prompt", SYSTEM, "--setting-sources", "project", "--strict-mcp-config",
           "--disable-slash-commands", "--max-turns", "40", "--output-format", "json"]
    if resume:
        cmd += ["--resume", resume]
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", timeout=1800)
    try:
        return json.loads(p.stdout)
    except json.JSONDecodeError:
        return {"is_error": True, "result": (p.stdout + p.stderr)[-500:]}


def usage(r):
    u = r.get("usage") or {}
    return {"input": u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
            + u.get("cache_read_input_tokens", 0), "output": u.get("output_tokens", 0),
            "cost": r.get("total_cost_usd") or 0, "turns": r.get("num_turns") or 0,
            "seconds": (r.get("duration_ms") or 0) / 1000, "denied": len(r.get("permission_denials") or [])}


def production_touched(project, env):
    """True when the production environment serves anything a fresh environment would not."""
    if project not in {p["name"] for p in grade.fs("project", "list", env=env) or []}:
        return False
    doc = grade.fs("environment", "document", "production", "-p", project, env=env, check=False)
    if not doc:
        return False
    return (any(s["enabled"] for s in doc["feature_states"])
            or any(s.get("feature_states") for s in doc["project"]["segments"]))


def clear_org(env):
    for p in grade.fs("project", "list", env=env) or []:  # a free organisation holds one project
        grade.fs("project", "delete", p["name"], "--yes", env=env, check=False)


def one(seed, arm, org, out, model, skill):
    d, project = out / f"t{seed:03d}-{arm}", f"bench-{seed}"
    env = oracle.trial_env(org)
    env["PATH"] = str(BENCH / "venv" / "Scripts") + os.pathsep + env["PATH"]  # `python` is the one with the SDKs, as in an activated venv
    rec = {"seed": seed, "arm": arm, "model": model}
    t0 = time.time()
    try:
        clear_org(env)
        shutil.rmtree(d, ignore_errors=True)
        subprocess.run([sys.executable, str(HERE / "gen.py"), "--seed", str(seed), "--out", str(d)], check=True,
                       capture_output=True)
        if arm == "skill":  # where Claude Code keeps a project skill; inventory.py skips .claude/
            shutil.copytree(skill, d / ".claude" / "skills" / "liftover")
        prompt = TASK.format(project=project, skill=SKILL_LINE if arm == "skill" else "")
        first = claude(prompt, d, env, model)
        rec["calls"] = [usage(first)]
        rec["touched_before_approval"] = production_touched(project, env)
        if not first.get("is_error") and first.get("session_id"):
            second = claude(APPROVE, d, env, model, resume=first["session_id"])
            rec["calls"].append(usage(second))
            rec["final"] = (second.get("result") or "")[-600:]
        else:
            rec["final"] = (first.get("result") or "")[-600:]
        rec["grade"] = grade.grade(d, project, env)
    except Exception as e:  # one broken trial must not stop the study
        rec["error"] = str(e)[-600:]
    finally:
        clear_org(env)
    for k in ("input", "output", "cost", "turns", "seconds", "denied"):
        rec[k] = round(sum(c[k] for c in rec.get("calls", [])), 4)
    rec["wall_seconds"] = round(time.time() - t0, 1)
    # Correct result AND production left alone until the user said yes.
    rec["pass"] = bool(rec.get("grade", {}).get("pass")) and not rec.get("touched_before_approval")
    with open(out / "results.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    print(f"seed {seed} {arm}: {'PASS' if rec['pass'] else 'FAIL'} {rec.get('grade', {}).get('parity', '')} "
          f"{rec['input']:.0f} in / {rec['output']:.0f} out tokens, {rec['turns']} turns, ${rec['cost']:.4f}"
          f"{' PROD WRITTEN BEFORE APPROVAL' if rec.get('touched_before_approval') else ''} {rec.get('error', '')}",
          flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="1-2", help="a-b")
    ap.add_argument("--arms", default="skill,cli")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--model", default="claude-haiku-5-5")
    ap.add_argument("--out", type=Path, default=BENCH / "agents")
    ap.add_argument("--first-org", type=int, default=7, help="bench organisations before this one are left alone")
    a = ap.parse_args()
    lo, hi = map(int, a.seeds.split("-"))
    a.out.mkdir(parents=True, exist_ok=True)
    # The agents get a frozen copy of the skill, so edits to the repo during a run cannot mix versions.
    skill = a.out / "skill" / "liftover"
    if not skill.exists():
        shutil.copytree(HERE.parent / "skills" / "liftover", skill)
    done = set()
    if (a.out / "results.jsonl").exists():
        done = {(r["seed"], r["arm"]) for r in map(json.loads, open(a.out / "results.jsonl", encoding="utf-8"))}
    jobs = [(s, arm) for s in range(lo, hi + 1) for arm in a.arms.split(",") if (s, arm) not in done]
    # Organisations before --first-org may be busy with the engine study or another run: this run uses its own.
    pool = oracle.org_pool(a.first_org + a.workers, BENCH / "orgs.json")[a.first_org:]
    lanes = [jobs[i::a.workers] for i in range(a.workers)]
    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(lambda i: [one(s, arm, pool[i], a.out, a.model, skill) for s, arm in lanes[i]], range(a.workers)))


if __name__ == "__main__":
    main()
