# Results

Measured on 25 December 2026 on a 2-CPU Linux machine with Python 3.13 and pack v2. Unless a section says otherwise, no language model was connected.

## Reading unfamiliar briefs

Four sets of briefs were written in free wording, each after the fixes from the one before. The first score is the honest one; later scores only show that found faults were fixed.

| Set | First score | Score now |
|---|---|---|
| A | 19 of 26 (73%) | 26 of 26 |
| B, harder: imperial units, distractors, revisions | 23 of 32 (72%) | 32 of 32 |
| C | 21 of 30 (70%) | 30 of 30 |
| **D, final** | **23 of 30 (77%)** | 28 of 30 |

A brief counts only if every input and limit is right and nothing was invented. Of the seven first-time misses in set D, five came with a warning or a stop and two did not. One missed "FOS 3" and used the default safety factor of 1.5, which is the unsafe direction; that wording is now read. The other put a dead load in the general load slot, which is slightly conservative.

These briefs use fairly regular engineering wording. Everyday wording is much harder, as the next section shows.

## With a small free language model

Qwen3.5 2B (4-bit), run by llama.cpp on GitHub's machines inside Docker: 2 CPUs, 4 GB, no network. Full runs, both modes on the same briefs, written in everyday wording.

| Set | Without model | With model |
|---|---|---|
| **F, never seen before, 30 briefs** | **9** | **21** |
| E, used while developing this feature, 30 briefs | 8 | 17 |
| F, new kinds of problem, 6 tasks | 0 | 0 |
| E, new kinds of problem, 6 tasks | 0 | 2 |

Average time with the model was 18 s per brief on set F, and peak memory 2.9 GB. Logs are in `docs/data/`.

- **Mistakes on set F:** nine with the model. Eight carried a warning. One did not: a twist limit was read and silently dropped, in both modes. That was fixed afterwards, and the model run was not repeated.
- **Most common miss:** loads described by what causes them ("the roof itself is 5 kN/m"). An unused load is now shown at the top of the result with the words CHECK FIRST.
- **How the model is used matters.** Asked to write structured data, it raised set E from 7 to 11 and added unflagged mistakes. Asked short multiple-choice questions, it reached 17 with none.
- **New equations are beyond this model.** It often writes physics that is wrong or incomplete. One parachute model was a factor of four out although its units balanced. A larger model may do better, but would not fit in 4 GB.

## Complete runs

`python -m benchmarks.run -n 56 --seed 20261225`, under a hard limit of 2 CPUs, 4 GB and no network:

| Measure | Value |
|---|---|
| Solved | 56 of 56 |
| Typical time | 0.8 s |
| Longest time | 24 s (3-D simulation) |
| Peak memory | 969 MB |

The first run of this seed solved 53. It exposed a real fault: "35 kW" was taken as a request for 35 mm² cable. A test now covers it.

"Solved" means the inputs were right, the design passes when recalculated with the second method, its cost is within 1% of the best possible design found by brute force (unless FORGE added reserve on purpose), and every file passed inspection. The task generator has the same author as FORGE and uses regular wording, so this shows consistency, not generality.

## What the courtroom adds

`python -m benchmarks.ablation`: 40 tasks with uncertain inputs. In 8 of them no design survives the whole range, and FORGE says so. For the other 32:

| | Without challenges | With challenges |
|---|---|---|
| Random conditions that break the design | 24% | 0% |
| Extra material or size | - | 19% |

## Accuracy checks in the test suite

- Rolled section properties match published tables within 0.4%.
- Beam results match textbook cases, and PyNite within 0.2%.
- Cable voltage drop matches pandapower to five digits.
- The two methods in all 14 design models agree on 40 random cases each.
- 3-D simulation of the example bracket agrees with hand formulas within 1% on deflection and stress.
- All 51 library equations balance in units, and deliberately broken ones are rejected.

## Evolution

Two sessions added five words to the vocabulary and cut search effort by 6% with no loss of quality. It rejected 34 other changes. Two faults in Evolution itself were found and fixed: learning filler phrases, and giving "resistance" the meaning "length" because that fixed one brief.

## Not measured

- Any outside benchmark, such as EngDesign or CADAgentBench. The download sites were not reachable from the build machine.
- Any larger or hosted language model.
