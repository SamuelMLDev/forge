# Using FORGE

## Input

Give it a file or a folder. Put the main text in `brief.md` (or `.txt`, `.docx`, `.pdf`). Other files are read as attachments.

- **Tables** (`.csv`, `.xlsx`): rows of name, value, unit.
- **Several items**: give each its own heading and say "Design ..." under it. Refer to other items by name: "carries the reactions from two floor beams".
- **Changes**: a file with "addendum" or "revision" in its name, or a sentence saying a value is "revised to", replaces the earlier value.
- **Uncertain values**: write `800 N ± 20%` or `1.1 to 1.5`. The design must work over the whole range.
- **Frames**: `nodes.csv` (Node, x (m), y (m), Support, Fx (kN), Fy (kN)) and `members.csv` (Start, End, Area (mm2), Inertia (cm4), E (GPa), UDL (kN/m)).
- **Circuits**: lines such as `R1 1 2 100 ohm`, with node 0 as ground. Add `frequency = 50 Hz` for AC.
- **Your own equations**: a JSON file. FORGE checks that the units balance, then optimises:

```json
{"title": "Buoy",
 "parameters": [{"name": "load", "unit": "kg", "value": 200}, {"name": "rho", "unit": "kg/m3", "value": 1025}],
 "variables": [{"name": "D", "unit": "m", "lo": 0.2, "hi": 3, "step": 0.01}],
 "equations": [{"name": "volume", "unit": "m3", "expr": "pi*D**3/6"}, {"name": "reserve", "unit": "", "expr": "rho*volume/load"}],
 "constraints": [{"out": "reserve", "op": ">=", "value": 2}],
 "objective": "D"}
```

## Output

| File | Contents |
|---|---|
| `report.pdf`, `report.docx` | Full report |
| `calculations.xlsx` | Checks with live formulas |
| `P1_drawing.dxf`, `.png` | Dimensioned drawing |
| `P1_solid.step` | CAD solid, where the item has one |
| `P1_certificate.json` | Proof certificate: `python -m forge recheck P1_certificate.json` |
| `summary.json` | Everything a program needs |
| `manifest.json` | SHA-256 of each file |
| `work/` | Log, checkpoints, knowledge graph |

| Result | Exit code | Meaning |
|---|---|---|
| PASS | 0 | Every check passes with both methods, and every stated value was used |
| FAIL | 1 | No design meets the requirements, or the given size does not. The report says which requirement blocks |
| BLOCKED | 2 | Something needed is missing, or FORGE has no method for the problem |
| PASS WITH GAPS | 3 | The checks pass, but something was unverified, unused or inferred |

Running the same command again resumes from finished items.

## Settings

Edit `config.json`, or pass `--config my.json` with only the values you want to change. Options include `--time-limit`, `--memory-mb`, `--no-3d` and `--learn`. The default time limit is 5 h 15 min, which leaves room inside a six-hour job.

## Language model

FORGE works without one. With one it understands everyday wording far better. The model answers multiple-choice questions about numbers FORGE found, twice, with the options in a different order. It can also propose equations for new problems.

```json
{"llm": {"provider": "openai", "base_url": "http://127.0.0.1:11434/v1", "model": "your-model"}}
```

- `openai`: any server with that interface, including Ollama and llama.cpp. For a hosted one set `api_key_env` to the name of the variable that holds the key.
- `anthropic`: set `model` and `api_key_env`.
- `llamacpp`: FORGE starts `llama-server` itself and stops it before heavy simulation. See `Dockerfile.llm`.

All other network access is refused while a task runs.

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest -q
python -m benchmarks.run -n 56            # end to end
python -m benchmarks.trouble              # awkward projects
python -m benchmarks.ablation             # value of the challenge loop
python -m benchmarks.blind blind_d        # reading only
python -m evolution.evolve                # self-improvement
sudo scripts/limited_run.sh .venv/bin/python -m forge run examples/bracket -o out   # hard limits without Docker
```
