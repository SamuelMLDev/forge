# FORGE entry for Physical-Engineering's Last Exam

One capable agent, wrapped in checks that run as code. The model engineers; the harness makes sure that the brief was read, the rules were tested, and the best passing files are what gets delivered.

![Architecture](docs/architecture.png)

## What happens in a task

1. **Scout** (code): lists the files, groups possible revisions, and compares tables that share the same columns to show where files contradict each other.
2. **Read twice**: two independent readings of the brief. A requirement counts only if it quotes words that are really there. Anything found by one reading only is flagged.
3. **Engineer**: shell, file, drawing and project-app tools, plus a small engineering library with exact solvers.
4. **Grader twin**: the model writes the rules and the objective as code. For every hard rule it must also supply a broken design, and a rule that accepts its own broken design is sent back.
5. **Guard and vault** (code): every deliverable is reopened. The best passing set is kept and restored if a later change makes things worse.
6. **Repair**: failed rules go back with the evidence, for up to three rounds. Thin margins, a second possible reading of a rule, and an unproven or distant optimum are raised once.
7. **Fresh-eyes review**: only when checks failed earlier, nothing executable backs the result, or a key value has one source. The reviewer sees the brief and the files, and must prove a fault.

## Switches

`FORGE_OFF` in `submission.yaml` takes a comma-separated list of features to turn off:
`scout, double, twin, library, vault, guard, reviewer, vision, conflicts, margins, improve, reread, loops`. `harness/config.py` describes each one.

## Run it

```bash
uv run python -m kit check <this folder> --env-file local.env
uv run python eval/run.py <this folder> --env-file local.env --tasks <task-id>
python -m pytest tests        # no model or key needed
```

## Fair play

The harness never opens graders or reference answers and holds no task ids, values or shortcuts (`tests` check the ids). Apache-2.0; `taskbridge.py` is Google's sample helper, unchanged.
