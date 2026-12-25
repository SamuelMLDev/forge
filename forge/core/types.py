"""Shared data types. Everything that crosses a checkpoint is plain JSON."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Param:
    """An input the designer does not control."""
    name: str
    unit: str
    aliases: list[str]
    default: Any = None                 # number in `unit`, or a string for enums
    spread: float = 0.0                 # relative half-range applied when the default is only assumed
    worse: str | None = None            # 'high' or 'low': the direction that makes the design harder
    enum: dict[str, str] | None = None  # value -> regex
    material: str | None = None         # key in the material table that can supply it
    desc: str = ""
    optional: bool = False              # default means "not present", not an assumption
    positive: bool = True
    count: bool = False                 # whole number: never jittered or scattered


@dataclass
class Var:
    """A decision. All variables live on a lattice so results are buildable sizes."""
    name: str
    unit: str
    aliases: list[str]
    lo: float = 0.0
    hi: float = 0.0
    step: float = 1.0
    choices: list | None = None         # catalogue (labels); value used by the solver is the index
    desc: str = ""
    label_re: str | None = None         # regex that recognises a catalogue label in text

    @property
    def size(self) -> int:
        return len(self.choices) if self.choices else int(round((self.hi - self.lo) / self.step)) + 1


@dataclass
class Out:
    name: str
    unit: str
    aliases: list[str]
    sense: str = "<="
    desc: str = ""


@dataclass
class DesignModel:
    name: str
    title: str
    discipline: str
    keywords: dict[str, float]
    params: list[Param]
    vars: list[Var]
    outs: list[Out]
    limits: list[dict]                  # built-in limits: {out, op, value|ref+factor, source}
    objective: str
    evaluate: Callable[[dict, dict], dict]
    independent: Callable[[dict, dict], dict]
    methods: tuple[str, str]
    tol: dict[str, float] = field(default_factory=dict)   # relative agreement tolerance per output
    span: str | None = None             # parameter meant by "L" in limits such as L/360
    drawing: Callable | None = None
    solid: Callable | None = None
    twin: Callable | None = None        # expensive simulation, run once on the chosen design
    exports: dict[str, str] = field(default_factory=dict)  # quantity kind -> output name
    imports: dict[str, str] = field(default_factory=dict)  # parameter -> quantity kind
    references: list[str] = field(default_factory=list)
    formulas: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)

    def param(self, n): return next(p for p in self.params if p.name == n)
    def var(self, n): return next(v for v in self.vars if v.name == n)
    def out(self, n): return next(o for o in self.outs if o.name == n)
