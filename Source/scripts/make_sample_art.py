"""Original flat illustrations and calm music for the built-in sample story.

Usage: python scripts/make_sample_art.py <ffmpeg>
Writes app/storyexplainer/resources/sample/{sun,panels,cell,inverter,battery}.jpg and music-calm.m4a
"""
from __future__ import annotations

import math
import random
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "storyexplainer" / "resources" / "sample"

W, H = 1920, 1080


def svg(body: str, defs: str = "") -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}"><defs>{defs}</defs>{body}</svg>'


def stars(n: int, seed: int, ymax: int) -> str:
    rnd = random.Random(seed)
    out = []
    for _ in range(n):
        x, y, r = rnd.uniform(0, W), rnd.uniform(0, ymax), rnd.uniform(1.2, 3.4)
        out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r:.1f}" fill="#FFFFFF" opacity="{rnd.uniform(0.35, 0.95):.2f}"/>')
    return "".join(out)


def hills(y0: float, amp: float, color: str, seed: int, waves: int = 3) -> str:
    rnd = random.Random(seed)
    phase = rnd.uniform(0, 6.28)
    pts = []
    for i in range(0, 41):
        x = W * i / 40
        y = y0 - amp * (0.6 * math.sin(waves * math.pi * i / 40 + phase) + 0.4 * math.sin(2.3 * waves * math.pi * i / 40 + phase * 1.7))
        pts.append(f"{x:.1f},{y:.1f}")
    return f'<polygon points="0,{H} {" ".join(pts)} {W},{H}" fill="{color}"/>'


def art_sun() -> str:
    defs = """
<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1">
 <stop offset="0" stop-color="#0E1D52"/><stop offset="0.38" stop-color="#3E4FA8"/><stop offset="0.66" stop-color="#E7875A"/><stop offset="0.8" stop-color="#FFC97A"/></linearGradient>
<radialGradient id="glow" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="#FFF3B0" stop-opacity="0.95"/><stop offset="0.35" stop-color="#FFC24D" stop-opacity="0.55"/><stop offset="1" stop-color="#FF8A3D" stop-opacity="0"/></radialGradient>
<radialGradient id="disc" cx="0.45" cy="0.4" r="0.6"><stop offset="0" stop-color="#FFFBE0"/><stop offset="0.6" stop-color="#FFD86B"/><stop offset="1" stop-color="#FFB13B"/></radialGradient>
<linearGradient id="sea" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#F2A66B"/><stop offset="1" stop-color="#2B3F86"/></linearGradient>"""
    rays = "".join(
        f'<polygon points="960,700 {960 + 2200 * math.cos(a - 0.035):.0f},{700 - 2200 * math.sin(a - 0.035):.0f} {960 + 2200 * math.cos(a + 0.035):.0f},{700 - 2200 * math.sin(a + 0.035):.0f}" fill="#FFE9A8" opacity="0.10"/>'
        for a in [math.pi * (0.08 + 0.084 * i) for i in range(11)])
    birds = "".join(f'<path d="M {x} {y} q 14 -12 28 0 q 14 -12 28 0" stroke="#1B2552" stroke-width="5" fill="none" stroke-linecap="round"/>'
                    for x, y in ((540, 300), (600, 262), (650, 318), (1330, 220), (1380, 250)))
    body = f"""
<rect width="{W}" height="{H}" fill="url(#sky)"/>{stars(40, 3, 260)}{rays}
<circle cx="960" cy="700" r="520" fill="url(#glow)"/>
<circle cx="960" cy="700" r="190" fill="url(#disc)"/>
<rect y="700" width="{W}" height="380" fill="url(#sea)"/>
<g opacity="0.55">{''.join(f'<rect x="{960 - w / 2:.0f}" y="{720 + i * 26}" width="{w:.0f}" height="8" rx="4" fill="#FFE29A"/>' for i, w in enumerate([300, 250, 330, 210, 280, 170, 220, 130]))}</g>
{hills(860, 70, "#2C5E5A", 7, 2)}{hills(940, 60, "#1F4A47", 11, 3)}{hills(1010, 40, "#163936", 13, 4)}{birds}"""
    return svg(body, defs)


def art_panels() -> str:
    return Path(__file__).with_name("solar-roof.svg").read_text(encoding="utf-8")


def art_cell() -> str:
    defs = """
<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0E1434"/><stop offset="1" stop-color="#1D2458"/></linearGradient>
<linearGradient id="glass" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#BFE6FF" stop-opacity="0.65"/><stop offset="1" stop-color="#7CC4F5" stop-opacity="0.45"/></linearGradient>
<linearGradient id="n" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4C86FF"/><stop offset="1" stop-color="#2F5FE0"/></linearGradient>
<linearGradient id="p" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8A5CFF"/><stop offset="1" stop-color="#5B33D6"/></linearGradient>
<radialGradient id="bulb" cx="0.5" cy="0.45" r="0.5"><stop offset="0" stop-color="#FFF7C2"/><stop offset="0.5" stop-color="#FFD25E" stop-opacity="0.8"/><stop offset="1" stop-color="#FFB547" stop-opacity="0"/></radialGradient>
<filter id="blur"><feGaussianBlur stdDeviation="6"/></filter>"""
    photons = []
    for i, (x, y) in enumerate(((330, 80), (520, 40), (720, 90), (930, 30), (1110, 80))):
        pts = []
        for k in range(0, 61):
            t = k / 60
            px = x + 160 * t
            py = y + 260 * t
            off = 16 * math.sin(t * 6 * math.pi)
            pts.append(f"{px + off * 0.85:.1f},{py - off * 0.5:.1f}")
        photons.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="#FFD54A" stroke-width="6" stroke-linecap="round"/>')
        ex, ey = x + 160, y + 260
        photons.append(f'<polygon points="{ex + 18},{ey + 26} {ex - 14},{ey + 6} {ex + 14},{ey - 10}" fill="#FFD54A"/>')
    electrons = []
    rnd = random.Random(5)
    for i in range(14):
        x, y = rnd.uniform(380, 1380), rnd.uniform(470, 545)
        electrons.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="15" fill="#5CF2D6"/><rect x="{x - 7:.0f}" y="{y - 2:.0f}" width="14" height="4" fill="#0E1434"/>')
        electrons.append(f'<rect x="{x - 70:.0f}" y="{y - 3:.0f}" width="46" height="6" rx="3" fill="#5CF2D6" opacity="0.35"/>')
    wire_dots = "".join(f'<circle cx="{x}" cy="{y}" r="11" fill="#5CF2D6"/>' for x, y in ((1520, 380), (1640, 300), (1760, 380), (1760, 700), (1600, 860)))
    body = f"""
<rect width="{W}" height="{H}" fill="url(#bg)"/>{stars(60, 9, 1080)}
<g>
 <rect x="300" y="330" width="1180" height="60" rx="10" fill="url(#glass)"/>
 <rect x="300" y="390" width="1180" height="190" fill="url(#n)"/>
 <rect x="300" y="578" width="1180" height="8" fill="#B5F5FF" filter="url(#blur)"/>
 <rect x="300" y="580" width="1180" height="230" fill="url(#p)"/>
 <rect x="300" y="810" width="1180" height="44" rx="6" fill="#A7B0C6"/>
 {''.join(f'<rect x="{360 + i * 140}" y="314" width="22" height="30" rx="4" fill="#DDE5F2"/>' for i in range(8))}
</g>
{''.join(photons)}{''.join(electrons)}
<path d="M 1480 360 C 1600 360 1560 280 1700 280 C 1800 280 1780 420 1780 520 L 1780 760 C 1780 870 1640 880 1480 840" fill="none" stroke="#DDE5F2" stroke-width="12" stroke-linecap="round"/>
{wire_dots}
<circle cx="1780" cy="560" r="150" fill="url(#bulb)"/>
<circle cx="1780" cy="560" r="62" fill="#FFF1A8"/><rect x="1752" y="616" width="56" height="50" rx="8" fill="#C9D2E3"/>"""
    return svg(body, defs)


def art_inverter() -> str:
    defs = """
<linearGradient id="wall" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFF6EA"/><stop offset="1" stop-color="#FFE4C7"/></linearGradient>
<linearGradient id="box" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#FFFFFF"/><stop offset="1" stop-color="#DCE3EF"/></linearGradient>
<radialGradient id="lamp" cx="0.5" cy="0.3" r="0.6"><stop offset="0" stop-color="#FFE7A3" stop-opacity="0.9"/><stop offset="1" stop-color="#FFE7A3" stop-opacity="0"/></radialGradient>
<linearGradient id="floor" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#E3B98A"/><stop offset="1" stop-color="#C9955F"/></linearGradient>
<filter id="sh" x="-20%" y="-20%" width="140%" height="160%"><feDropShadow dx="0" dy="16" stdDeviation="18" flood-color="#7A4E22" flood-opacity="0.25"/></filter>"""
    sine = " ".join(f"{1010 + i * 6:.0f},{470 - 70 * math.sin(i * 6 / 120 * 2 * math.pi):.1f}" for i in range(0, 61))
    body = f"""
<rect width="{W}" height="{H}" fill="url(#wall)"/>
<rect y="860" width="{W}" height="220" fill="url(#floor)"/>
<path d="M -20 470 H 520" stroke="#3A4566" stroke-width="16" stroke-linecap="round"/>
<g stroke="#2F6BFF" stroke-width="12" stroke-linecap="round"><path d="M 120 400 H 380"/><path d="M 120 430 H 160 M 200 430 H 240 M 280 430 H 320 M 360 430 H 380"/></g>
<g filter="url(#sh)"><rect x="520" y="300" width="360" height="360" rx="34" fill="url(#box)"/></g>
<rect x="575" y="350" width="250" height="120" rx="16" fill="#1E2747"/>
<polyline points="600,410 640,410 640,380 680,380 680,440 720,440 720,380 760,380 760,410 800,410" fill="none" stroke="#2DD4B4" stroke-width="7"/>
<circle cx="610" cy="560" r="16" fill="#3DDC97"/><rect x="650" y="548" width="170" height="24" rx="12" fill="#C9D2E3"/>
<rect x="580" y="600" width="240" height="16" rx="8" fill="#C9D2E3"/>
<path d="M 880 470 H 1010" stroke="#3A4566" stroke-width="16" stroke-linecap="round"/>
<polyline points="{sine}" fill="none" stroke="#14B898" stroke-width="14" stroke-linecap="round"/>
<path d="M 1370 470 H 1460 V 880" stroke="#3A4566" stroke-width="16" stroke-linecap="round" fill="none"/>
<circle cx="1640" cy="360" r="260" fill="url(#lamp)"/>
<path d="M 1560 330 L 1720 330 L 1680 230 L 1600 230 Z" fill="#FFB547"/>
<rect x="1632" y="330" width="16" height="520" fill="#4A3B2A"/><ellipse cx="1640" cy="860" rx="90" ry="20" fill="#4A3B2A"/>
<rect x="1080" y="640" width="300" height="190" rx="14" fill="#1E2747"/><rect x="1098" y="658" width="264" height="150" rx="6" fill="#4F86FF"/>
<polygon points="1160,700 1160,770 1220,735" fill="#FFFFFF" opacity="0.9"/>
<rect x="1200" y="830" width="60" height="30" fill="#1E2747"/><rect x="1140" y="855" width="180" height="14" rx="7" fill="#1E2747"/>"""
    return svg(body, defs)


def art_battery() -> str:
    defs = """
<linearGradient id="sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#070B22"/><stop offset="1" stop-color="#22306A"/></linearGradient>
<radialGradient id="moonglow" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="#DCE6FF" stop-opacity="0.45"/><stop offset="1" stop-color="#DCE6FF" stop-opacity="0"/></radialGradient>
<radialGradient id="win" cx="0.5" cy="0.5" r="0.7"><stop offset="0" stop-color="#FFE38A"/><stop offset="1" stop-color="#FFB547"/></radialGradient>
<linearGradient id="bat" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#F3F6FC"/><stop offset="1" stop-color="#C9D2E3"/></linearGradient>
<radialGradient id="halo" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="#3DDC97" stop-opacity="0.35"/><stop offset="1" stop-color="#3DDC97" stop-opacity="0"/></radialGradient>
<mask id="crescent"><rect width="1920" height="1080" fill="white"/><circle cx="1606" cy="190" r="92" fill="black"/></mask>"""
    windows = "".join(f'<rect x="{x}" y="{y}" width="110" height="100" rx="8" fill="url(#win)"/>' for x, y in ((700, 610), (880, 610), (1060, 610), (700, 450), (1060, 450)))
    glow = "".join(f'<rect x="{x - 30}" y="{y - 30}" width="170" height="160" rx="30" fill="#FFC94D" opacity="0.12"/>' for x, y in ((700, 610), (880, 610), (1060, 610), (700, 450), (1060, 450)))
    body = f"""
<rect width="{W}" height="{H}" fill="url(#sky)"/>{stars(160, 21, 700)}
<circle cx="1560" cy="220" r="240" fill="url(#moonglow)"/>
<circle cx="1560" cy="220" r="96" fill="#EEF2FF" mask="url(#crescent)"/>
{hills(900, 50, "#18254D", 4, 2)}
<rect y="880" width="{W}" height="200" fill="#101A36"/>
<rect x="640" y="400" width="620" height="480" fill="#2A355F"/>
<polygon points="600,410 950,190 1300,410" fill="#1C254A"/>
{glow}{windows}
<rect x="900" y="760" width="120" height="120" rx="8" fill="#14193A"/>
<circle cx="1470" cy="650" r="230" fill="url(#halo)"/>
<rect x="1370" y="470" width="200" height="380" rx="30" fill="url(#bat)"/>
<rect x="1430" y="446" width="80" height="34" rx="10" fill="#C9D2E3"/>
{''.join(f'<rect x="1402" y="{790 - i * 78}" width="136" height="58" rx="12" fill="{"#3DDC97" if i < 3 else "#3A4566"}"/>' for i in range(4))}
<polygon points="1478,520 1440,600 1472,600 1458,660 1504,574 1472,574 1490,520" fill="#FFB547"/>
<path d="M 1260 800 C 1310 800 1320 760 1370 760" stroke="#3DDC97" stroke-width="10" fill="none" stroke-linecap="round"/>"""
    return svg(body, defs)


def main():
    ffmpeg = sys.argv[1] if len(sys.argv) > 1 else "ffmpeg"
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("sun", art_sun), ("panels", art_panels), ("cell", art_cell), ("inverter", art_inverter), ("battery", art_battery)):
        src = OUT / f"{name}.svg"
        png = OUT / f"{name}.png"
        src.write_text(fn(), encoding="utf-8")
        subprocess.run(["rsvg-convert", "-w", str(W), "-h", str(H), "-o", str(png), str(src)], check=True)
        Image.open(png).convert("RGB").save(OUT / f"{name}.jpg", quality=88, optimize=True, progressive=True)
        png.unlink()
        src.unlink()
    # calm ambient pad: four chords, 4 s each, soft attack, echo and low-pass
    chords = [(130.81, 164.81, 196.00, 246.94, 659.25), (110.00, 130.81, 164.81, 196.00, 523.25),
              (87.31, 110.00, 130.81, 164.81, 440.00), (98.00, 123.47, 146.83, 164.81, 493.88)]
    terms = []
    for k, ch in enumerate(chords):
        gate = f"between(mod(t,16),{4 * k},{4 * k + 4})"
        env = f"pow(sin(PI*mod(t,4)/4),0.6)"
        tones = "+".join([f"0.20*sin(2*PI*{f}*t)+0.05*sin(4*PI*{f}*t)" for f in ch[:4]] + [f"0.06*sin(2*PI*{ch[4]}*t)*(0.5+0.5*sin(2*PI*0.5*t))"])
        terms.append(f"{gate}*{env}*({tones})")
    expr = "0.55*(" + "+".join(terms) + ")"
    subprocess.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", f"aevalsrc='{expr}|{expr}':s=48000:d=48",
                    "-af", "aecho=0.8:0.6:180|360:0.25|0.15,lowpass=f=2600,highpass=f=50,afade=t=in:d=2,afade=t=out:st=45:d=3,volume=1.6",
                    "-c:a", "aac", "-b:a", "128k", str(OUT / "music-calm.m4a")], check=True)
    print("sample art written to", OUT)


if __name__ == "__main__":
    main()
