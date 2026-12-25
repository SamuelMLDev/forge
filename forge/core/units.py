"""Units: every number inside FORGE is a float in SI base units. Conversion happens only here."""
from __future__ import annotations
import re
from functools import lru_cache
import pint

ureg = pint.UnitRegistry()
ureg.define("percent = 0.01 = %")
ureg.define("kva = 1000 * volt * ampere")

_ATOMS = ["kilonewtons", "kilonewton", "newtons", "newton", "megapascals", "kilopascals", "pascals", "millimetres", "millimeters",
          "millimetre", "millimeter", "centimetres", "centimeters", "metres", "meters", "metre", "meter", "kilometres", "kilometers",
          "inches", "inch", "feet", "foot", "litres", "liters", "litre", "liter", "kilograms", "kilogram", "tonnes", "tonne", "seconds",
          "second", "minutes", "minute", "hours", "hour", "degrees celsius", "degrees", "degree", "kilowatts", "kilowatt", "watts", "watt",
          "volts", "volt", "amperes", "amps", "amp", "ohms", "ohm", "microfarads", "farads", "farad", "hertz",
          "kNm", "MNm", "Nmm", "Nm", "kPa", "MPa", "GPa", "Pa", "mbar", "bar", "psi", "ksi", "kip", "lbf", "lb", "plf", "psf", "rpm", "rev/min",
          "kN", "MN", "mN", "N", "kgf", "kg", "mg", "g", "km", "mm", "cm", "µm", "um", "nm", "ft", "in", "m",
          "kWh", "kW", "MW", "mW", "GW", "W", "kVA", "hp", "kV", "mV", "V", "mA", "kA", "A", "mΩ", "kΩ", "MΩ", "Ω", "mohm", "kohm",
          "µF", "uF", "nF", "pF", "mF", "F", "µH", "uH", "mH", "H", "kHz", "MHz", "GHz", "Hz",
          "kJ", "MJ", "J", "°C", "degC", "deg C", "K", "deg", "°", "rad", "percent", "per cent", "cSt", "cP", "mL", "ml", "L", "l", "s", "min", "hr", "h", "%"]
_PINT = {"kNm": "kN*m", "MNm": "MN*m", "Nmm": "N*mm", "Nm": "N*m", "°C": "degC", "deg C": "degC", "degrees celsius": "degC", "°": "deg",
         "degrees": "deg", "degree": "deg", "plf": "lbf/ft", "psf": "lbf/ft**2", "l": "liter", "L": "liter", "Ω": "ohm", "mΩ": "mohm", "kΩ": "kohm",
         "MΩ": "Mohm", "kVA": "kva", "g": "gram", "rev/min": "rpm", "hr": "hour", "h": "hour", "min": "minute", "amps": "ampere", "amp": "ampere",
         "lb": "lbf", "%": "percent", "per cent": "percent", "microfarads": "uF", "inch": "inch", "in": "inch", "K": "kelvin", "nm": "nanometer", "s": "second"}
_A = "|".join(re.escape(a) for a in sorted(set(_ATOMS), key=len, reverse=True))
_POW = r"(?:\s?(?:\*\*|\^)\s?-?\d|[²³⁴]|[234](?!\d|\.\d))?"
_ONE = rf"(?:{_A})(?![A-Za-zµΩ]){_POW}"
_PER = rf"(?:\s?(?:/|\bper\b)\s?(?:square |cubic )?\(?{_ONE}|\s?[·*.⋅]\s?{_ONE}|[ -](?:m|mm|s)(?![A-Za-z]){_POW}(?=\s|$|[.,;)]))"
UNIT_RE = rf"(?:W/m\s?[²2]?\s?K|J/kg\s?K|1?\s?/\s?(?:K|°C)|per (?:K|°C))(?![A-Za-z])|{_ONE}(?:{_PER}\)?)*"
NUM_RE = r"[-+−]?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)(?:\s?[x×*]\s?10\s?\^?\s?[-−]?\d+|[eE][-+]?\d+)?"
_SUP = str.maketrans({"²": "2", "³": "3", "⁴": "4"})


def parse_number(s: str) -> float:
    s = s.replace("−", "-").replace(",", "")
    m = re.match(r"(.*?)\s?[x×*]\s?10\s?\^?\s?(-?\d+)$", s)
    return float(m.group(1)) * 10 ** int(m.group(2)) if m else float(s)


@lru_cache(maxsize=4096)
def unit_info(unit: str) -> tuple[float, float, str]:
    """(factor, offset, dimensionality) so that SI = value*factor + offset."""
    if unit in ("", "-", "1"):
        return 1.0, 0.0, "1"
    if re.fullmatch(r"(?:1?\s?/|per)\s?(?:K|°C)", unit):
        unit = "1/K"
    u = re.sub(r"(?<=[a-z0-9²])\s?K$", "/K", unit) if re.fullmatch(r"(?:W/m\s?[²2]?|J/kg)\s?K", unit) else unit
    u = re.sub(r"\bper\b", "/", u)
    u = re.sub(r"/\s*(m|m2|m²|m\*\*2|kg)\s*[·⋅.* ]\s*(K|°C)", r"/\1/\2", u)   # by convention W/m·K means W/(m·K)
    u = re.sub(r"/\s*\(([^()]*)\)", lambda m: "/" + re.sub(r"\s*[·⋅.* ]\s*", "/", m.group(1).strip()), u)   # W/(m·K)
    u = re.sub(r"/\s*square\s+(\w+)", r"/\1**2", u)
    u = re.sub(r"/\s*cubic\s+(\w+)", r"/\1**3", u)
    u = re.sub(r"([²³⁴])", lambda m: "**" + m.group(1).translate(_SUP), u)
    u = u.replace("^", "**").replace("·", "*").replace("⋅", "*")

    def atom(m):
        a, p = m.group(1), m.group(2)
        a = _PINT.get(a, a)
        a = f"({a})" if "*" in a or "/" in a else a
        return a + (f"**{p}" if p else "")
    u = re.sub(rf"({_A})(?![A-Za-zµΩ])([234])?(?!\d)", atom, u)
    u = re.sub(r"(?<=[\w)])[ .-]+(?=[a-zA-Z(])", "*", u.strip())
    if u == "degC":
        return 1.0, 273.15, "[temperature]"
    u = u.replace("degC", "delta_degC")
    q = ureg.Quantity(1.0, u).to_base_units()
    return float(q.magnitude), 0.0, str(dict(sorted(q.dimensionality.items()))) if q.dimensionality else "1"


def to_si(value: float, unit: str) -> float:
    f, o, _ = unit_info(unit)
    return value * f + o


def from_si(value: float, unit: str) -> float:
    f, o, _ = unit_info(unit)
    return (value - o) / f


def dim(unit: str) -> str:
    d = unit_info(unit)[2]
    return "1" if d in ("{}", "1") else d


def fmt(value_si: float, unit: str, sig: int = 4) -> str:
    v = from_si(value_si, unit)
    s = f"{v:.{sig}g}"
    if "e" in s and 1e-3 < abs(v) < 1e7:
        s = f"{v:.0f}" if abs(v) >= 1000 else f"{v:.6f}".rstrip("0")
    return f"{s} {unit}".strip()
