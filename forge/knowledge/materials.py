"""Material data in SI units. Typical published values; a project certificate always takes priority."""
import re

def _m(pat, E, nu, rho, fy, fu, k=None, src=""):
    return dict(pattern=pat, E=E * 1e9, nu=nu, density=rho, fy=fy * 1e6, fu=fu * 1e6, k=k, source=src)

EC3 = "EN 1993-1-1 Table 3.1 (t <= 40 mm)"
TYP = "typical published values"
MATERIALS = {
    "S235": _m(r"\bS\s?235\w*", 210, .3, 7850, 235, 360, 50, EC3), "S275": _m(r"\bS\s?275\w*", 210, .3, 7850, 275, 430, 50, EC3),
    "S355": _m(r"\bS\s?355\w*", 210, .3, 7850, 355, 490, 50, EC3), "S460": _m(r"\bS\s?460\w*", 210, .3, 7850, 460, 540, 50, EC3),
    "A36": _m(r"\bA36\b", 200, .29, 7850, 250, 400, 50, "ASTM A36"), "A992": _m(r"\bA992\b", 200, .3, 7850, 345, 450, 50, "ASTM A992"),
    "304 stainless": _m(r"\b(?:AISI |SS ?|grade |type )?304L?\b(?: stainless)?", 193, .29, 8000, 215, 505, 16.2, TYP),
    "316 stainless": _m(r"\b(?:AISI |SS ?|grade |type )?316L?\b(?: stainless)?", 193, .3, 8000, 205, 515, 16.3, TYP),
    "6061-T6": _m(r"\b6061(?:-?T6)?\b", 68.9, .33, 2700, 276, 310, 167, TYP), "6082-T6": _m(r"\b6082(?:-?T6)?\b", 70, .33, 2700, 260, 310, 172, TYP),
    "7075-T6": _m(r"\b7075(?:-?T6)?\b", 71.7, .33, 2810, 503, 572, 130, TYP),
    "Ti-6Al-4V": _m(r"\bTi-?6Al-?4V\b|\bgrade 5 titanium\b", 113.8, .34, 4430, 880, 950, 6.7, TYP),
    "1045 steel": _m(r"\b(?:AISI |SAE )?1045\b", 205, .29, 7850, 530, 625, 50, "typical, cold drawn"),
    "4140 steel": _m(r"\b(?:AISI |SAE )?4140\b", 205, .29, 7850, 655, 1020, 42, "typical, normalised"),
    "C16 timber": _m(r"\bC16\b", 8, .3, 370, 16, 16, .13, "EN 338"), "C24 timber": _m(r"\bC24\b", 11, .3, 420, 24, 24, .13, "EN 338"),
    "C30 timber": _m(r"\bC30\b(?!/)", 12, .3, 460, 30, 30, .13, "EN 338"), "GL24h": _m(r"\bGL\s?24h?\b", 11.5, .3, 420, 24, 24, .13, "EN 14080"),
}
CONCRETE = re.compile(r"\bC(\d{2})/(\d{2})\b")
FLUIDS = {  # density kg/m3, dynamic viscosity Pa s, near 20 C
    "water": (998.0, 1.002e-3), "seawater": (1025.0, 1.07e-3), "air": (1.204, 1.825e-5),
    "diesel": (840.0, 2.9e-3), "hydraulic oil": (870.0, 4.0e-2), "ethylene glycol": (1113.0, 1.99e-2)}


def find_materials(text):
    hits = []
    for n, m in MATERIALS.items():
        for h in re.finditer(m["pattern"], text, re.I if "steel" in n or "stain" in n else 0):
            # bare 304/316/1045/4140 are often plain numbers: require a material word nearby
            if h.group().isdigit() and not re.search(r"steel|stainless|alumin|alloy|AISI|SAE|grade", text[max(0, h.start() - 30):h.end() + 25], re.I):
                continue
            hits.append((h.start(), n))
    return [n for _, n in sorted(hits)]
