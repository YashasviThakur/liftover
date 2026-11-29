# Demo video script (about 3:00)

Record one terminal window, large font, with the Flagsmith dashboard open in a second window for the cuts marked [DASH].
Everything below runs in this repo's sandbox (`docker compose -f sandbox/compose.yml up -d`, then the steps in the README).
Numbers in {braces} come from `python bench/report.py` once the studies finish.

| Time | Say | Show |
|---|---|---|
| 0:00 | "Moving feature flags is the job where an agent quietly gets things wrong. Unleash ORs its strategies and LaunchDarkly checks its rules in order. Flagsmith's own importer ANDs them, so users lose access and nothing errors. Liftover does the whole move and proves nothing changed." | Title card, then the shop's Unleash dashboard with 8 flags [DASH] |
| 0:15 | "I ask my agent: move us to Flagsmith." | Claude Code with the `liftover` skill; the prompt typed |
| 0:25 | "Step 1 reads Unleash, the code and the env files. 12 flags, and three need a human: one dead, one missing from Unleash, one that is config, not a flag." | `inventory.py` table |
| 0:40 | "Step 2 plans it offline. Every review note needs my decision, and rules it can't map are refused, never guessed. I ask to keep rollouts on the same users." | `plan.py ... --preserve-rollouts`, then `preserved new_checkout` |
| 0:55 | "Step 3 is a dry run. Production lines are marked PROD." | `apply.py` dry run, the `PROD` lines |
| 1:05 | "Before production is touched, Liftover rehearses: it clones production, applies the PROD lines to the throwaway copy, checks every user there, and deletes the copy." | `apply.py --execute`: `rehearsal on throwaway clone liftover-rehearsal-...-production: 10/10 flags pass parity; clone deleted, production untouched` [DASH] the environment list |
| 1:25 | "Now Flagsmith's importer bug, on purpose: AND instead of OR in one production rule. The rehearsal catches it, 9 of 10, and production is never written." | Edit `.liftover/plan.json` (below), `apply.py --execute`: `FAIL pro_reports production`, `production NOT touched`; undo the edit, rerun: 10/10 |
| 1:50 | "I approve the production lines. The token only works for exactly this list, and only after a passing rehearsal." | `apply.py --confirm-production <token>` [DASH] the segments |
| 2:00 | "Step 4 is the proof. Each system's own SDK, 4,000 users in every environment." | `parity.py`: `20/20 pass`, then `.liftover/parity.md` (`new_checkout` "same for every user") |
| 2:15 | "Step 5 lists the exact lines to change, rewrites them and opens the PR with the parity report as its body. Rollback is one command." | `cutover.py`, the diff, `gh pr create`, `apply.py --rollback` |
| 2:30 | "Is that luck? 300 randomly generated LaunchDarkly migrations: every one passed an independent grader, 4,052 flag checks, and 81 flags it could not rebuild were refused, not guessed." | `bench/report.py`, the engine study lines |
| 2:45 | "And agents. The same 60 jobs on Claude Haiku, with and without the skill: 59 against 14 passing, 108 thousand tokens against 1.76 million per job. With the skill, no agent wrote to production before approval; without it, 4 did." | `bench/report.py`, the agent table |
| 3:00 | "Liftover. github.com/YashasviThakur/liftover." | README |

Notes
- The injected bug is one line: in `.liftover/plan.json`, in the segment `pro_reports_production`, change the root
  `"type": "ANY"` to `"ALL"` (the shape of Flagsmith issue #8721). Put it back before the next step.
- Say the limits out loud: LaunchDarkly rollouts and Unleash variants with conditions keep their share, not the exact
  users, and the report counts who switches.
- Track 04 asks for the token count of the demo run: read it from Claude Code when the run ends and say it, or show it.
