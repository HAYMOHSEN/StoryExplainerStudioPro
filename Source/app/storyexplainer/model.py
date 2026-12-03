"""Project data model, validation and (de)serialisation.

Everything that comes from disk passes through ``Project.from_dict`` which clamps
numbers, rejects wrong types and ignores unknown keys, so a damaged or hostile
project file can never put the app into an invalid state.
"""
from __future__ import annotations

import copy
import math
import os
import uuid
from dataclasses import dataclass, field, fields
from typing import Any

PROJECT_FORMAT = "StoryExplainerProject"
PROJECT_VERSION = 1
PROJECT_EXT = ".storyproj"
LEGACY_EXT = ".storyproj.json"

MAX_SCENES = 2000
MAX_TEXT = 20000
MAX_SHORT_TEXT = 300

# canvas id -> (width, height) used for preview and as the main export format
CANVASES: dict[str, tuple[int, int]] = {
    "landscape": (1920, 1080),
    "vertical": (1080, 1920),
    "square": (1080, 1080),
    "portrait": (1080, 1350),
}

# export preset id -> (canvas id, width, height)
EXPORT_PRESETS: dict[str, tuple[str, int, int]] = {
    "landscape_1080": ("landscape", 1920, 1080),
    "landscape_720": ("landscape", 1280, 720),
    "landscape_2160": ("landscape", 3840, 2160),
    "vertical_1080": ("vertical", 1080, 1920),
    "square_1080": ("square", 1080, 1080),
    "portrait_1080": ("portrait", 1080, 1350),
}
DEFAULT_PRESET_FOR_CANVAS = {
    "landscape": "landscape_1080",
    "vertical": "vertical_1080",
    "square": "square_1080",
    "portrait": "portrait_1080",
}

FPS_CHOICES = (24, 25, 30, 50, 60)
MOTIONS = ("auto", "zoom_in", "zoom_out", "pan_right", "pan_left", "pan_up", "pan_down", "none")
AUTO_MOTION_CYCLE = ("zoom_in", "pan_right", "zoom_out", "pan_left", "zoom_in", "pan_up", "zoom_out", "pan_down")
TRANSITIONS = ("crossfade", "fade_black", "slide", "wipe", "cut")
FITS = ("fill", "fit")
SCENE_KINDS = ("image", "title")
TITLE_STYLES = ("gradient", "solid", "image")
CAPTION_FONTS = ("sans", "rounded", "classic")
CAPTION_SIZES = {"s": 0.040, "m": 0.048, "l": 0.058, "xl": 0.070}
CAPTION_POSITIONS = ("bottom", "middle", "top")
CAPTION_STYLES = ("box", "outline", "shadow")
WATERMARK_POSITIONS = ("top_left", "top_right", "bottom_left", "bottom_right")
QUALITIES = ("standard", "high", "maximum")
DUCK_LEVELS = {"light": 5.0, "medium": 9.0, "strong": 14.0}
LOUDNESS_TARGETS = (-16.0, -14.0, -19.0)

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".heic", ".heif", ".avif", ".jxl")
AUDIO_EXTS = (".wav", ".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".flac", ".wma", ".webm", ".mp4", ".mov", ".mkv")


# ----------------------------------------------------------------- helpers
def _num(value: Any, default: float, lo: float, hi: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if math.isnan(v) or math.isinf(v):
        return default
    return min(hi, max(lo, v))


def _int(value: Any, default: int, lo: int, hi: int) -> int:
    return int(round(_num(value, default, lo, hi)))


def _choice(value: Any, choices, default):
    return value if isinstance(value, str) and value in choices else default


def _text(value: Any, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str):
        return ""
    # strip control characters except newline and tab
    cleaned = "".join(ch for ch in value if ch in "\n\t" or ord(ch) >= 32)
    return cleaned[:limit]


def _bool(value: Any, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _color(value: Any, default: str) -> str:
    if isinstance(value, str) and len(value) == 7 and value.startswith("#"):
        try:
            int(value[1:], 16)
            return value.upper()
        except ValueError:
            pass
    return default


def new_id() -> str:
    return uuid.uuid4().hex[:12]


# ----------------------------------------------------------------- media
@dataclass
class MediaRef:
    path: str
    size: int = 0
    mtime: float = 0.0
    duration: float = 0.0          # audio only, seconds (decoded length)
    loudness: float | None = None  # audio only, integrated LUFS
    width: int = 0                 # images only
    height: int = 0

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    def exists(self) -> bool:
        try:
            return os.path.isfile(self.path)
        except (OSError, ValueError):
            return False

    def changed_on_disk(self) -> bool:
        """True if the file is no longer the one that was measured."""
        try:
            st = os.stat(self.path)
        except (OSError, ValueError):
            return True
        return st.st_size != self.size or abs(st.st_mtime - self.mtime) > 1.0

    def to_dict(self, base_dir: str | None = None) -> dict:
        d = {
            "path": self.path,
            "size": self.size,
            "mtime": self.mtime,
            "duration": round(self.duration, 4),
            "loudness": None if self.loudness is None else round(self.loudness, 2),
            "width": self.width,
            "height": self.height,
        }
        if base_dir:
            try:
                d["rel"] = os.path.relpath(self.path, base_dir)
            except ValueError:  # different drive on Windows
                pass
        return d

    @classmethod
    def from_dict(cls, d: Any, base_dir: str | None = None) -> "MediaRef | None":
        if not isinstance(d, dict):
            return None
        path = _text(d.get("path"), 4096)
        rel = _text(d.get("rel"), 4096)
        if base_dir and rel:
            candidate = os.path.normpath(os.path.join(base_dir, rel))
            if os.path.isfile(candidate):
                path = candidate
        if not path:
            return None
        loud = d.get("loudness")
        loudness = None if loud is None else _num(loud, -23.0, -70.0, 10.0)
        return cls(
            path=os.path.normpath(path),
            size=_int(d.get("size"), 0, 0, 2**62),
            mtime=_num(d.get("mtime"), 0.0, 0.0, 1e11),
            duration=_num(d.get("duration"), 0.0, 0.0, 6 * 3600),
            loudness=loudness,
            width=_int(d.get("width"), 0, 0, 100000),
            height=_int(d.get("height"), 0, 0, 100000),
        )


# ----------------------------------------------------------------- scene
@dataclass
class Scene:
    id: str = field(default_factory=new_id)
    kind: str = "image"
    image: MediaRef | None = None
    fit: str = "fill"
    focus_x: float = 0.5
    focus_y: float = 0.5
    motion: str = "auto"
    motion_strength: float = 0.5
    narration: MediaRef | None = None
    narration_gain_db: float = 0.0
    narration_delay: float = 0.15
    caption: str = ""
    duration_mode: str = "auto"
    duration: float = 5.0
    hold: float = 0.5
    transition: str = "crossfade"
    transition_duration: float = 0.6
    chapter: str = ""
    title_text: str = ""
    title_subtitle: str = ""
    title_style: str = "gradient"
    title_bg1: str = "#241A5C"
    title_bg2: str = "#7C6CFF"
    title_fg: str = "#FFFFFF"

    def to_dict(self, base_dir: str | None = None) -> dict:
        d = {f.name: getattr(self, f.name) for f in fields(self)}
        d["image"] = self.image.to_dict(base_dir) if self.image else None
        d["narration"] = self.narration.to_dict(base_dir) if self.narration else None
        return d

    @classmethod
    def from_dict(cls, d: Any, base_dir: str | None = None) -> "Scene":
        if not isinstance(d, dict):
            d = {}
        s = cls()
        sid = d.get("id")
        if isinstance(sid, str) and 1 <= len(sid) <= 64 and sid.isalnum():
            s.id = sid
        s.kind = _choice(d.get("kind"), SCENE_KINDS, "image")
        s.image = MediaRef.from_dict(d.get("image"), base_dir)
        s.fit = _choice(d.get("fit"), FITS, "fill")
        s.focus_x = _num(d.get("focus_x"), 0.5, 0.0, 1.0)
        s.focus_y = _num(d.get("focus_y"), 0.5, 0.0, 1.0)
        s.motion = _choice(d.get("motion"), MOTIONS, "auto")
        s.motion_strength = _num(d.get("motion_strength"), 0.5, 0.0, 1.0)
        s.narration = MediaRef.from_dict(d.get("narration"), base_dir)
        s.narration_gain_db = _num(d.get("narration_gain_db"), 0.0, -24.0, 24.0)
        s.narration_delay = _num(d.get("narration_delay"), 0.15, 0.0, 10.0)
        s.caption = _text(d.get("caption"))
        s.duration_mode = _choice(d.get("duration_mode"), ("auto", "fixed"), "auto")
        s.duration = _num(d.get("duration"), 5.0, 0.5, 3600.0)
        s.hold = _num(d.get("hold"), 0.5, 0.0, 30.0)
        s.transition = _choice(d.get("transition"), TRANSITIONS, "crossfade")
        s.transition_duration = _num(d.get("transition_duration"), 0.6, 0.1, 3.0)
        s.chapter = _text(d.get("chapter"), MAX_SHORT_TEXT).replace("\n", " ")
        s.title_text = _text(d.get("title_text"), 500)
        s.title_subtitle = _text(d.get("title_subtitle"), 1000)
        s.title_style = _choice(d.get("title_style"), TITLE_STYLES, "gradient")
        s.title_bg1 = _color(d.get("title_bg1"), "#241A5C")
        s.title_bg2 = _color(d.get("title_bg2"), "#7C6CFF")
        s.title_fg = _color(d.get("title_fg"), "#FFFFFF")
        return s

    def clone(self) -> "Scene":
        c = copy.deepcopy(self)
        c.id = new_id()
        return c

    def display_title(self, max_len: int = 60) -> str:
        for candidate in (self.chapter, self.title_text if self.kind == "title" else "", self.caption):
            text = " ".join(candidate.split())
            if text:
                return text if len(text) <= max_len else text[: max_len - 1].rstrip() + "…"
        if self.image:
            return self.image.name
        return ""


# ----------------------------------------------------------------- project parts
@dataclass
class MusicSettings:
    media: MediaRef | None = None
    volume_db: float = -9.0      # level of music when nobody speaks, relative to the narration target
    duck: bool = True
    duck_level: str = "medium"
    fade_in: float = 1.5
    fade_out: float = 2.5

    def to_dict(self, base_dir=None) -> dict:
        return {
            "media": self.media.to_dict(base_dir) if self.media else None,
            "volume_db": self.volume_db,
            "duck": self.duck,
            "duck_level": self.duck_level,
            "fade_in": self.fade_in,
            "fade_out": self.fade_out,
        }

    @classmethod
    def from_dict(cls, d: Any, base_dir=None) -> "MusicSettings":
        if not isinstance(d, dict):
            d = {}
        return cls(
            media=MediaRef.from_dict(d.get("media"), base_dir),
            volume_db=_num(d.get("volume_db"), -9.0, -40.0, 6.0),
            duck=_bool(d.get("duck"), True),
            duck_level=_choice(d.get("duck_level"), tuple(DUCK_LEVELS), "medium"),
            fade_in=_num(d.get("fade_in"), 1.5, 0.0, 15.0),
            fade_out=_num(d.get("fade_out"), 2.5, 0.0, 15.0),
        )


@dataclass
class CaptionStyle:
    burn: bool = True
    font: str = "sans"
    size: str = "m"
    position: str = "bottom"
    style: str = "box"
    color: str = "#FFFFFF"
    box_color: str = "#0B0D14"
    box_opacity: float = 0.62
    max_chars: int = 42

    def to_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, d: Any) -> "CaptionStyle":
        if not isinstance(d, dict):
            d = {}
        return cls(
            burn=_bool(d.get("burn"), True),
            font=_choice(d.get("font"), CAPTION_FONTS, "sans"),
            size=_choice(d.get("size"), tuple(CAPTION_SIZES), "m"),
            position=_choice(d.get("position"), CAPTION_POSITIONS, "bottom"),
            style=_choice(d.get("style"), CAPTION_STYLES, "box"),
            color=_color(d.get("color"), "#FFFFFF"),
            box_color=_color(d.get("box_color"), "#0B0D14"),
            box_opacity=_num(d.get("box_opacity"), 0.62, 0.0, 1.0),
            max_chars=_int(d.get("max_chars"), 42, 16, 80),
        )


@dataclass
class Watermark:
    media: MediaRef | None = None
    position: str = "top_right"
    size: float = 0.12
    opacity: float = 0.85

    def to_dict(self, base_dir=None) -> dict:
        return {
            "media": self.media.to_dict(base_dir) if self.media else None,
            "position": self.position,
            "size": self.size,
            "opacity": self.opacity,
        }

    @classmethod
    def from_dict(cls, d: Any, base_dir=None) -> "Watermark":
        if not isinstance(d, dict):
            d = {}
        return cls(
            media=MediaRef.from_dict(d.get("media"), base_dir),
            position=_choice(d.get("position"), WATERMARK_POSITIONS, "top_right"),
            size=_num(d.get("size"), 0.12, 0.03, 0.4),
            opacity=_num(d.get("opacity"), 0.85, 0.05, 1.0),
        )


@dataclass
class ExportSettings:
    presets: list[str] = field(default_factory=lambda: ["landscape_1080"])
    quality: str = "high"
    srt: bool = True
    vtt: bool = False
    chapters_file: bool = True
    embed_subtitles: bool = False
    folder: str = ""
    basename: str = ""

    def to_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @classmethod
    def from_dict(cls, d: Any) -> "ExportSettings":
        if not isinstance(d, dict):
            d = {}
        presets = d.get("presets")
        if not isinstance(presets, list):
            presets = []
        presets = [p for p in presets if isinstance(p, str) and p in EXPORT_PRESETS]
        seen = []
        for p in presets:
            if p not in seen:
                seen.append(p)
        return cls(
            presets=seen or ["landscape_1080"],
            quality=_choice(d.get("quality"), QUALITIES, "high"),
            srt=_bool(d.get("srt"), True),
            vtt=_bool(d.get("vtt"), False),
            chapters_file=_bool(d.get("chapters_file"), True),
            embed_subtitles=_bool(d.get("embed_subtitles"), False),
            folder=_text(d.get("folder"), 4096),
            basename=_text(d.get("basename"), 200).replace("\n", " "),
        )


@dataclass
class Project:
    id: str = field(default_factory=new_id)
    title: str = ""
    canvas: str = "landscape"
    fps: int = 30
    scenes: list[Scene] = field(default_factory=list)
    music: MusicSettings = field(default_factory=MusicSettings)
    captions: CaptionStyle = field(default_factory=CaptionStyle)
    normalize: bool = True
    target_lufs: float = -16.0
    watermark: Watermark = field(default_factory=Watermark)
    fade_in_start: bool = True
    fade_out_end: bool = True
    default_motion: str = "auto"
    default_transition: str = "crossfade"
    default_hold: float = 0.5
    export: ExportSettings = field(default_factory=ExportSettings)

    # ------------------------------------------------------------- serialise
    def to_dict(self, base_dir: str | None = None) -> dict:
        return {
            "format": PROJECT_FORMAT,
            "version": PROJECT_VERSION,
            "id": self.id,
            "title": self.title,
            "canvas": self.canvas,
            "fps": self.fps,
            "scenes": [s.to_dict(base_dir) for s in self.scenes],
            "music": self.music.to_dict(base_dir),
            "captions": self.captions.to_dict(),
            "normalize": self.normalize,
            "target_lufs": self.target_lufs,
            "watermark": self.watermark.to_dict(base_dir),
            "fade_in_start": self.fade_in_start,
            "fade_out_end": self.fade_out_end,
            "default_motion": self.default_motion,
            "default_transition": self.default_transition,
            "default_hold": self.default_hold,
            "export": self.export.to_dict(),
        }

    @classmethod
    def from_dict(cls, d: Any, base_dir: str | None = None) -> "Project":
        if not isinstance(d, dict):
            raise ProjectFormatError("not_a_project")
        if d.get("format") != PROJECT_FORMAT:
            if is_legacy_project(d):
                return import_legacy_project(d, base_dir)
            raise ProjectFormatError("not_a_project")
        version = d.get("version")
        if not isinstance(version, int) or version < 1:
            raise ProjectFormatError("not_a_project")
        if version > PROJECT_VERSION:
            raise ProjectFormatError("newer_version")
        p = cls()
        pid = d.get("id")
        if isinstance(pid, str) and 1 <= len(pid) <= 64 and pid.isalnum():
            p.id = pid
        p.title = _text(d.get("title"), MAX_SHORT_TEXT).replace("\n", " ")
        p.canvas = _choice(d.get("canvas"), tuple(CANVASES), "landscape")
        fps = _int(d.get("fps"), 30, 1, 120)
        p.fps = fps if fps in FPS_CHOICES else 30
        raw_scenes = d.get("scenes")
        if not isinstance(raw_scenes, list):
            raw_scenes = []
        scenes = [Scene.from_dict(x, base_dir) for x in raw_scenes[:MAX_SCENES]]
        # ids must be unique
        seen: set[str] = set()
        for s in scenes:
            if s.id in seen:
                s.id = new_id()
            seen.add(s.id)
        p.scenes = scenes
        p.music = MusicSettings.from_dict(d.get("music"), base_dir)
        p.captions = CaptionStyle.from_dict(d.get("captions"))
        p.normalize = _bool(d.get("normalize"), True)
        target = _num(d.get("target_lufs"), -16.0, -30.0, -10.0)
        p.target_lufs = min(LOUDNESS_TARGETS, key=lambda t: abs(t - target))
        p.watermark = Watermark.from_dict(d.get("watermark"), base_dir)
        p.fade_in_start = _bool(d.get("fade_in_start"), True)
        p.fade_out_end = _bool(d.get("fade_out_end"), True)
        p.default_motion = _choice(d.get("default_motion"), MOTIONS, "auto")
        p.default_transition = _choice(d.get("default_transition"), TRANSITIONS, "crossfade")
        p.default_hold = _num(d.get("default_hold"), 0.5, 0.0, 10.0)
        p.export = ExportSettings.from_dict(d.get("export"))
        return p

    def clone(self) -> "Project":
        return copy.deepcopy(self)

    # ------------------------------------------------------------- queries
    def scene_index(self, scene_id: str) -> int:
        for i, s in enumerate(self.scenes):
            if s.id == scene_id:
                return i
        return -1

    def scene_by_id(self, scene_id: str) -> Scene | None:
        i = self.scene_index(scene_id)
        return self.scenes[i] if i >= 0 else None

    def canvas_size(self) -> tuple[int, int]:
        return CANVASES[self.canvas]

    def media_refs(self) -> list[tuple[str, MediaRef]]:
        """Every media file the project uses, with a role label."""
        out: list[tuple[str, MediaRef]] = []
        for i, s in enumerate(self.scenes):
            if s.image:
                out.append((f"scene{i + 1}.image", s.image))
            if s.narration:
                out.append((f"scene{i + 1}.narration", s.narration))
        if self.music.media:
            out.append(("music", self.music.media))
        if self.watermark.media:
            out.append(("watermark", self.watermark.media))
        return out

    def missing_media(self) -> list[MediaRef]:
        return [m for _, m in self.media_refs() if not m.exists()]

    def new_scene(self) -> Scene:
        s = Scene()
        s.motion = self.default_motion
        s.transition = self.default_transition
        s.hold = self.default_hold
        return s


class ProjectFormatError(Exception):
    """Raised for files that are not projects or are from a newer version."""


# ----------------------------------------------------------------- legacy import
def is_legacy_project(d: dict) -> bool:
    """The prototype saved {resolution, zoom_speed, pause_after, bg_music, bgm_volume, scenes:[{image,audio,subtitle}]}."""
    return isinstance(d, dict) and isinstance(d.get("scenes"), list) and "format" not in d and (
        "resolution" in d or "pause_after" in d or "bg_music" in d
        or any(isinstance(s, dict) and ("subtitle" in s or "audio" in s) for s in d["scenes"])
    )


def import_legacy_project(d: dict, base_dir: str | None = None) -> Project:
    p = Project()
    res = d.get("resolution")
    p.canvas = "vertical" if res == "1080x1920" else "landscape"
    p.export.presets = [DEFAULT_PRESET_FOR_CANVAS[p.canvas]]
    pause = _num(d.get("pause_after"), 0.35, 0.0, 3.0)
    p.default_hold = pause
    zoom = _num(d.get("zoom_speed"), 0.0008, 0.0, 0.005)
    strength = min(1.0, zoom / 0.0016)

    def ref(path_value: Any) -> MediaRef | None:
        path = _text(path_value, 4096).strip()
        if not path:
            return None
        if base_dir and not os.path.isabs(path):
            path = os.path.join(base_dir, path)
        return MediaRef(path=os.path.normpath(path))

    for raw in d.get("scenes", [])[:MAX_SCENES]:
        if not isinstance(raw, dict):
            continue
        s = p.new_scene()
        s.image = ref(raw.get("image"))
        s.narration = ref(raw.get("audio"))
        s.caption = _text(raw.get("subtitle"))
        s.hold = pause
        s.motion = "zoom_in" if zoom > 0 else "none"
        s.motion_strength = strength
        if not (s.image or s.narration or s.caption):
            continue
        p.scenes.append(s)
    bgm = ref(d.get("bg_music"))
    if bgm:
        p.music.media = bgm
        vol = _num(d.get("bgm_volume"), 0.12, 0.0, 1.0)
        p.music.volume_db = max(-40.0, 20 * math.log10(vol)) if vol > 0 else -40.0
        p.music.duck = False
    return p
