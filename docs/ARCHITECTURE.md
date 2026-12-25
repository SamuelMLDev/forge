# How FORGE works

One rule shapes everything: **language may propose, only calculation may decide.** No number reaches a design because a model said so.

```mermaid
flowchart TD
  A[Task files] --> B[Readers<br/>text, Word, PDF, OCR, Excel, CSV, DXF, STEP, JSON]
  B --> C[Split into work items<br/>and order by dependency]
  C --> D[Understand<br/>values, limits, conflicts, gaps]
  D --> E[Constraint compiler<br/>executable tests + Z3 contradiction check]
  E --> F[Search<br/>competing designs]
  F --> G{Courtroom}
  G -- upheld challenge --> H[Repair<br/>add the failing case or tighten the margin]
  H --> F
  G -- nothing left --> I[Verify<br/>second method, 3-D simulation, rounding, overload]
  I --> J[Deliver<br/>report, workbook, drawings, solids, certificates]
  J --> K[Final inspection<br/>reopens every file]
  K --> L[summary.json + exit code]
  M[(Knowledge graph<br/>SQLite)] --- D & I
  N[(Checkpoints)] --- C & G
```

## Where each feature lives

| Feature | Code | What it does |
|---|---|---|
| Master orchestrator | `forge/orchestrator.py` | Runs the steps, shares out time, survives a failed item, writes the summary |
| Specialists | `forge/solvers/` | One design model per problem type. Each holds its vocabulary, limits and **two different calculation methods** |
| Task breakdown | `forge/engine/decompose.py` | Finds work items and links such as "carries the reactions from two floor beams" |
| Reading requirements | `forge/knowledge/understand.py` | Matches values to inputs by unit and position. Reports conflicts, assumptions, gaps and every value it did not use |
| Knowledge graph | `forge/knowledge/graph.py` | Links documents, inputs, equations, results and checks. `impact()` lists what a change affects |
| Constraint compiler | `forge/knowledge/constraints.py` | Limits become tests. Z3 names the requirements that can never be met together |
| Competing designs | `forge/engine/explore.py` | Full enumeration for small catalogues, otherwise evolution plus pattern search, on buildable sizes only |
| Courtroom | `forge/engine/court.py` | Input, method, numerics and economy challengers. A challenge counts only if it can be run and shows a failure |
| Repair | `Forge._design` | Each upheld challenge becomes a design condition and the search repeats. Reverses to the last good design if nothing survives |
| Uncertainty | `forge/engine/uncertainty.py` | Sensitivity, and pass rate under random scatter |
| Stress test | `court.overload_test` | Scales the loads until something fails, and says what |
| 3-D simulation | `forge/solvers/fea.py`, `forge/deliver/cad.py` | CAD solid to mesh to finite elements, in a separate process, on two mesh sizes, with retries |
| Numerical precision | `court.numerics_challenger`, `solvers/formulas.py` | Jitters inputs to count trustworthy digits. Equation chains use 50-digit arithmetic |
| Proof certificates | `forge/verify/checks.py` | Inputs, checks, sources and hashes. `forge recheck` recomputes them |
| Tool creation | `forge/models/toolsmith.py` | Writes functions, vets the code, tests them in a sandbox. Kept only with `--learn` |
| Language model | `forge/models/llm.py` | Names numbers FORGE found, by multiple choice asked twice in opposite order. It cannot alter or invent a value. It may also propose equations, which must balance in units |
| Inspection | `forge/deliver/inspect.py` | Compares reopened files with the calculations, measures drawings, weighs solids |
| Evolution | `evolution/evolve.py` | Learns wording and tunes search on development data. Never imported at run time |

## How a design is challenged

```mermaid
sequenceDiagram
  participant S as Search
  participant C as Challengers
  participant R as Repair
  S->>C: cheapest design that passes
  C->>C: try every corner of uncertain inputs
  C->>C: solve again with the second method
  C->>C: look for a cheaper design that passes
  C-->>R: failing cases, each reproducible
  R->>S: search again with those cases included
  Note over S,R: ends when no challenge succeeds, or at the round or time limit
```

## Evolution

```mermaid
flowchart LR
  T[Training briefs] --> F[Failures] --> P[Proposed change] --> Q{Training better and<br/>validation no worse?}
  Q -- yes --> V[New numbered pack]
  Q -- no --> X[Rejected]
  V --> T
```

It changes only a *pack* (`packs/*.json`: wording, search settings, prompts), never solver code. The active pack is read-only during tasks. Set `FORGE_EVAL=1` and it refuses to start. To go back, copy an earlier pack over `packs/active.json`.

## Choices that differ from the first plan

- PyNite and pandapower are used only in tests, as outside references. FORGE has its own frame and power-flow solvers, which use less memory.
- OR-Tools was dropped. SciPy and enumeration found the true optimum in every benchmark case.
