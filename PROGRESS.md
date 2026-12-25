# Progress: Kaggle PLE entry

Paused 25 December 2026, about 20:10 UTC. Submission deadline: 5 January 2027, 23:59 UTC. Nothing has been submitted to Kaggle.

**In one line:** the harness is built and passes the official kit check with a stand-in model, but every scored run so far is 0. No improvement over the template has been shown yet.

## Rules that still apply
- Everything runs in GitHub jobs in this repository. Practice-task content may go to Groq and to open models inside the jobs, and nowhere else (not Google's free tier, not NVIDIA).
- Never put briefs in a branch, log or downloadable file, even encrypted. Only counts and scores leave a job, plus the official artifacts without `trajectory.json`.
- No billing, no hosted or tunnelled Kaggle model, no Kaggle submission by Claude. The harness never reads graders or reference files, and gets no task-specific fixes.
- Missing tasks are left out, never filled with placeholders. Final model: `google-cloud/gemini-4-neon`, with the full Stage 2 time budget. State that Neon was not tested.

## Done
- **Entry** (`ple_entry/`): file scout, conflict finder, double reading of the brief, grader twin with broken-design tests, engineering library with exact solvers, best-so-far vault, deliverable guard, repair rounds, margin and optimality-gap prompts, fresh-eyes reviewer, zoomed drawing view, double drawing reading (`reread`, off by default because it is unmeasured), and a guard against finishing with nothing written. All but the last are on/off through `FORGE_OFF`; the last goes with `guard`.
- **Tests**: 28 harness and library tests pass, plus 15 for the generated tasks. The official kit check passes with a scripted stand-in model at commit `497caad`. That proves the plumbing only. Its one warning is that there are no artifacts yet.
- **Lab** (`lab/`): generated tasks in four disciplines with exact optimums (`taskmaker.py`, `gen_job.py`), official-evaluator runs (`eval_job.py`), a gateway that fits small context windows and rate limits (`proxy.py`), a results collector (`collect.py`), figures (`figures.py`) and a script that puts the entry at the root of a branch (`export_entry.py`, not run yet).
- **Architecture figure** and entry README. The score-vs-cost and failure plots are coded, but have never been run.

## Every score so far

Official evaluator, all on `data-center-site-model` (1 of 29 tasks). Raw numbers: `lab/results/official.jsonl`.

| Variant | Model | Limit, min | Score | Model calls | Agent time, s | Commit | How it ended |
|---|---|---|---|---|---|---|---|
| template | Groq gpt-oss-120b | 120 | 0.0 | 2 | 66 | 9f362f5 | stopped by itself |
| ours | Groq gpt-oss-120b | 90 | 0.0 | 9 | 500 | 461bc51 | stopped by itself |
| ours | Groq gpt-oss-120b | 120 | 0.0 | 9 | 501 | 9f362f5 | stopped by itself |
| ours | Groq gpt-oss-120b | 120 | 0.0 | 11 | 686 | 8d87a44 | stopped by itself |
| ours | Groq gpt-oss-120b | 120 | 0.0 | 62 | 7184 | 32ca811 | daily quota ran out |
| ours | Groq qwen3.8-27b | 90 | 0.0 | 53 | 5324 | 461bc51 | daily quota ran out |
| template | local gpt-oss-20b | 100 | 0.0 | 2 | 291 | c556d6d | stopped by itself |
| template | local LFM2.5-24B | 100 | 0.0 | 12 | 6739 | c556d6d | past the limit |
| ours | local LFM2.5-24B | 100 | 0.0 | 19 | 11953 | c556d6d | far past the limit |

The runs on commits before 32ca811 used earlier versions of the entry.

Generated tasks, 19 runs, **all 0.0, and no run wrote its design file**. These are not official scores. Raw numbers: `lab/results/generated.jsonl`.

| Variant | Model | Runs | Setup | Score |
|---|---|---|---|---|
| ours | qwen3.5-4b | 8 | 4 families, seeds 1 and 2, 80 min | 0.0 in all |
| template | qwen3.5-4b | 8 | same | 0.0 in all |
| ours | LFM2.5-24B | 2 | structural, seeds 1 and 2, 45 min | 0.0 in both |
| template | LFM2.5-8B-A1B | 1 | electrical, seed 1, stopped after one call | 0.0 |

Hard-rule pass rate: 0. Optimality gap and grader-twin accuracy: no data, because no run got as far as a checker result.

## What the runs showed
- Models announce the next step and stop. The guard added in 32ca811 changed our gpt-oss-120b run from 11 calls to 62 (one run each, so indicative only).
- Groq's free tier caps a request at about 8,000 tokens and a day at about 200,000. One serious attempt uses a whole day's quota for that model.
- Local models are the bottleneck. The 80-minute runs reached only 4 to 11 model calls and all hit the limit.
- In that 62-call run the gateway sometimes cut the brief to fit the window (99 cuts). Fixed in 4ff0eee, not yet shown to help.

## Jobs still running when this was written (none queued, none cancelled)

| Run | What | Expected end, UTC |
|---|---|---|
| 51805342248 | `data-center-site-model`, ours, gpt-oss-20b (last job of the run) | job limit about 21:12 |
| 51821586437 | `data-center-site-model`, `wind-diaphragm-shear`, `lv-cable-sizing`, `data-hall-mep-routing`; ours and template; qwen-4b, 240 min | about 22:00 |
| 51836183116 | `fire-test-validation-memo`, `landscape-sheet-revision`; ours and template; qwen-4b, 200 min, local model as judge | about 23:30 |
| 51840598767 | generated structural and electrical, seed 1; ours and template; qwen-4b and lfm-8b, 150 min, faster decoding (7 of 8 left) | about 22:45 |

GitHub keeps our entry's uploaded artifacts for only 5 days.

## Open problems
1. Two LFM2.5-24B runs went past the 100-minute limit (6739 s and 11953 s of agent time). The cause is unknown. Find it before calling any timed comparison fair.
2. No run has produced a non-zero score, so no feature has a measured effect and no comparison with the template means anything yet.
3. The locked price table was not found in the official repository or on ple-bench.com. `lab/figures.py` uses Google's list price for Neon (US$3 in, US$15 out, and an assumed US$0.15 cached, per million tokens). Look in the Kaggle FAQ, or label it as list price.
4. The Kaggle Overview page could not be read in full from here, so the position on AI-written writeups is unconfirmed. Treat the writeup as a draft for Samuel to review and rewrite.

## Unfinished
- 28 of 29 practice tasks have no finished score yet; only one model pairing has both variants on Groq.
- No feature on/off tests, repeats, twin calibration, attack mode, locked-set result or lost-points ledger.
- No committed artifacts, so the entry cannot be submitted yet. At least one task needs usable artifacts.
- Score-vs-cost plot, failure breakdown, cover image and writeup draft.
- `submission.yaml` still names `google-cloud/gemini-4-hydrogen`.
- The targets (80% hard-rule pass, 10 points above the template) are not met, and are unlikely on free compute.

## Next steps, in order
1. Collect: `python3 lab/collect.py 51805342248 51821586437 51836183116 51840598767`. Run it again if some jobs are still going.
2. Look at calls, files left and checks passed. If qwen-4b with faster decoding writes design files, use it for generated tasks at 300 minutes or more. If not, compare against lfm-8b.
3. Investigate the time-limit overrun (open problem 1).
4. When Groq's daily quota is back, run template and ours on the same task with gpt-oss-120b, using the fixed gateway. Then qwen3.8-27b as the second model.
5. Once anything scores above 0, test features on and off with repeats, and calibrate the grader twin.
6. Extend to more of the 17 tasks without project apps, then try the 12 that need them.
7. Write a job that gathers the uploaded official artifacts, merges them with `kit artifacts <entry> --from <run>`, checks that they repeat no brief text, and commits them through `lab/export_entry.py` to the `ple-entry` branch.
8. Run `lab/figures.py all`, make the cover, and write the draft (2,000 words at most) with the real figures, naming the generating model and the judge.
9. Switch to `google-cloud/gemini-4-neon`, run `kit validate`, `kit artifacts` and `kit check`, record which commit made which artifacts, and hand over the commit hash and the Kaggle steps.

**Starting jobs:** pushing a change to `lab/eval_run.json` starts practice runs, `lab/gen_run.json` starts generated tasks, and `ple_entry/**` starts the kit check. Every push also starts the `checks` workflow. Put `[skip ci]` in the commit message to push without starting anything.
