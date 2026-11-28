"""Generate one random migration job: a LaunchDarkly project (SDK data files, two environments), env-var flags and a
small app that reads them. The seed decides everything, so trial N is the same job for every arm.

  python bench/gen.py --seed 17 --out D:/liftover-bench/run1/t017

Writes ld-development.json, ld-production.json, .env.development, .env.production and app/shop.py, plus <out>.truth.json
beside the folder (what a correct migration does with every flag: migrate, retire, skip or config) for the grader.
"""
import argparse
import json
import random
from pathlib import Path

PLANS, COUNTRIES = ["free", "pro", "team", "enterprise"], ["IN", "US", "GB", "DE", "BR"]
VERSIONS = ["1.4.0", "1.10.2", "2.0.0", "2.3.1", "10.0.0"]  # 1.10.2 > 1.4.0 only as semver, not as text
EMAILS = ["@acme.com", "@example.org", "qa-", "admin"]
VALUES = ["control", "blue", "green", "compact", "wide", "v1", "v2", "classic"]
WORDS = ["atlas", "beacon", "cobalt", "delta", "ember", "fjord", "garnet", "harbor", "indigo", "juniper", "kestrel",
         "lumen", "meadow", "nimbus", "orchid", "prism", "quartz", "raven", "sierra", "tundra"]


def clause(rnd):
    kind = rnd.choice(["in_plan", "in_country", "age", "version", "email", "key"])
    if kind in ("in_plan", "in_country"):
        attr, pool = ("plan", PLANS) if kind == "in_plan" else ("country", COUNTRIES)
        return {"attribute": attr, "op": "in", "values": rnd.sample(pool, rnd.randint(1, 2)),
                "negate": rnd.random() < 0.2, "contextKind": "user"}
    if kind == "age":
        op = rnd.choice(["greaterThanOrEqual", "greaterThan", "lessThan", "lessThanOrEqual"])
        return {"attribute": "age", "op": op, "values": [rnd.choice([13, 18, 21, 65])], "negate": False,
                "contextKind": "user"}
    if kind == "version":
        op = rnd.choice(["semVerGreaterThan", "semVerLessThan", "semVerEqual"])
        return {"attribute": "app_version", "op": op, "values": [rnd.choice(VERSIONS)], "negate": False,
                "contextKind": "user"}
    if kind == "email":
        op, val = rnd.choice([("endsWith", "@acme.com"), ("endsWith", "@example.org"), ("startsWith", "qa-"),
                              ("startsWith", "admin"), ("contains", "acme")])
        return {"attribute": "email", "op": op, "values": [val], "negate": False, "contextKind": "user"}
    return {"attribute": "key", "op": "in", "values": [f"u-{rnd.randint(1, 30):03d}"], "negate": False,
            "contextKind": "user"}


def rollout(rnd, n):
    cuts = sorted(rnd.sample(range(5, 96, 5), n - 1))
    weights = [b - a for a, b in zip([0] + cuts, cuts + [100])]
    return {"rollout": {"variations": [{"variation": i, "weight": w * 1000} for i, w in enumerate(weights)],
                        "bucketBy": "key"}}


def ld_flag(rnd, key, shape, env):
    boolean = shape not in ("string_rules", "mv_rollout")
    # LaunchDarkly variations belong to the flag, not the environment
    var = [True, False] if boolean else random.Random(key).sample(VALUES, 3)
    f = {"key": key, "version": 1, "on": True, "salt": f"{key}-salt", "variations": var, "offVariation": 1,
         "fallthrough": {"variation": rnd.randint(0, 1)}, "targets": [], "contextTargets": [], "rules": [],
         "prerequisites": [], "trackEvents": False, "trackEventsFallthrough": False, "clientSide": False,
         "deleted": False}
    if env == "development" and rnd.random() < 0.5:
        f["fallthrough"] = {"variation": 0}  # development often serves everyone the new thing
        return f
    if rnd.random() < 0.1:
        f["on"] = False
    if shape == "targets":
        f["targets"] = [{"values": sorted({f"u-{rnd.randint(1, 30):03d}" for _ in range(rnd.randint(1, 3))}),
                         "variation": 0, "contextKind": "user"}]
        f["fallthrough"] = {"variation": 1}
    elif shape in ("rules", "string_rules"):
        for n in range(rnd.randint(1, 3)):
            f["rules"].append({"id": f"{key}-r{n}", "clauses": [clause(rnd) for _ in range(rnd.randint(1, 2))],
                               "variation": rnd.randint(0, len(var) - 1)})
        f["fallthrough"] = {"variation": rnd.randint(0, len(var) - 1)}
    elif shape == "rollout":
        f["fallthrough"] = rollout(rnd, 2)
    elif shape == "rule_rollout":
        f["rules"] = [{"id": f"{key}-r0", "clauses": [clause(rnd)], **rollout(rnd, 2)}]
        f["fallthrough"] = {"variation": 1}
    elif shape == "mv_rollout":
        f["fallthrough"] = rollout(rnd, 3)
        f["offVariation"] = 0
    return f


def generate(seed):
    rnd = random.Random(seed)
    shapes = ["simple", "targets", "rules", "rules", "rollout", "rule_rollout", "string_rules", "mv_rollout"]
    keys = rnd.sample(WORDS, rnd.randint(4, 9))
    flags = {k: rnd.choice(shapes) for k in keys}
    truth = {k: "migrate" for k in keys}
    prereq = keys[-1] if len(keys) > 4 and rnd.random() < 0.3 else None  # Flagsmith has no prerequisites
    dead = keys[0] if rnd.random() < 0.5 else None  # in LaunchDarkly, read nowhere
    if prereq:
        truth[prereq] = "skip"
    if dead:
        truth[dead] = "retire"
    ld = {}
    for env in ("development", "production"):
        out = {}
        for k, shape in flags.items():
            out[k] = ld_flag(random.Random(f"{seed}-{k}-{env}"), k, shape, env)
            if k == prereq:
                other = next(x for x in keys if x != k)
                out[k]["prerequisites"] = [{"key": other, "variation": 0}]
        ld[env] = {"flags": out, "segments": {}}
    env_flags = {f"FEATURE_{w.upper()}": rnd.random() < 0.5 for w in rnd.sample(WORDS, rnd.randint(0, 2)) if w not in keys}
    for name in env_flags:
        truth[name.lower().removeprefix("feature_")] = "migrate"
    config = rnd.random() < 0.5
    if config:
        truth["upload_limit_mb"] = "config"
    missing = rnd.choice([w for w in WORDS if w not in keys and f"FEATURE_{w.upper()}" not in env_flags]) \
        if rnd.random() < 0.5 else None
    if missing:
        truth[missing] = "skip"  # read in code, missing from LaunchDarkly

    lines = ["import os", "", "", "def render(client, user):", "    ctx = user  # LaunchDarkly context", "    out = {}"]
    for k in keys:
        if k != dead:
            default = "False" if flags[k] not in ("string_rules", "mv_rollout") else repr(ld["production"]["flags"][k]["variations"][0])
            lines.append(f'    out["{k}"] = client.variation("{k}", ctx, {default})')
    if missing:
        lines.append(f'    out["{missing}"] = client.variation("{missing}", ctx, False)')
    for name in env_flags:
        lines.append(f'    out["{name.lower()}"] = os.environ.get("{name}") == "true"')
    if config:
        lines.append('    out["upload_limit_mb"] = int(os.environ.get("UPLOAD_LIMIT_MB", "10"))')
    lines += ["    return out", ""]
    envs = {}
    for env in ("development", "production"):
        vals = [f"{n}={'true' if (on or env == 'development') else 'false'}" for n, on in env_flags.items()]
        if config:
            vals.append(f"UPLOAD_LIMIT_MB={rnd.choice([25, 50, 100]) if env == 'production' else 10}")
        envs[env] = "\n".join(vals) + "\n"
    return ld, envs, "\n".join(lines), truth, flags


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    ld, envs, app, truth, shapes = generate(a.seed)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "app").mkdir(exist_ok=True)
    for env, data in ld.items():
        (a.out / f"ld-{env}.json").write_text(json.dumps(data, indent=1))
        (a.out / f".env.{env}").write_text(envs[env])
    (a.out / "app" / "shop.py").write_text(app)
    # beside the trial folder, not in it: the agent works in the folder and must not see the answers
    a.out.with_name(a.out.name + ".truth.json").write_text(
        json.dumps({"seed": a.seed, "decisions": truth, "shapes": shapes}, indent=1))
    print(f"seed {a.seed}: {len(truth)} flags -> {a.out}")


if __name__ == "__main__":
    main()
