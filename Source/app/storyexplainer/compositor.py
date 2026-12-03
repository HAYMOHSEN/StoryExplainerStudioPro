"""Draws one video frame for any time t. Used by both the live preview and the export,
so what you see while editing is exactly what is written to the file.

Motion uses sub-pixel source rectangles on an image pre-scaled to about the size it is
drawn at, which keeps slow zooms and pans free of jitter and shimmer.
"""
from __future__ import annotations

import hashlib
import logging
import math
import os
import threading
from collections import OrderedDict
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QImage, QImageIOHandler, QImageReader, QLinearGradient, QPainter, QPen,
                           QRadialGradient, QTextLayout, QTextOption)

from .captions import is_rtl
from .fonts import CAPTION_FAMILIES, make_font
from .model import CAPTION_SIZES, Project
from .timeline import SceneTiming, Timeline, master_fade

log = logging.getLogger(__name__)

MAX_ZOOM_K = 0.22
QImageReader.setAllocationLimit(1024)  # MB; large photos are decoded downscaled anyway
QT_READABLE = {bytes(f).decode().lower() for f in QImageReader.supportedImageFormats()}


# ----------------------------------------------------------------- images
def _rotated(reader: QImageReader) -> bool:
    try:
        return bool(reader.transformation() & QImageIOHandler.Transformation.TransformationRotate90)
    except Exception:
        return False


def image_size(path: str) -> tuple[int, int]:
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    if not size.isValid():
        return 0, 0
    w, h = size.width(), size.height()
    if _rotated(reader):
        w, h = h, w
    return w, h


def _converted_path(path: str) -> str:
    from .paths import cache_dir
    try:
        st = os.stat(path)
        key = f"{path}|{st.st_size}|{st.st_mtime}"
    except OSError:
        key = path
    return str(cache_dir() / ("img-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:20] + ".png"))


def decode_image(path: str, need_w: int = 0, need_h: int = 0) -> QImage | None:
    """Decode an image so it covers need_w x need_h (or full size when 0). None if unreadable."""
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    source = path
    if not reader.canRead():
        conv = _converted_path(path)
        if not os.path.isfile(conv):
            try:
                from .ffmpeg import convert_image_to_png
                convert_image_to_png(path, conv)
            except Exception as e:  # unreadable by both Qt and FFmpeg
                log.info("Cannot decode image %s: %s", path, e)
                return None
        reader = QImageReader(conv)
        reader.setAutoTransform(True)
        source = conv
        if not reader.canRead():
            return None
    size = reader.size()
    rotated = _rotated(reader)
    if size.isValid() and need_w > 0 and need_h > 0:
        iw, ih = (size.height(), size.width()) if rotated else (size.width(), size.height())
        f = max(need_w / iw, need_h / ih)
        if f < 0.5 and bytes(reader.format()).lower() in (b"jpeg", b"jpg"):
            # let the JPEG decoder skip detail we do not need (big speed-up on camera photos)
            sw, sh = int(iw * f * 1.5) + 2, int(ih * f * 1.5) + 2
            if rotated:
                sw, sh = sh, sw
            reader.setScaledSize(QSize(sw, sh))
    img = reader.read()
    if img.isNull():
        log.info("QImageReader failed for %s: %s", source, reader.errorString())
        return None
    if img.format() not in (QImage.Format.Format_RGB32, QImage.Format.Format_ARGB32_Premultiplied):
        img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied if img.hasAlphaChannel() else QImage.Format.Format_RGB32)
    if need_w > 0 and need_h > 0:
        f = max(need_w / img.width(), need_h / img.height())
        if f < 0.95:
            img = img.scaled(max(1, round(img.width() * f)), max(1, round(img.height() * f)),
                             Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    return img


class ImageStore:
    """Thread-safe LRU cache of decoded, pre-scaled images."""

    def __init__(self, max_items: int = 40):
        self._lock = threading.Lock()
        self._items: OrderedDict = OrderedDict()
        self._max = max_items

    @staticmethod
    def _bucket(v: float) -> int:
        return int(math.ceil(v / 64.0) * 64)

    def get(self, path: str, need_w: float, need_h: float) -> QImage | None:
        try:
            st = os.stat(path)
        except (OSError, ValueError):
            return None
        key = ("img", path, st.st_mtime, st.st_size, self._bucket(need_w), self._bucket(need_h))
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key]
        img = decode_image(path, self._bucket(need_w), self._bucket(need_h))
        with self._lock:
            self._items[key] = img
            while len(self._items) > self._max:
                self._items.popitem(last=False)
        return img

    def get_blurred(self, path: str, w: int, h: int) -> QImage | None:
        try:
            st = os.stat(path)
        except (OSError, ValueError):
            return None
        key = ("blur", path, st.st_mtime, st.st_size, w, h)
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                return self._items[key]
        src = self.get(path, w / 8, h / 8)
        out = None
        if src is not None:
            out = blurred_cover(src, w, h)
        with self._lock:
            self._items[key] = out
            while len(self._items) > self._max:
                self._items.popitem(last=False)
        return out

    def clear(self):
        with self._lock:
            self._items.clear()


def blurred_cover(src: QImage, w: int, h: int) -> QImage:
    """Soft, darkened background made by repeated down/up-scaling (fast, no dependencies)."""
    iw, ih = src.width(), src.height()
    s = max(w / iw, h / ih)
    cw, ch = w / s, h / s
    crop = src.copy(int((iw - cw) / 2), int((ih - ch) / 2), max(1, int(cw)), max(1, int(ch)))
    small = crop.scaled(max(2, w // 24), max(2, h // 24), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    mid = small.scaled(max(2, w // 6), max(2, h // 6), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    mid = mid.scaled(max(2, w // 12), max(2, h // 12), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    big = mid.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    big = big.convertToFormat(QImage.Format.Format_RGB32)
    p = QPainter(big)
    p.fillRect(0, 0, w, h, QColor(8, 10, 16, 105))
    p.end()
    return big


# ----------------------------------------------------------------- motion maths
def motion_k(strength: float) -> float:
    return 0.04 + (MAX_ZOOM_K - 0.04) * max(0.0, min(1.0, strength))


def view_window(iw: float, ih: float, W: float, H: float, fx: float, fy: float,
                motion: str, strength: float, p: float) -> tuple[float, float, float, float]:
    """Visible window (cx, cy, vw, vh) in image pixels for 'fill' framing at progress p in [0,1]."""
    p = max(0.0, min(1.0, p))
    s0 = max(W / iw, H / ih)
    base_w, base_h = W / s0, H / s0
    k = motion_k(strength)
    if motion == "zoom_in":
        z = (1 + k) ** p
    elif motion == "zoom_out":
        z = (1 + k) ** (1 - p)
    elif motion in ("pan_left", "pan_right", "pan_up", "pan_down"):
        z = 1 + k
    else:
        z = 1.0
    vw, vh = base_w / z, base_h / z

    def clamp(c, v, total):
        lo, hi = v / 2, total - v / 2
        return total / 2 if lo > hi else min(hi, max(lo, c))

    cx = clamp(fx * iw, vw, iw)
    cy = clamp(fy * ih, vh, ih)
    if motion == "pan_right":
        cx = vw / 2 + (iw - vw) * p
    elif motion == "pan_left":
        cx = iw - vw / 2 - (iw - vw) * p
    elif motion == "pan_down":
        cy = vh / 2 + (ih - vh) * p
    elif motion == "pan_up":
        cy = ih - vh / 2 - (ih - vh) * p
    return cx, cy, vw, vh


def fit_transform(motion: str, strength: float, p: float, W: float, H: float) -> tuple[float, float, float]:
    """(scale, dx, dy) applied to the whole contained picture in 'fit' framing."""
    k = motion_k(strength) * 0.5
    p = max(0.0, min(1.0, p))
    if motion == "zoom_in":
        return (1 + k) ** p, 0.0, 0.0
    if motion == "zoom_out":
        return (1 + k) ** (1 - p), 0.0, 0.0
    shift = k * 0.6
    if motion == "pan_right":
        return 1 + k, (shift / 2 - shift * p) * W, 0.0
    if motion == "pan_left":
        return 1 + k, (-shift / 2 + shift * p) * W, 0.0
    if motion == "pan_down":
        return 1 + k, 0.0, (shift / 2 - shift * p) * H
    if motion == "pan_up":
        return 1 + k, 0.0, (-shift / 2 + shift * p) * H
    return 1.0, 0.0, 0.0


def smoothstep(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


# ----------------------------------------------------------------- compositor
@dataclass
class _TextBlock:
    layout: QTextLayout
    width: float
    height: float
    lines: list[QRectF]


class Compositor:
    def __init__(self, project: Project, timeline: Timeline, width: int, height: int,
                 store: ImageStore | None = None, preview: bool = False, missing_label: str = "",
                 empty_label: str = ""):
        self.project = project
        self.tl = timeline
        self.W = int(width)
        self.H = int(height)
        self.store = store or ImageStore()
        self.preview = preview
        self.missing_label = missing_label
        self.empty_label = empty_label
        self._text_cache: OrderedDict = OrderedDict()
        self._buffer: QImage | None = None
        cs = project.captions
        self.ref = min(self.W, self.H)
        self.caption_font = make_font(CAPTION_FAMILIES[cs.font], round(self.ref * CAPTION_SIZES[cs.size]), QFont.Weight.DemiBold)
        self.vertical = self.H > self.W * 1.2

    # ------------------------------------------------------------- public
    def render_image(self, t: float, reuse: bool = True) -> QImage:
        if not reuse or self._buffer is None:
            img = QImage(self.W, self.H, QImage.Format.Format_RGB32)
            if reuse:
                self._buffer = img
        else:
            img = self._buffer
        p = QPainter(img)
        try:
            self.render(p, t)
        finally:
            p.end()
        return img

    def render(self, p: QPainter, t: float) -> None:
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.TextAntialiasing)
        p.fillRect(QRectF(0, 0, self.W, self.H), QColor(0, 0, 0))
        visible = self.tl.visible_at(t)
        if not visible:
            self._draw_empty(p)
        elif len(visible) == 1:
            self._draw_scene(p, visible[0], t)
        else:
            self._draw_transition(p, visible[0], visible[1], t)
        if self.project.captions.burn:
            self._draw_caption(p, t)
        self._draw_watermark(p)
        k = master_fade(self.project, self.tl, t)
        if k < 1.0:
            p.fillRect(QRectF(0, 0, self.W, self.H), QColor(0, 0, 0, int(round(255 * (1 - k)))))

    # ------------------------------------------------------------- scenes
    def _progress(self, st: SceneTiming, t: float) -> float:
        a, b = st.visible_start, st.visible_end
        return 0.0 if b <= a else (t - a) / (b - a)

    def _draw_transition(self, p: QPainter, a: SceneTiming, b: SceneTiming, t: float):
        d = a.trans_out_dur
        u = 0.0 if d <= 0 else (t - (b.start - d / 2)) / d
        u = max(0.0, min(1.0, u))
        kind = a.trans_out
        if kind == "fade_black":
            if u < 0.5:
                self._draw_scene(p, a, t)
                p.fillRect(QRectF(0, 0, self.W, self.H), QColor(0, 0, 0, int(255 * smoothstep(u * 2))))
            else:
                self._draw_scene(p, b, t)
                p.fillRect(QRectF(0, 0, self.W, self.H), QColor(0, 0, 0, int(255 * smoothstep((1 - u) * 2))))
        elif kind == "slide":
            e = smoothstep(u)
            p.save()
            p.translate(-e * self.W, 0)
            self._draw_scene(p, a, t)
            p.restore()
            p.save()
            p.translate((1 - e) * self.W, 0)
            self._draw_scene(p, b, t)
            p.restore()
        elif kind == "wipe":
            e = smoothstep(u)
            self._draw_scene(p, a, t)
            p.save()
            p.setClipRect(QRectF(0, 0, e * self.W, self.H))
            self._draw_scene(p, b, t)
            p.restore()
        else:  # crossfade
            self._draw_scene(p, a, t)
            p.save()
            p.setOpacity(u)
            self._draw_scene(p, b, t)
            p.restore()

    def _draw_scene(self, p: QPainter, st: SceneTiming, t: float):
        s = st.scene
        prog = self._progress(st, t)
        if s.kind == "title":
            self._draw_title(p, st, t, prog)
            return
        if not s.image:
            self._draw_placeholder(p, self.empty_label)
            return
        if s.fit == "fit":
            self._draw_fit(p, st, prog)
        else:
            self._draw_fill(p, st, prog)

    def _draw_fill(self, p: QPainter, st: SceneTiming, prog: float):
        s = st.scene
        need = 1 + MAX_ZOOM_K + 0.03
        img = self.store.get(s.image.path, self.W * need, self.H * need)
        if img is None:
            self._draw_placeholder(p, self.missing_label + "\n" + s.image.name)
            return
        cx, cy, vw, vh = view_window(img.width(), img.height(), self.W, self.H, s.focus_x, s.focus_y,
                                     st.motion, s.motion_strength, prog)
        p.drawImage(QRectF(0, 0, self.W, self.H), img, QRectF(cx - vw / 2, cy - vh / 2, vw, vh))

    def _draw_fit(self, p: QPainter, st: SceneTiming, prog: float):
        s = st.scene
        bg = self.store.get_blurred(s.image.path, self.W, self.H)
        img = self.store.get(s.image.path, self.W * 1.15, self.H * 1.15)
        if img is None or bg is None:
            self._draw_placeholder(p, self.missing_label + "\n" + s.image.name)
            return
        p.drawImage(QRectF(0, 0, self.W, self.H), bg)
        scale, dx, dy = fit_transform(st.motion, s.motion_strength, prog, self.W, self.H)
        s0 = min(self.W / img.width(), self.H / img.height()) * scale
        w, h = img.width() * s0, img.height() * s0
        rect = QRectF((self.W - w) / 2 + dx, (self.H - h) / 2 + dy, w, h)
        # soft shadow
        p.save()
        p.setPen(Qt.PenStyle.NoPen)
        for i, alpha in enumerate((28, 18, 10)):
            grow = self.ref * 0.006 * (i + 1)
            p.setBrush(QColor(0, 0, 0, alpha))
            p.drawRect(rect.adjusted(-grow, -grow + self.ref * 0.004, grow, grow + self.ref * 0.008))
        p.restore()
        p.drawImage(rect, img)

    def _draw_title(self, p: QPainter, st: SceneTiming, t: float, prog: float):
        s = st.scene
        W, H = self.W, self.H
        drew_bg = False
        if s.title_style == "image" and s.image:
            bg = self.store.get_blurred(s.image.path, W, H)
            if bg is not None:
                z = 1 + 0.06 * prog
                p.save()
                p.translate(W / 2, H / 2)
                p.scale(z, z)
                p.translate(-W / 2, -H / 2)
                p.drawImage(QRectF(0, 0, W, H), bg)
                p.restore()
                p.fillRect(QRectF(0, 0, W, H), QColor(0, 0, 0, 70))
                drew_bg = True
        if not drew_bg:
            c1, c2 = QColor(s.title_bg1), QColor(s.title_bg2)
            if s.title_style == "solid":
                p.fillRect(QRectF(0, 0, W, H), c1)
            else:
                g = QLinearGradient(QPointF(0, 0), QPointF(W, H))
                g.setColorAt(0.0, c1)
                g.setColorAt(1.0, c2)
                p.fillRect(QRectF(0, 0, W, H), QBrush(g))
                # drifting soft light
                r = QRadialGradient(QPointF(W * (0.25 + 0.5 * prog), H * 0.3), max(W, H) * 0.6)
                r.setColorAt(0.0, QColor(255, 255, 255, 46))
                r.setColorAt(1.0, QColor(255, 255, 255, 0))
                p.fillRect(QRectF(0, 0, W, H), QBrush(r))
                # A low-contrast orbital motif frames the typography at the outer edge.
                p.save()
                p.setBrush(Qt.BrushStyle.NoBrush)
                center = QPointF(W * 1.03, H * (0.08 + 0.035 * prog))
                for radius in (0.28, 0.33, 0.46, 0.64):
                    pen = QPen(QColor(255, 255, 255, 46))
                    pen.setWidthF(max(0.7, self.ref * 0.0015))
                    p.setPen(pen)
                    p.drawEllipse(center, self.ref * radius, self.ref * radius)
                p.restore()
        appear = smoothstep((t - st.start) / 0.7) if t >= st.start else 0.0
        if st.index == 0 and t < st.start + 0.01:
            appear = 0.0
        fg = QColor(s.title_fg)
        maxw = W * 0.82
        blocks = self.title_blocks(s)
        if not blocks:
            return
        gap = self.ref * 0.03
        total_h = sum(b.height for b, _ in blocks) + gap * (len(blocks) - 1)
        y = (H - total_h) / 2 + (1 - appear) * H * 0.03
        p.save()
        p.setOpacity(p.opacity() * appear)
        for block, alpha in blocks:
            x = (W - maxw) / 2
            # gentle shadow for legibility on any background
            sc = QColor(0, 0, 0, 90)
            p.setPen(sc)
            block.layout.draw(p, QPointF(x, y + self.ref * 0.004))
            c = QColor(fg)
            c.setAlphaF(alpha)
            p.setPen(c)
            block.layout.draw(p, QPointF(x, y))
            y += block.height + gap
        p.restore()

    def title_blocks(self, s):
        maxw = self.W * 0.82
        blocks = []
        if s.title_text.strip():
            size = self.ref * 0.085
            block = self._layout(s.title_text.strip(), make_font(["Inter", "Noto Sans Arabic"], round(size), QFont.Weight.Bold), maxw)
            while len(block.lines) > 3 and size > self.ref * 0.045:
                size *= 0.88
                block = self._layout(s.title_text.strip(), make_font(["Inter", "Noto Sans Arabic"], round(size), QFont.Weight.Bold), maxw)
            blocks.append((block, 1.0))
        if s.title_subtitle.strip():
            blocks.append((self._layout(s.title_subtitle.strip(), make_font(["Inter", "Noto Sans Arabic"], round(self.ref * 0.04), QFont.Weight.Medium), maxw), 0.82))
        return blocks

    def title_fits(self, scene):
        blocks = self.title_blocks(scene)
        height = sum(block.height for block, _ in blocks)
        height += self.ref * 0.03 * max(0, len(blocks) - 1)
        return height <= self.H * 0.88

    def _draw_placeholder(self, p: QPainter, label: str):
        W, H = self.W, self.H
        g = QLinearGradient(QPointF(0, 0), QPointF(W, H))
        g.setColorAt(0, QColor("#1B1E2B"))
        g.setColorAt(1, QColor("#232741"))
        p.fillRect(QRectF(0, 0, W, H), QBrush(g))
        pen = QPen(QColor(255, 255, 255, 26))
        pen.setWidthF(max(1.0, self.ref * 0.002))
        p.setPen(pen)
        step = self.ref * 0.06
        x = -H
        while x < W:
            p.drawLine(QPointF(x, H), QPointF(x + H, 0))
            x += step
        if label:
            block = self._layout(label, make_font(["Inter", "Noto Sans Arabic"], round(self.ref * 0.035), QFont.Weight.Medium), W * 0.8)
            p.setPen(QColor(255, 255, 255, 170))
            block.layout.draw(p, QPointF(W * 0.1, (H - block.height) / 2))

    def _draw_empty(self, p: QPainter):
        p.fillRect(QRectF(0, 0, self.W, self.H), QColor("#11131B"))

    # ------------------------------------------------------------- text
    def _layout(self, text: str, font: QFont, maxw: float) -> _TextBlock:
        key = (text, font.key(), round(maxw))
        cached = self._text_cache.get(key)
        if cached is not None:
            self._text_cache.move_to_end(key)
            return cached
        layout = QTextLayout(text.replace("\n", "\u2028"), font)
        opt = QTextOption(Qt.AlignmentFlag.AlignHCenter)
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        opt.setTextDirection(Qt.LayoutDirection.RightToLeft if is_rtl(text) else Qt.LayoutDirection.LeftToRight)
        layout.setTextOption(opt)
        layout.setCacheEnabled(True)
        layout.beginLayout()
        y = 0.0
        rects: list[QRectF] = []
        leading = font.pixelSize() * 0.12
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(maxw)
            line.setPosition(QPointF(0, y))
            rects.append(line.naturalTextRect())
            y += line.height() + leading
        layout.endLayout()
        width = max((r.width() for r in rects), default=0.0)
        block = _TextBlock(layout, width, max(0.0, y - leading), rects)
        self._text_cache[key] = block
        while len(self._text_cache) > 64:
            self._text_cache.popitem(last=False)
        return block

    def caption_rect_y(self, height: float) -> float:
        pos = self.project.captions.position
        H = self.H
        if pos == "top":
            return H * (0.11 if self.vertical else 0.07)
        if pos == "middle":
            return (H - height) / 2
        return H - H * (0.17 if self.vertical else 0.085) - height

    def _draw_caption(self, p: QPainter, t: float):
        cue = self.tl.cue_at(t)
        if cue is None:
            return
        idx = self.tl.cues.index(cue) if len(self.tl.cues) < 400 else None
        alpha = 1.0
        fade = 0.12
        prev_end = self.tl.cues[idx - 1].end if idx not in (None, 0) else -1.0
        next_start = self.tl.cues[idx + 1].start if idx is not None and idx + 1 < len(self.tl.cues) else 1e9
        if cue.start - prev_end > 0.05:
            alpha = min(alpha, (t - cue.start) / fade)
        if next_start - cue.end > 0.05:
            alpha = min(alpha, (cue.end - t) / fade)
        alpha = max(0.0, min(1.0, alpha))
        if alpha <= 0:
            return
        cs = self.project.captions
        maxw = self.W * (0.88 if self.vertical else 0.84)
        block = self._layout(cue.text, self.caption_font, maxw)
        x = (self.W - maxw) / 2
        y = self.caption_rect_y(block.height)
        px = self.caption_font.pixelSize()
        p.save()
        p.setOpacity(p.opacity() * alpha)
        if cs.style == "box":
            box = QColor(cs.box_color)
            box.setAlphaF(cs.box_opacity)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(box)
            padx, pady = px * 0.45, px * 0.14
            for r in block.lines:
                rr = QRectF(x + r.x() - padx, y + r.y() - pady, r.width() + 2 * padx, r.height() + 2 * pady)
                p.drawRoundedRect(rr, px * 0.22, px * 0.22)
        elif cs.style == "outline":
            p.setPen(QColor(0, 0, 0, 235))
            rad = max(1.0, px * 0.07)
            for i in range(12):
                a = 2 * math.pi * i / 12
                block.layout.draw(p, QPointF(x + math.cos(a) * rad, y + math.sin(a) * rad))
        else:  # shadow
            p.setPen(QColor(0, 0, 0, 170))
            off = max(1.0, px * 0.06)
            block.layout.draw(p, QPointF(x + off * 0.5, y + off))
        p.setPen(QColor(cs.color))
        block.layout.draw(p, QPointF(x, y))
        p.restore()

    def _draw_watermark(self, p: QPainter):
        wm = self.project.watermark
        if not wm.media:
            return
        target_w = self.W * wm.size
        img = self.store.get(wm.media.path, target_w, 1)
        if img is None:
            return
        scale = min(target_w / img.width(), self.H * 0.84 / img.height())
        w, h = img.width() * scale, img.height() * scale
        m = self.ref * 0.04
        pos = wm.position
        x = m if pos.endswith("left") else self.W - m - w
        y = m if pos.startswith("top") else self.H - m - h
        if self.vertical and pos.startswith("top"):
            y = self.H * 0.06
        p.save()
        p.setOpacity(p.opacity() * wm.opacity)
        p.drawImage(QRectF(x, y, w, h), img)
        p.restore()
