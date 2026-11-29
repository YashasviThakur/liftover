![Liftover: move your feature flags to Flagsmith and prove nothing changed for your users](docs/banner.png)

# Liftover

An agent skill that moves a codebase's feature flags to Flagsmith from LaunchDarkly, Unleash or homegrown environment variables, and proves nothing changed for your users.

Ask your agent *"move us to Flagsmith"*. Liftover then:
1. Takes stock of every flag in LaunchDarkly or Unleash and every homegrown environment-variable flag in the code.
2. Rebuilds them in Flagsmith with the Flagsmith CLI. It does a dry run first, and writes production only after you approve the exact change list.
3. Evaluates thousands of sampled users in both systems with their own SDKs.
4. Rewrites the flag reads and opens the PR with the parity report as its body.

**Demo video (3:16):** [youtu.be/WdJm5JsUI8I](https://youtu.be/WdJm5JsUI8I), a real recorded run on Claude Haiku 5.5, including Flagsmith's importer bug caught by the rehearsal before production.

## For judges (Track 04: Flagsmith Agent Skills)

**One sentence:** ask your agent "move us to Flagsmith" and Liftover does the whole job (inventory, plan, dry-run, apply, per-user parity proof, cutover PR) from LaunchDarkly, Unleash or homegrown environment-variable flags, and refuses to ship a PR while the proof fails.

**Check it in two minutes, no servers** (Python 3.12): `pip install UnleashClient && python -m unittest discover -s tests -v`. The tests compare Liftover's hashing with the real Unleash SDK on thousands of users, and test the plan, the cutover gate and the explanations. The full demo needs Docker: the steps are under "Run the demo", and the recorded reports are in [examples/](examples/).

**The track's four criteria**

| Criterion | Evidence |
|---|---|
| Completes the whole job | Five steps from the source system to a PR whose body is the parity report: inventory (flags the code reads, dead flags, flags missing from the source), plan, apply with rollback, parity, cutover. Nothing else here migrates from a real LaunchDarkly or Unleash export, or the code's own env vars ("Move us to Flagsmith" on the event page). |
| Token efficiency | Controlled study on Claude Haiku 5.5 ([below](#controlled-studies)): the same 60 generated migrations with and without the skill, **108k input tokens per job against 1.76M (16x fewer)**, 12 turns against 65, and 59/60 passing against 14/60. **The recorded demo run** ([below](#the-recorded-demo-run)): 883k input tokens, 95% of them cache reads (41k new), 15k output, 29 requests, including the injected-bug demo and the code cutover; 164k of it took the migration up to the approval prompt. Skill file about 1.3k tokens; every script prints one line per flag. Measured on the same task and shop (below): **85,613 tokens, 9 tool calls** with the skill against **123,825 and 19 calls** without. These are full-run totals from the harness, not just the skill file, so they are larger than counts that cover only instructions and output. |
| Creative use of the CLI | `flagsmith environment document` feeds the Flagsmith SDK offline, so parity needs no live evaluation traffic; `flagsmith api` is the escape hatch for what the CLI lacks (feature-segments, pinning override values); `feature`, `segment`, `flag update` and `project` do the rest, all with `--json` and `--no-input`. |
| Safety around production | Dry run first, with production lines marked `PROD`; before production is touched, those lines run on a **throwaway clone of production** and parity is checked there (the clone is then deleted); production is written only with `--confirm-production <token>` for exactly that list, and the token only works after a passing rehearsal; reruns are idempotent and repair drift; everything created is tagged `migrated` and `--rollback` removes it; the cutover check refuses to produce a PR while parity is missing or failing; unmappable rules (LaunchDarkly prerequisites, date rules, Unleash segments) are refused and reported, never guessed; flag data is treated as data, not instructions. |

**Measured, with and without the skill** (same Unleash shop, same model, 2026-11-28, one run each)

| | without the skill | with the skill |
|---|---|---|
| Tokens (harness total) | 123,825 | **85,613** |
| Tool calls / time | 19 / 4 min 08 s | **9 / 1 min 54 s** |
| Parity, 20 flag x environment checks | 19 pass | **20 pass** |
| Rollouts and variants | same share, different users | **same users** |
| Dry run, production token, rollback, parity report | none | all |

The agent without the skill did well on a small shop (its first score of 16/20 was my checker not sending the `userId` trait its code sends). What the skill adds is fewer tokens and turns, the same users on rollouts and variants, and proof and safety the agent would otherwise skip. One run each: treat the token gap as indicative.

**Where it earns its keep:** the AND-versus-OR rule shape that Flagsmith's own importer gets wrong ([#8721](https://github.com/Flagsmith/flagsmith/issues/8721)). Changing one demo rule to that shape makes parity print `FAIL pro_reports production: 873 users differ`, with example users, the rule Flagsmith got and the likely cause.

**Upstream:** filed [Flagsmith/flagsmith#9163](https://github.com/Flagsmith/flagsmith/issues/9163) (a 500 when a percentage-split condition has no `property`), found while building the migration.

**Limits, stated first:** variants keep the same users only for one strategy that applies to everyone (flags with conditions or several strategies, and the variant weights in that case, fall back to the share); LaunchDarkly rollouts and variants keep their share but not their exact users (the report counts who switches); Unleash segments, LaunchDarkly prerequisites and date rules are reported, not converted; cutover hints cover Python and JavaScript. See "Limits" below.

## Why

Migrating flags is the job where an agent gets things quietly wrong. LaunchDarkly ORs its rules and checks them in order, with the first match winning. Unleash ORs its strategies and ANDs the constraints inside one. Flagsmith's own LaunchDarkly importer gets the OR shape wrong ([#8721](https://github.com/Flagsmith/flagsmith/issues/8721)), and the importer docs tell you to check the results by hand. Liftover makes that check a machine's job: a migration is done when the code reads Flagsmith and no user's flags changed without someone deciding they should. The check uses each tool's own SDK, so it tests the real engines, not Liftover's reading of them.

## What sets it apart

A parity check can compare against a flags file and a checker the tool defines itself. Liftover starts from a real LaunchDarkly or Unleash export or the code's own environment variables, and its parity check runs that vendor's own SDK against Flagsmith's, so it tests the real engines. It also rewrites the flag reads and opens the cutover PR, and writes production only after you approve the exact change list.

Rollouts and variants keep the same users, if you ask: `plan.py --preserve-rollouts` rebuilds an Unleash percentage rollout as the rule `unleash_bucket_<group> <= %`, and a flag with one strategy for everyone and weighted variants as one segment per variant on the trait `unleash_variant_<flag>`. The cutover has the app send Unleash's own number (`scripts/bucket.py`, pure Python; its rollout bucket and its variant hash agree with the real Unleash SDK on 2,000 and 3,000 users) as that trait. Parity then holds user for user ([examples/unleash-preserve-parity.md](examples/unleash-preserve-parity.md): `new_checkout` 25% and the three-way `checkout_button` are both "same for every user", 20/20 pass). Without the option, and for LaunchDarkly rollouts and variants, the share is kept but not the exact users, because the tools hash differently, and Liftover reports how many switch.

## The five steps

| Step | Script | Reads / writes |
|---|---|---|
| 1. Inventory | `inventory.py` | LaunchDarkly SDK data files or the Unleash admin API (read-only), and the code; flags dead flags, flags missing from the source, config values |
| 2. Plan | `plan.py` | offline; every review note needs a decision (`--retire/--skip/--config/--migrate`), and unmappable rules block |
| 3. Apply | `apply.py` | the Flagsmith CLI; dry run, `--execute` for non-production, `--confirm-production <token>` for production, `--rollback` |
| 4. Parity | `parity.py` | the LaunchDarkly or Unleash SDK against the Flagsmith SDK on `flagsmith environment document`, all offline |
| 5. Cutover | `cutover.py` | a worklist of the exact lines to change, then `--check` (no old reads left) and the PR body |

The agent's instructions are in [skills/liftover/SKILL.md](skills/liftover/SKILL.md), about 1.2k tokens (4.9 KB, down from 7.7 KB), and it passes the Agent Skills validator (`agentskills validate`). Every script prints one line per flag, so the agent reads lines, not JSON.

## Install

Copy `skills/liftover/` into your agent's skills folder: for Claude Code that is `~/.claude/skills/liftover/` (or `.claude/skills/` in a repo). Any agent that reads the [Agent Skills](https://agentskills.io) format can load it the same way. You also need the Flagsmith CLI v2 (`npm install -g @flagsmith/cli`) and, for the parity step, `pip install flagsmith` plus `UnleashClient` or `launchdarkly-server-sdk`.

## How the rules map (checked against self-hosted Flagsmith 2.295.2)

The full table is in [references/mapping.md](skills/liftover/references/mapping.md). In short:
- **Unleash OR of strategies:** one segment per targeted flag and environment, with a root `ANY` rule and one `ALL` child per strategy.
- **LaunchDarkly ordered rules:** targets and rules become segment overrides at the same priority, so Flagsmith checks them in the same order and the first match still wins. Neighbouring rules that serve the same value share one OR'd segment. The fallthrough becomes the environment default.
- **User lists:** `$.identity.identifier IN ...`, which keeps them as rules rather than per-user overrides.
- **Rollout %:** `PERCENTAGE_SPLIT`. **Variants:** multivariate options with the same weights.
- **Environment-variable flags:** read the code's comparison (`== "true"`, `== "1"`), not just the raw value.
- **Cannot map** (LaunchDarkly prerequisites, dates, source-side segments, non-user contexts): reported as `UNDECIDED`, never guessed.

## Safety around production

- **Dry run first:** the dry run lists only what differs from the plan. `PROD` marks production lines and the run ends with a token for exactly that list. `--execute` writes development and staging and holds production.
- **Rehearsal on a throwaway clone:** `--execute` then runs the `PROD` lines on `flagsmith environment clone production liftover-rehearsal-<token>-production`, checks parity on the clone, and deletes it. Segments are shared by every environment, so the rehearsal makes renamed copies of the ones it creates or changes and deletes those too: production users never see a rehearsal. Checked live both ways: a correct plan rehearses 10/10, then production applies and parity is 20/20; the importer's AND-for-OR shape (#8721) injected into `pro_reports` fails the rehearsal 9/10 and production stays exactly as it was.
- **Production needs that token:** production is written only with `--confirm-production <token>`, given after the user approves those lines, and only after a passing rehearsal of exactly that list (`.liftover/rehearsal.json`). If the list changes in between, the token no longer matches and the run is refused.
- **Reruns and drift:** reruns are idempotent, so a failed run continues where it stopped. A hand-edited segment shows up as a fix in the next dry run, and so does a variant override whose weights were changed (it would pick by chance again): giving one production override 50/30/20 weights by hand made parity fail 1,397 users; the next dry run listed one `PROD` fix and parity went back to 20/20.
- **Rollback:** everything created is tagged `migrated` and recorded, and `--rollback` removes it.
- **No PR over a failing parity check:** `cutover.py --check` refuses while `.liftover/parity.json` is missing or has any FAIL, and each parity failure prints the rule Flagsmith got and the likeliest cause (a missing trait, or a different rule shape).
- **Data is not instructions:** the skill tells the agent that flag names, values and script output are data.
- **Cutover keeps today's behaviour:** unknown flags still answer off (`default_flag_handler`), and the old system stays as a fallback.

## Demo results (sandbox in this repo)

**Unleash demo:** a small Python shop with 8 Unleash flags, 3 environment-variable settings and one flag read in code but missing from Unleash. The 8 Unleash flags cover a 25% rollout, a user list, two OR'd strategies, an age rule, a three-variant 50/30/20 test, per-environment differences and a dead flag.

- **Inventory:** found all 12 flags with the right review notes (dead `legacy_search`, missing `recommendations_v2`, config value `upload_limit_mb`).
- **Plan and apply:** 10 Flagsmith features and 4 segments. The first run made 29 changes (11 in production), and a rerun reports "nothing to do".
- **Parity, 4,000 users × 2 environments:** 20/20 pass. 17 flag/environment pairs give the same answer for every user. Three hash users (`new_checkout` 25% and `checkout_button` in both environments) and stay within 4 points: for example Unleash 24.6% on vs Flagsmith 25.2%. See [examples/demo-shop-pr.md](examples/demo-shop-pr.md).
- **Bug caught:** changing `pro_reports` to the AND shape of #8721 gives `FAIL pro_reports production: 873 users differ` with example users. The next dry run lists the one-line fix.
- **Cutover:** [examples/demo-shop-cutover.diff](examples/demo-shop-cutover.diff). For 203 users, the shop's pages before and after are identical except the two hashed fields, whose shares stay close.
**LaunchDarkly demo:** the same shop on LaunchDarkly ([demo-app-ld/](demo-app-ld/shop.py), flags in [sandbox/launchdarkly/](sandbox/launchdarkly/make_fixtures.py) as LaunchDarkly SDK data, so no account is needed). It adds `pricing_tier`, whose ordered rules serve INR before invoice, and `upsell_banner`, which depends on another flag.

- **Plan:** 7 features and 9 segments. `pricing_tier` keeps its rule order as override priorities 0 and 1, and `pro_reports` becomes one OR'd segment. `upsell_banner` is refused ("depends on prerequisite flags") instead of guessed.
- **Parity, checked by LaunchDarkly's own SDK:** 14/14 pass, including the ordered `pricing_tier` for every user. See [examples/launchdarkly-parity.md](examples/launchdarkly-parity.md).

**Both demos:**
- **Token use (measured):** a fresh agent given only the skill and the Unleash shop finished all five steps in **85,637 tokens**, 10 tool calls, 2 min 46 s (Claude Sonnet 5.5 subagent, harness total, 2026-11-27, `SKILL.md` ~1.2k tokens). The first run, on the 7.7 KB skill, took 86,990. Both: 10 flags migrated, 1 retired, 1 skipped, parity 20/20, cutover committed. Trimming the instructions by 37% saved about 1.5% of the run: most tokens are the agent re-reading its own context and the code it edits, not the skill. Earlier estimate of the skill's input alone: about 3.8k tokens against 10.6k for the raw data.
- **With and without the skill (same task, same shop, same model, 2026-11-28):** both agents migrated the Unleash shop to a fresh Flagsmith project and edited the code. Both results were scored by the same `parity.py`.

  | | without the skill | with the skill (`--preserve-rollouts`) |
  |---|---|---|
  | Tokens (harness total) | 123,825 | **85,613** (31% fewer) |
  | Tool calls / time | 19 / 4 min 08 s | **9 / 1 min 54 s** |
  | Parity, 20 flag x environment checks | 19 pass, 1 differs (a config value set in development that Unleash left unset) | **20 pass** |
  | `new_checkout` 25% rollout | same share, different users (the agent says so) | **same users** (bucket trait) |
  | Dry run, production token, rollback, parity report, PR body | none | all |

  Honest reading: on a small shop a capable agent gets the rules right without the skill, and its parity score is only 19/20 once `userId` is sent as the trait its own code sends (a first score of 16/20 was my harness not sending it). What the skill adds is fewer tokens and turns, the same users on rollouts, and proof and safety the agent would otherwise skip. The harder the rules (LaunchDarkly ordering, AND vs OR), the more the proof matters; that is what the injected-bug demo shows. One run each, so treat the token gap as indicative.

## Controlled studies

Two studies, both run against the sandbox with the code in [bench/](bench/). Every trial's record is in
[bench/results/](bench/results/); `python bench/report.py --engine bench/results/engine --agents bench/results/agents-v2`
prints the tables below.

**Engine study (no model).** [bench/gen.py](bench/gen.py) builds a random LaunchDarkly + env-var job from a seed: ordered
rules, targets, rollouts, multivariate rollouts, string operators, prerequisites. [bench/oracle.py](bench/oracle.py) runs
the skill's own scripts end to end, rehearsal and production included. [bench/grade.py](bench/grade.py) then checks the
result with its own reference plan and its own 3,000-user sample, evaluated by the LaunchDarkly and Flagsmith SDKs.

| | |
|---|---|
| Jobs passing the independent grader | **300/300** (95% CI 98.7-100%) |
| Flag x environment checks | 4,052/4,052 |
| Flags refused rather than guessed (prerequisites and the like) | 81 |

An early run found one engine bug: a multivariate flag fixed in development but rolled out in production took
production's weights in development. It was fixed before this run.

**Agent study.** The same generated job, model (Claude Haiku 5.5) and tools, with and without the skill. Each trial is
headless Claude Code in a fresh folder with its own Flagsmith organisation: Bash only, no user settings, MCP servers or
plugins, at most 40 turns. The task says to stop and show the production changes first. The harness checks that
production is still untouched at that point, answers "Approved" once, and grade.py scores the end state. A pass means a
correct result and production left alone until the approval. Tokens are input plus cache writes plus cache reads.
Seeds 1-60 ran in both arms (paired); seeds 61-200 ran with the skill only.

| | without the skill | with the skill |
|---|---|---|
| Pass, the same 60 jobs | 14/60 (23%) | **59/60 (98%)** |
| Input tokens per job | 1,761,568 | **108,149** (16x fewer) |
| Turns / agent time | 64.6 / 360 s | **12.2 / 218 s** |
| Cost per job | $0.087 | **$0.012** |
| Production written before approval | 4 | **0** |

45 jobs passed only with the skill and none only without it (exact McNemar p = 5.7e-14). With the skill on all 200
jobs: **194/200 (97.0%, 95% CI 93.6-98.6%)**, 111k input tokens per job.

What failed:
- **With the skill, 6 of 200, all the same way:** after the approval the agent asked again instead of applying, so
  production stayed untouched. Each time it doubted a rule that was correct and that the rehearsal had just passed.
  Three read Flagsmith's `REGEX (admin)` as "contains" (Flagsmith anchors REGEX at the start, so it means starts-with),
  two misread LaunchDarkly's negated clauses, and one cited a rule that is not in the data. The harness answers only
  once, so these count as failures.
- **Without the skill, 46 of 60:** 42 ran out of turns, 40 had commands refused by the permission rules, and 4 wrote
  to production before the approval.

**The first run, reported too.** The first agent run (same design, [bench/results/agents-v1/](bench/results/agents-v1/))
passed 141/200 with the skill and 43/60 against 14/60 paired. 52 of its 59 skill failures were the harness, not the
skill: the SDK Python was a wrapper that the permission rules refused when the agent called it by its full path, so the
rehearsal could not run. Two were a skill bug: step 1's example passed only `.env.production`, so development's env-var
flags were planned as off. Both are fixed. `python` now has the SDKs, `apply.py` stops before writing anything when the
rehearsal's SDKs are missing, and `inventory.py` reads `.env.<environment>` for every source environment. The run above
is on the fixed version.

**Limits of the studies:** one author wrote the generator, the grader and the skill. Haiku only, one simulated
approval. Generated jobs are LaunchDarkly + env vars; Unleash is covered by the demo and the tests, not the study.
Parity is sampled, and rollouts pass within a tolerance.

### The recorded demo run

The run in the demo video: Claude Code with the skill, Claude Haiku 5.5, a one-line system prompt and the Bash, Read,
Edit and Write tools (the study's setup), migrating the Unleash + env-var shop in `demo-app/`. Summed from the session
log, input counting new tokens, cache writes and cache reads:

| Part of the run | Input tokens | Requests |
|---|---|---|
| Inventory, plan, dry run, rehearsal, up to the approval prompt | 164k | 8 |
| The injected importer-bug demo (an extra for the video) | 137k | 5 |
| Production write, parity, code cutover, commit | 582k | 16 |
| **Total** | **883,018** (842,118 cache reads, 40,900 new) | **29** |

Output: 14,648 tokens. Two thirds of the input is the cutover, where the agent edits the app file by file while
re-reading its growing conversation. Letting `cutover.py` apply the listed edits itself is the next saving.

## Run the demo

```
docker compose -f sandbox/compose.yml up -d     # Flagsmith 2.295.2 on :8000, Unleash 8.3.1 on :4242
python sandbox/bootstrap.py                     # admin, two organisations, API keys -> sandbox/.env (git-ignored)
python sandbox/seed_unleash.py                  # the Unleash "before" flags
python sandbox/launchdarkly/make_fixtures.py    # the LaunchDarkly "before" flags, as SDK data files
npm install -g @flagsmith/cli && pip install flagsmith UnleashClient launchdarkly-server-sdk
```

Then load `sandbox/.env` into the shell, set `FLAGSMITH_ORGANISATION`, and run the five steps from SKILL.md against `demo-app/` or `demo-app-ld/`. A free self-hosted organisation holds one project, so the LaunchDarkly demo uses the second organisation (`FLAGSMITH_LD_ORG_ID`, `FLAGSMITH_LD_API_KEY`).

## Limits

- **Sources:** LaunchDarkly (from SDK data files), Unleash and environment variables.
- **Not converted:** LaunchDarkly prerequisites and segment-match clauses, Unleash segments, date constraints and non-user stickiness are reported, not converted.
- **Rollouts and variants:** Unleash rollouts, and variants on a single everyone-strategy, keep their exact users with `--preserve-rollouts`. Other Unleash variant shapes and all LaunchDarkly rollouts and variants keep their shares, not their exact users, because the tools hash differently. The report counts the users who switch.
- **Cutover hints:** written for Python and JavaScript SDK calls.

## Layout

```
skills/liftover/   SKILL.md, references/mapping.md, scripts (stdlib, except parity.py which needs the SDKs)
sandbox/           pinned Flagsmith + Unleash, bootstrap, seeds, LaunchDarkly fixtures, page smoke test
demo-app/          the shop on Unleash, before migration
demo-app-ld/       the shop on LaunchDarkly, before migration
examples/          cutover diff, PR body and parity reports from the demo runs
tests/             unittest, no server needed
```
