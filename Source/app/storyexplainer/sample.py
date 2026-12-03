"""The built-in sample story: six original illustrations, captions in English or Arabic, calm music."""
from __future__ import annotations

import os
import shutil

from .model import MediaRef, Project
from .paths import resource_dir
from .project_io import save_project

TEXT = {
    "en": {
        "folder": "Sample - How sunlight powers your home",
        "intro": "Introduction",
        "title": "How sunlight powers your home",
        "subtitle": "A one-minute explainer made with StoryExplainer Studio",
        "scenes": [
            ("sun.jpg", "", "Every hour, the Sun sends Earth more energy than all of humanity uses in a year."),
            ("panels.jpg", "How it works", "Solar panels on the roof catch part of that light."),
            ("cell.jpg", "", "Inside each cell, light frees electrons in the silicon.\n\nThey flow out as a direct current."),
            ("inverter.jpg", "In your home", "An inverter turns it into the alternating current your lights and appliances use."),
            ("battery.jpg", "", "A battery stores what is left over, so the evening runs on sunshine too."),
        ],
        "end": "Clean energy, from sunrise to bedtime.",
    },
    "ar": {
        "folder": "مثال - كيف تشغل الشمس بيتك",
        "intro": "مقدمة",
        "title": "كيف تشغّل أشعة الشمس بيتك",
        "subtitle": "شرح في دقيقة واحدة صنع باستوديو القصص والشروحات",
        "scenes": [
            ("sun.jpg", "", "في كل ساعة ترسل الشمس إلى الأرض طاقة تفوق ما تستهلكه البشرية كلها في عام كامل."),
            ("panels.jpg", "كيف تعمل", "تلتقط الألواح الشمسية على السطح جزءا من هذا الضوء."),
            ("cell.jpg", "", "داخل كل خلية يحرر الضوء الإلكترونات في السيليكون.\n\nفتتدفق منها تيارا مستمرا."),
            ("inverter.jpg", "في بيتك", "يحول العاكس هذا التيار إلى تيار متردد تستخدمه مصابيحك وأجهزتك."),
            ("battery.jpg", "", "وتخزن البطارية الفائض، فتعمل أمسيتك بطاقة الشمس أيضا."),
        ],
        "end": "طاقة نظيفة، من الشروق حتى موعد النوم.",
    },
}


def create_sample(projects_dir: str, lang: str = "en") -> str:
    """Copy the sample media into the user's projects folder and write a ready project. Returns its path."""
    t = TEXT["ar" if lang == "ar" else "en"]
    src = resource_dir() / "sample"
    folder = os.path.join(projects_dir, t["folder"])
    os.makedirs(projects_dir, exist_ok=True)
    number = 1
    while True:
        try:
            os.mkdir(folder)
            break
        except FileExistsError:
            number += 1
            folder = os.path.join(projects_dir, f"{t['folder']} ({number})")
    media = os.path.join(folder, "media")
    os.makedirs(media, exist_ok=True)
    for name in [s[0] for s in t["scenes"]] + ["music-calm.m4a"]:
        dst = os.path.join(media, name)
        if not os.path.isfile(dst) or os.path.getsize(dst) != os.path.getsize(src / name):
            shutil.copy2(src / name, dst)
    p = Project(title=t["title"])
    first = p.new_scene()
    first.kind = "title"
    first.title_text = t["title"]
    first.title_subtitle = t["subtitle"]
    first.transition = "fade_black"
    first.chapter = t["intro"]
    p.scenes.append(first)
    for i, (img, chapter, caption) in enumerate(t["scenes"]):
        s = p.new_scene()
        s.image = MediaRef(os.path.join(media, img))
        s.caption = caption
        s.chapter = chapter
        s.motion_strength = 0.55
        if img == "cell.jpg":
            s.transition = "wipe"
        p.scenes.append(s)
    end = p.new_scene()
    end.kind = "title"
    end.title_text = t["end"]
    end.title_bg1, end.title_bg2 = "#0F2B2A", "#1FA88E"
    p.scenes.append(end)
    p.music.media = MediaRef(os.path.join(media, "music-calm.m4a"))
    p.music.volume_db = -6.0
    path = os.path.join(folder, t["folder"] + ".storyproj")
    save_project(p, path, make_backup=False)
    return path
