"""Store promotional images built from the app's real screenshots and real exported frames.

Usage: python scripts/make_store_art.py <StoreAssets dir> <promo frames dir>
Writes StoreAssets/Promotional/*.png
"""
from __future__ import annotations

import base64
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SA = Path(sys.argv[1])
FRAMES = Path(sys.argv[2])
OUT = SA / "Promotional"
OUT.mkdir(parents=True, exist_ok=True)
ICON = ROOT / "app" / "storyexplainer" / "resources" / "brand" / "app-icon-1024.png"


def data_uri(p: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(p.read_bytes()).decode()


BG = """
<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
  <stop offset="0" stop-color="#0D0A2B"/><stop offset="0.55" stop-color="#25186A"/><stop offset="1" stop-color="#4C34D8"/></linearGradient>
<radialGradient id="g1" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="#8E80FF" stop-opacity="0.55"/><stop offset="1" stop-color="#8E80FF" stop-opacity="0"/></radialGradient>
<radialGradient id="g2" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="#2DD4B4" stop-opacity="0.35"/><stop offset="1" stop-color="#2DD4B4" stop-opacity="0"/></radialGradient>
<filter id="shadow" x="-20%" y="-20%" width="140%" height="150%"><feDropShadow dx="0" dy="40" stdDeviation="50" flood-color="#05031A" flood-opacity="0.6"/></filter>
"""


def render(svg: str, out: Path, w: int, h: int):
    tmp = out.with_suffix(".svg")
    tmp.write_text(svg, encoding="utf-8")
    subprocess.run(["rsvg-convert", "-w", str(w), "-h", str(h), "-o", str(out), str(tmp)], check=True)
    tmp.unlink()
    print("wrote", out.name)


def background(w, h):
    return (f'<rect width="{w}" height="{h}" fill="url(#bg)"/>'
            f'<circle cx="{w * 0.82}" cy="{h * 0.18}" r="{max(w, h) * 0.45}" fill="url(#g1)"/>'
            f'<circle cx="{w * 0.1}" cy="{h * 0.95}" r="{max(w, h) * 0.4}" fill="url(#g2)"/>')


def framed_image(uri, x, y, w, h, r, border="#FFFFFF", bw=0, cid="c"):
    return (f'<clipPath id="{cid}"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}"/></clipPath>'
            f'<g filter="url(#shadow)"><rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="#111"/></g>'
            f'<image href="{uri}" x="{x}" y="{y}" width="{w}" height="{h}" clip-path="url(#{cid})" preserveAspectRatio="xMidYMid slice"/>'
            + (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="none" stroke="{border}" stroke-width="{bw}"/>' if bw else ""))


def jpg_uri(p: Path) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(p.read_bytes()).decode()


def super_hero(lang: str):
    """16:9 hero: no words at all (Store rule). One story shown in the three shapes the app exports,
    built from the sample story's own pictures, with a narration waveform and a timeline strip."""
    import math
    W, H = 3840, 2160
    S = ROOT / "app" / "storyexplainer" / "resources" / "sample"
    pic = {k: jpg_uri(S / f"{k}.jpg") for k in ("sun", "panels", "cell", "inverter", "battery")}
    mirror = lang == "ar"

    def X(x, w):  # mirror horizontally for the right-to-left listing
        return W - x - w if mirror else x

    body = background(W, H)
    # landscape frame
    body += framed_image(pic["panels"], X(420, 2080), 380, 2080, 1170, 40, "#FFFFFF", 0, "l")
    # vertical frame, reframed on the sun
    vx = X(2640, 760)
    body += (f'<clipPath id="v"><rect x="{vx}" y="250" width="760" height="1351" rx="60"/></clipPath>'
             f'<g filter="url(#shadow)"><rect x="{vx}" y="250" width="760" height="1351" rx="60" fill="#111"/></g>'
             f'<image href="{pic["sun"]}" x="{vx - 820}" y="250" width="2402" height="1351" clip-path="url(#v)" preserveAspectRatio="xMidYMid slice"/>'
             f'<rect x="{vx}" y="250" width="760" height="1351" rx="60" fill="none" stroke="#FFFFFF" stroke-width="12"/>')
    # square frame overlapping the landscape one
    sx = X(240, 760)
    body += (f'<clipPath id="q"><rect x="{sx}" y="1180" width="760" height="760" rx="48"/></clipPath>'
             f'<g filter="url(#shadow)"><rect x="{sx}" y="1180" width="760" height="760" rx="48" fill="#111"/></g>'
             f'<image href="{pic["battery"]}" x="{sx - 400}" y="1180" width="1351" height="760" clip-path="url(#q)" preserveAspectRatio="xMidYMid slice"/>'
             f'<rect x="{sx}" y="1180" width="760" height="760" rx="48" fill="none" stroke="#FFFFFF" stroke-width="12"/>')
    # timeline strip of scene thumbnails
    tx0, ty, tw, th, gap = 1140, 1690, 300, 169, 26
    keys = ["sun", "panels", "cell", "inverter", "battery"]
    if mirror:
        keys = keys[::-1]
    for i, k in enumerate(keys):
        x = X(tx0 + i * (tw + gap), tw)
        body += (f'<clipPath id="t{i}"><rect x="{x}" y="{ty}" width="{tw}" height="{th}" rx="18"/></clipPath>'
                 f'<image href="{pic[k]}" x="{x}" y="{ty}" width="{tw}" height="{th}" clip-path="url(#t{i})" preserveAspectRatio="xMidYMid slice"/>'
                 f'<rect x="{x}" y="{ty}" width="{tw}" height="{th}" rx="18" fill="none" stroke="#FFFFFF" stroke-opacity="0.85" stroke-width="5"/>')
    # narration waveform under the strip
    wx0, wy, ww = 1140, 1965, 5 * tw + 4 * gap
    bars = []
    n = 120
    for i in range(n):
        a = abs(math.sin(i * 0.37) * 0.6 + math.sin(i * 0.11 + 1.3) * 0.4) * (0.35 + 0.65 * abs(math.sin(i * 0.05)))
        hh = 12 + 90 * a
        bx = wx0 + i * ww / n
        if mirror:
            bx = W - bx - 9
        bars.append(f'<rect x="{bx:.1f}" y="{wy - hh / 2:.1f}" width="9" height="{hh:.1f}" rx="4.5" fill="#2DD4B4" fill-opacity="0.9"/>')
    body += "".join(bars)
    # playhead
    px = X(tx0 + 2 * (tw + gap) + 140, 8)
    body += f'<rect x="{px}" y="{ty - 40}" width="8" height="{wy + 70 - ty + 40}" rx="4" fill="#FFFFFF"/><circle cx="{px + 4}" cy="{ty - 40}" r="20" fill="#FFFFFF"/>'
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{W}" height="{H}"><defs>{BG}</defs>{body}</svg>'
    render(svg, OUT / f"super-hero-art-3840x2160{'' if lang == 'en' else '-ar'}.png", W, H)
    render(svg, OUT / f"super-hero-art-1920x1080{'' if lang == 'en' else '-ar'}.png", 1920, 1080)


TEXT = {
    "en": {"name": "StoryExplainer Studio Pro", "tag": "Narrated story and explainer videos", "font": "Inter",
           "points": ["Pictures, voice and captions", "Landscape, vertical, square", "Offline, no account"]},
    "ar": {"name": "استوديو القصص والشروحات", "tag": "فيديوهات قصصية وشروحات بصوتك", "font": "Noto Sans Arabic",
           "points": ["صور وصوت وترجمة", "أفقي وعمودي ومربع", "دون إنترنت ودون حساب"]},
}


def box_art(lang: str):
    W = H = 2160
    t = TEXT[lang]
    icon = data_uri(ICON)
    body = background(W, H)
    body += f'<image href="{icon}" x="{(W - 1060) / 2}" y="330" width="1060" height="1060"/>'
    body += (f'<text x="{W / 2}" y="1640" text-anchor="middle" font-family="{t["font"]}" font-weight="700" font-size="150" '
             f'fill="#FFFFFF">{t["name"]}</text>')
    body += (f'<text x="{W / 2}" y="1810" text-anchor="middle" font-family="{t["font"]}" font-weight="500" font-size="84" '
             f'fill="#CFC8FF">{t["tag"]}</text>')
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}"><defs>{BG}</defs>{body}</svg>'
    suffix = "" if lang == "en" else "-ar"
    render(svg, OUT / f"box-art-2160x2160{suffix}.png", W, H)
    render(svg, OUT / f"box-art-1080x1080{suffix}.png", 1080, 1080)


def poster_art(lang: str):
    W, H = 1440, 2160
    t = TEXT[lang]
    icon = data_uri(ICON)
    vert = data_uri(FRAMES / f"vert-{lang}.png")
    body = background(W, H)
    body += f'<image href="{icon}" x="{(W - 420) / 2}" y="150" width="420" height="420"/>'
    size = 104 if lang == "en" else 98
    body += (f'<text x="{W / 2}" y="720" text-anchor="middle" font-family="{t["font"]}" font-weight="700" font-size="{size}" '
             f'fill="#FFFFFF">{t["name"]}</text>')
    body += (f'<text x="{W / 2}" y="815" text-anchor="middle" font-family="{t["font"]}" font-weight="500" font-size="58" '
             f'fill="#CFC8FF">{t["tag"]}</text>')
    body += framed_image(vert, (W - 620) / 2, 960, 620, 1102, 52, "#FFFFFF", 12, "p1")
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}"><defs>{BG}</defs>{body}</svg>'
    suffix = "" if lang == "en" else "-ar"
    render(svg, OUT / f"poster-art-1440x2160{suffix}.png", W, H)
    render(svg, OUT / f"poster-art-720x1080{suffix}.png", 720, 1080)


def feature_graphic(lang: str):
    W, H = 1200, 630
    t = TEXT[lang]
    icon = data_uri(ICON)
    shot = data_uri(SA / "Screenshots" / lang / "01-editor.png")
    rtl = lang == "ar"
    body = background(W, H)
    tx, anchor = (1140, "end") if rtl else (60, "start")
    ix = 1140 - 88 if rtl else 60
    body += f'<image href="{icon}" x="{ix}" y="64" width="88" height="88"/>'
    body += (f'<text x="{tx}" y="212" text-anchor="{anchor}" font-family="{t["font"]}" font-weight="700" font-size="{34 if not rtl else 40}" '
             f'fill="#FFFFFF">{t["name"]}</text>')
    body += (f'<text x="{tx}" y="258" text-anchor="{anchor}" font-family="{t["font"]}" font-weight="500" font-size="24" '
             f'fill="#CFC8FF">{t["tag"]}</text>')
    for i, pt in enumerate(t["points"]):
        y = 345 + i * 56
        cx = tx - 10 if rtl else tx + 10
        body += f'<circle cx="{cx}" cy="{y - 9}" r="8" fill="{["#2DD4B4", "#FFB547", "#8E80FF"][i]}"/>'
        body += (f'<text x="{tx - 32 if rtl else tx + 32}" y="{y}" text-anchor="{anchor}" font-family="{t["font"]}" font-weight="600" '
                 f'font-size="26" fill="#FFFFFF">{pt}</text>')
    sx = 40 if rtl else 630
    body += framed_image(shot, sx, 160, 530, 298, 14, "#FFFFFF", 0, "f1")
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}"><defs>{BG}</defs>{body}</svg>'
    render(svg, OUT / f"feature-graphic-{lang}-1200x630.png", W, H)


def tile_icon():
    subprocess.run(["rsvg-convert", "-w", "300", "-h", "300", "-o", str(OUT / "store-app-tile-icon-300x300.png"),
                    str(ROOT / "app" / "storyexplainer" / "resources" / "brand" / "app-icon.svg")], check=True)
    print("wrote store-app-tile-icon-300x300.png")


if __name__ == "__main__":
    tile_icon()
    for lang in ("en", "ar"):
        super_hero(lang)
        box_art(lang)
        poster_art(lang)
        feature_graphic(lang)
