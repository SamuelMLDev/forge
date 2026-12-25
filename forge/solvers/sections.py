"""Steel sections. Properties are computed from the rolled dimensions, not typed in from tables."""
from dataclasses import dataclass
from math import pi

_IPE = "80:46,3.8,5.2,5;100:55,4.1,5.7,7;120:64,4.4,6.3,7;140:73,4.7,6.9,7;160:82,5,7.4,9;180:91,5.3,8,9;200:100,5.6,8.5,12;220:110,5.9,9.2,12;240:120,6.2,9.8,15;270:135,6.6,10.2,15;300:150,7.1,10.7,15;330:160,7.5,11.5,18;360:170,8,12.7,18;400:180,8.6,13.5,21;450:190,9.4,14.6,21;500:200,10.2,16,21;550:210,11.1,17.2,24;600:220,12,19,24"
_HEA = "100:96,100,5,8,12;120:114,120,5,8,12;140:133,140,5.5,8.5,12;160:152,160,6,9,15;180:171,180,6,9.5,15;200:190,200,6.5,10,18;220:210,220,7,11,18;240:230,240,7.5,12,21;260:250,260,7.5,12.5,24;280:270,280,8,13,24;300:290,300,8.5,14,27;320:310,300,9,15.5,27;340:330,300,9.5,16.5,27;360:350,300,10,17.5,27;400:390,300,11,19,27;450:440,300,11.5,21,27;500:490,300,12,23,27;550:540,300,12.5,24,27;600:590,300,13,25,27"
_HEB = "100:100,100,6,10,12;120:120,120,6.5,11,12;140:140,140,7,12,12;160:160,160,8,13,15;180:180,180,8.5,14,15;200:200,200,9,15,18;220:220,220,9.5,16,18;240:240,240,10,17,21;260:260,260,10,17.5,24;280:280,280,10.5,18,24;300:300,300,11,19,27;320:320,300,11.5,20.5,27;340:340,300,12,21.5,27;360:360,300,12.5,22.5,27;400:400,300,13.5,24,27;450:450,300,14,26,27;500:500,300,14.5,28,27;550:550,300,15,29,27;600:600,300,15.5,30,27"


@dataclass(frozen=True)
class ISection:
    name: str
    h: float; b: float; tw: float; tf: float; r: float

    def props(self):
        h, b, tw, tf, r = self.h, self.b, self.tw, self.tf, self.r
        A = 2 * b * tf + (h - 2 * tf) * tw + (4 - pi) * r * r
        Iy = (b * h**3 - (b - tw) * (h - 2 * tf)**3) / 12 + .03 * r**4 + .2146 * r * r * (h - 2 * tf - .4468 * r)**2
        Iz = (2 * tf * b**3 + (h - 2 * tf) * tw**3) / 12 + .03 * r**4 + .2146 * r * r * (tw + .4468 * r)**2
        It = 2 / 3 * (b - .63 * tf) * tf**3 + (h - 2 * tf) * tw**3 / 3 + 2 * tw / tf * (.145 + .1 * r / tf) * (((r + tw / 2)**2 + (r + tf)**2 - r * r) / (2 * r + tf))**4
        Iw = tf * b**3 / 24 * (h - tf)**2
        Wy = tw * h * h / 4 + (b - tw) * (h - tf) * tf + (4 - pi) / 2 * r * r * (h - 2 * tf) + (3 * pi - 10) / 3 * r**3
        Wz = b * b * tf / 2 + (h - 2 * tf) / 4 * tw * tw + r**3 * (10 / 3 - pi) + (2 - pi / 2) * tw * r * r
        Av = max(A - 2 * b * tf + (tw + 2 * r) * tf, (h - 2 * tf) * tw)
        return dict(A=A, Iy=Iy, Iz=Iz, It=It, Iw=Iw, Wply=Wy, Wely=2 * Iy / h, Wplz=Wz, Welz=2 * Iz / b, Av=Av)

    def klass(self, fy, compression=False):
        """EN 1993-1-1 Table 5.2 section class, 1 to 4."""
        e = (235e6 / fy)**.5
        cf, cw = (self.b - self.tw - 2 * self.r) / 2 / self.tf, (self.h - 2 * self.tf - 2 * self.r) / self.tw
        fl = next((i + 1 for i, k in enumerate((9, 10, 14)) if cf <= k * e), 4)
        we = next((i + 1 for i, k in enumerate((33, 38, 42) if compression else (72, 83, 124)) if cw <= k * e), 4)
        return max(fl, we)


def _parse(fam, s):
    for item in s.split(";"):
        n, v = item.split(":")
        v = [float(x) / 1000 for x in v.split(",")]
        h, b, tw, tf, r = v if len(v) == 5 else [float(n) / 1000] + v
        yield ISection(f"{fam} {n}", h, b, tw, tf, r)


I_SECTIONS = sorted([*_parse("IPE", _IPE), *_parse("HEA", _HEA), *_parse("HEB", _HEB)], key=lambda s: s.props()["A"])
I_NAMES = [s.name for s in I_SECTIONS]
CHS = [(D / 1e3, t / 1e3) for D, t in [(42.4, 3.2), (48.3, 3.2), (60.3, 4), (76.1, 4), (88.9, 4), (114.3, 5), (139.7, 5), (168.3, 6.3), (193.7, 6.3), (219.1, 8), (273, 8), (323.9, 10), (406.4, 12.5)]]
CHS_NAMES = [f"CHS {D*1e3:g}x{t*1e3:g}" for D, t in CHS]


def chs(i):
    D, t = CHS[int(i)]
    d = D - 2 * t
    return dict(D=D, t=t, A=pi / 4 * (D * D - d * d), I=pi / 64 * (D**4 - d**4))
