"""Every feature has a name and can be switched off: FORGE_OFF="double,reviewer". Nothing here depends on a particular task."""
import os

FEATURES = {
    "scout": "code-only inventory of the files, with duplicate and outdated-revision hints",
    "double": "two independent readings of the brief, compared by code",
    "twin": "executable checker written from the brief, with deliberately broken designs to test it",
    "library": "engineering helper functions copied into the task container",
    "vault": "keeps the best passing set of deliverables and restores it at the end",
    "guard": "reopens every deliverable and checks that it exists and opens",
    "reviewer": "fresh-eyes review, only when something is in doubt",
    "vision": "zoomed views of drawings",
    "conflicts": "code compares tables with the same columns across files and lists the cells that differ",
    "margins": "warns once when a hard rule passes with almost no margin or fails under its other reading",
    "improve": "one more optimisation round when a proven bound shows a gap, or no bound backs the objective",
    "reread": "read_drawing tool: two independent readings of a drawing region, compared before use",
    "loops": "breaks repeated identical actions",
}
OFF = {x.strip() for x in os.environ.get("FORGE_OFF", "").split(",") if x.strip()}
assert OFF <= set(FEATURES), f"unknown feature in FORGE_OFF: {OFF - set(FEATURES)}"
on = lambda name: name not in OFF

MODEL = os.environ.get("MODEL_NAME", "")
EFFORT = os.environ.get("REASONING_EFFORT", "high")
READ_EFFORT = os.environ.get("READ_EFFORT", "low")          # reading the brief needs less thought than solving it
MAX_OUTPUT = int(os.environ.get("MAX_OUTPUT_TOKENS", "32000"))
TOKEN_BUDGET = int(os.environ.get("TOKEN_BUDGET", "6000000"))   # input + output, uncached, before the harness wraps up
MAX_TURNS = int(os.environ.get("MAX_TURNS", "250"))
FIX_ROUNDS = int(os.environ.get("FIX_ROUNDS", "3"))
RESERVE = 300                                                   # seconds kept for the final checks
