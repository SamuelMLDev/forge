# FORGE

FORGE reads an engineering brief, designs a solution, attacks its own answer, repairs it, and delivers a report, spreadsheet, drawings, CAD solids and proof certificates. It runs offline on 2 CPUs and 4 GB of RAM.

**FORGE's output is a checked draft. A qualified engineer must review it before anything is built.** Read [what it cannot do](docs/LIMITATIONS.md) first.

## Try it

```bash
sudo apt-get install -y libglu1-mesa libxcursor1 libxft2 libxinerama1 tesseract-ocr   # Linux
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m forge run examples/platform -o out
```

`examples/platform` is a beam, a column that carries two of those beams, and a footing under the column. Open `out/report.pdf`.

With the free language model, still offline and inside 4 GB:

```bash
docker build -t forge . && docker build -f Dockerfile.llm -t forge-llm .
docker run --rm --network none --cpus 2 --memory 4g -v "$PWD/examples/bracket:/task:ro" -v "$PWD/out:/out" forge-llm run /task -o /out --config config.local-model.json
```

Without it, sealed off from the network and held to the resource limits:

```bash
docker build -t forge .
docker run --rm --network none --cpus 2 --memory 4g -v "$PWD/examples/bracket:/task:ro" -v "$PWD/out:/out" forge run /task -o /out
```

## What it can solve

| Area | Problems |
|---|---|
| Structural | Steel beams and columns, timber beams, reinforced concrete beams, trusses, any 2-D frame given as tables |
| Mechanical | Plate brackets (with 3-D simulation), rotating shafts, pressure shells, pipe insulation, pipelines and pump duty |
| Electrical | Power cables (three-phase, single-phase, DC), circuits given as a netlist |
| Civil | Gravity retaining walls, open channels, pad footings |
| General | "Find X" questions, through a library of 51 equations it chains in any direction |
| Anything else | A model you write as JSON equations, or one proposed by a language model if you connect one |

## Results

| Test | Result |
|---|---|
| Automated tests | 85 of 85 pass |
| New briefs in clear engineering wording, read right first time, no language model | 23 of 30 |
| New briefs in everyday wording, no language model | 9 of 30 |
| **The same everyday briefs with a small free model (Qwen3.5 2B)** | **21 of 30** |
| New kinds of problem that need new equations, small model | 0 of 6 |
| Generated design tasks solved end to end, 2 CPUs, 4 GB, no network | 56 of 56 |
| Awkward projects handled as required | 19 of 19 |

Details, including what each number does not prove, are in [docs/RESULTS.md](docs/RESULTS.md).

## More

- [How to use it](docs/USAGE.md): input files, outputs, settings, language models
- [How it works](docs/ARCHITECTURE.md): diagrams and where each part lives
- [Results](docs/RESULTS.md) and [limitations](docs/LIMITATIONS.md)
