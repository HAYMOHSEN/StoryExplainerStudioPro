"""Writes the Store listing (English and Arabic) as one plain-text file per Partner Center field,
plus editable Markdown documents with everything in one place.

Usage: python scripts/make_listing.py <StoreListing dir>
Rules followed (from this account's certification history):
  * no other company's brand or product names anywhere in the listing;
  * the Description is prose only; features go in the Product features field;
  * every claim is true of version 1.0.0 (see Documentation/QA_REPORT.md).
"""
from __future__ import annotations

import sys
from pathlib import Path

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("StoreListing")

L = {
    "en": {
        "product-name": "StoryExplainer Studio Pro",
        "product-name-long": "StoryExplainer Studio Pro – Narrated Video Maker",
        "short-title": "StoryExplainer Studio Pro",
        "sort-title": "StoryExplainer Studio Pro",
        "voice-title": "Story Explainer Studio",
        "short-description": (
            "Turn pictures, narration and captions into finished story and explainer videos. Record your voice scene by scene, "
            "then export landscape, vertical and square versions with captions and chapters in one go. Offline, no account."),
        "description": """StoryExplainer Studio Pro turns your pictures, your voice and your words into finished story and explainer videos. You build the video scene by scene: each scene has a picture, a narration and a caption, and the app takes care of the timing, gentle camera movement, transitions, music and subtitles.

Start the way that suits you. Drop a folder of pictures and narration files and the app creates one scene per picture, pairing each picture with the recording that has the same name or number. Or paste your script: every paragraph becomes a scene, and its text becomes both the on-screen caption and your teleprompter when you record. A built-in sample story lets you try everything in a minute.

Record the narration for each scene inside the app while you read your text on screen, with a level meter, an optional countdown and instant playback. Every narration clip is measured and brought to the same loudness, so recordings made on different days sound consistent, and the background music lowers itself whenever someone speaks.

One project serves every screen. Export landscape for presentations and video sites, vertical for short-video apps, and square or 4:5 for social feeds, all in one go. Click the most important part of each picture once, and every format keeps it in view and zooms towards it. What you see in the live preview is exactly what you get, because the preview and the export use the same drawing engine.

Captions are drawn into the picture with correct Arabic shaping and right-to-left order, in a choice of fonts and styles. They can also be saved as subtitle files or added as a subtitle track that viewers switch on and off. Give scenes a chapter title and the app writes chapter marks into the video and a timestamp list ready for your video description.

Your work is protected. Saving keeps automatic backups, a recovery copy is kept while you work, moved or renamed files can be found again with one search, and all media can be copied into the project folder so the whole project can be moved or shared. Exports are written to a temporary file and only appear when they are complete and checked, so a cancelled export never leaves a broken video behind.

StoryExplainer Studio Pro works entirely offline, with no account, no advertising and no tracking. Your pictures and recordings never leave your computer. The interface is available in English and Arabic, with light and dark themes.""",
        "product-features": [
            "Scene-by-scene storyboard: a picture, a narration and a caption for every scene",
            "Create scenes from pictures, paired with narration files by name or number, or from a pasted script",
            "Record narration for each scene while reading your text on screen, with level meter and countdown",
            "Even narration loudness and automatic lowering of the music while someone speaks",
            "Smooth zoom and pan with a focus point you set once per picture",
            "Export landscape, vertical, square and 4:5 versions in one go",
            "Captions drawn into the video, with correct Arabic shaping and right-to-left order",
            "Subtitle files (SRT and WebVTT) and a subtitle track viewers can switch on and off",
            "Chapter marks in the video and a chapter list for video descriptions",
            "Title cards with gradient, solid color or soft picture backgrounds",
            "Crossfade, fade through black, slide, wipe and cut transitions",
            "Logo or watermark in any corner, with adjustable size and opacity",
            "Live preview that matches the exported video frame for frame",
            "Save any frame as a picture for thumbnails",
            "Undo and redo for every change, with automatic recovery after an unexpected close",
            "Find moved or renamed files, and copy all media into the project folder",
            "English and Arabic interface, light and dark themes",
            "Works offline: no account, no advertising, no tracking",
        ],
        "search-terms": ["explainer video maker", "narrated slideshow", "video captions", "subtitle maker",
                         "voice over video", "vertical video", "storyboard"],
        "whats-new": "",
        "system-requirements": "Windows 10 version 1809 or later, or Windows 11 (64-bit). 4 GB of memory; 8 GB recommended for 4K export. "
                               "A microphone is only needed to record narration in the app.",
        "copyright": "Copyright © 2026 Jotech",
        "developed-by": "Jotech",
        "screenshot-captions": [
            "Build your video scene by scene: picture, narration and caption",
            "Check the vertical version before you export: every picture is reframed around its focus point",
            "Music lowers itself under the narration; choose how captions look",
            "Export landscape, vertical and square versions in one go, with subtitles and chapters",
            "Finished files appear only when complete and checked",
            "Record narration while reading your script on screen",
            "Paste a script and get one scene per paragraph",
            "Title cards with your own colors",
            "Light and dark themes",
        ],
        "promotional-text": "Your pictures. Your voice. A finished video for every screen.",
        "accessibility": "Full keyboard operation with shortcuts for every main command (F1 lists them), screen-reader names on icon "
                         "buttons, light and dark themes, and an interface that follows Windows display scaling. The app has not "
                         "been through a formal accessibility audit.",
    },
    "ar": {
        "product-name": "StoryExplainer Studio Pro",
        "product-name-long": "استوديو القصص والشروحات – صانع الفيديو المسموع",
        "short-title": "استوديو القصص والشروحات",
        "sort-title": "استوديو القصص والشروحات",
        "voice-title": "استوديو القصص",
        "short-description": (
            "حوّل الصور والتعليق الصوتي والترجمة إلى فيديوهات قصصية وشروحات جاهزة. سجّل صوتك مشهدا بعد مشهد، "
            "ثم صدّر النسخ الأفقية والعمودية والمربعة مع الترجمة والفصول دفعة واحدة. دون إنترنت ودون حساب."),
        "description": """يحوّل استوديو القصص والشروحات صورك وصوتك وكلماتك إلى فيديوهات قصصية وشروحات جاهزة. تبني الفيديو مشهدا بعد مشهد: لكل مشهد صورة وتعليق صوتي وترجمة، ويتولى التطبيق التوقيت وحركة الكاميرا الهادئة والانتقالات والموسيقى والترجمة.

ابدأ بالطريقة التي تناسبك. أفلت مجلدا من الصور وملفات التعليق، فيُنشئ التطبيق مشهدا لكل صورة ويقرن كل صورة بالتسجيل الذي يحمل الاسم نفسه أو الرقم نفسه. أو الصق نصك: تصبح كل فقرة مشهدا، ويصبح نصها ترجمة على الشاشة ونصك أمامك أثناء التسجيل. وتتيح لك قصة نموذجية مدمجة تجربة كل شيء في دقيقة.

سجّل التعليق لكل مشهد داخل التطبيق وأنت تقرأ نصك على الشاشة، مع مقياس لمستوى الصوت وعدّ تنازلي اختياري واستماع فوري. يُقاس كل تعليق صوتي ويُضبط على شدة الصوت نفسها، فتتناسق التسجيلات التي صُنعت في أيام مختلفة، وتنخفض الموسيقى الخلفية تلقائيا كلما تحدث أحد.

مشروع واحد لكل الشاشات. صدّر النسخة الأفقية للعروض التقديمية ومواقع الفيديو، والعمودية لتطبيقات الفيديو القصير، والمربعة أو 4:5 لمنصات التواصل، كلها دفعة واحدة. انقر أهم جزء في كل صورة مرة واحدة، فتُبقيه كل صيغة ظاهرا وتقترب منه. وما تراه في المعاينة الحية هو بالضبط ما ستحصل عليه، لأن المعاينة والتصدير يستخدمان محرك الرسم نفسه.

تُرسم الترجمة داخل الصورة بتشكيل عربي صحيح واتجاه من اليمين إلى اليسار، مع اختيار الخطوط والأنماط. ويمكن أيضا حفظها ملفات ترجمة أو إضافتها مسارا للترجمة يشغّله المشاهد ويوقفه. امنح المشاهد عناوين فصول، فيكتب التطبيق علامات الفصول داخل الفيديو وقائمة توقيتات جاهزة لوصف الفيديو.

عملك في أمان. يحتفظ الحفظ بنسخ احتياطية تلقائية، وتُحفظ نسخة استرداد أثناء العمل، ويمكن العثور على الملفات المنقولة أو المعاد تسميتها ببحث واحد، ونسخ كل الوسائط إلى مجلد المشروع لنقله أو مشاركته كاملا. ويُكتب التصدير في ملف مؤقت ولا يظهر إلا بعد اكتماله وفحصه، فلا يترك التصدير الملغى فيديو تالفا.

يعمل استوديو القصص والشروحات دون اتصال بالإنترنت تماما، دون حساب ودون إعلانات ودون تتبع. ولا تغادر صورك وتسجيلاتك حاسوبك أبدا. والواجهة متاحة بالعربية والإنجليزية، مع سمتين فاتحة وداكنة.""",
        "product-features": [
            "لوحة مشاهد: صورة وتعليق صوتي وترجمة لكل مشهد",
            "إنشاء المشاهد من الصور مع اقترانها بملفات التعليق حسب الاسم أو الرقم، أو من نص ملصوق",
            "تسجيل التعليق لكل مشهد مع عرض نصك على الشاشة ومقياس المستوى والعدّ التنازلي",
            "توحيد شدة صوت التعليق وخفض الموسيقى تلقائيا أثناء الكلام",
            "تقريب وتحريك سلس مع نقطة تركيز تحددها مرة واحدة لكل صورة",
            "تصدير النسخ الأفقية والعمودية والمربعة و4:5 دفعة واحدة",
            "ترجمة مرسومة داخل الفيديو بتشكيل عربي صحيح واتجاه من اليمين إلى اليسار",
            "ملفات ترجمة (SRT وWebVTT) ومسار ترجمة يشغّله المشاهد ويوقفه",
            "علامات فصول داخل الفيديو وقائمة فصول لوصف الفيديو",
            "بطاقات عنوان بخلفية متدرجة أو لون واحد أو صورة ناعمة",
            "انتقالات: تلاشٍ متداخل، تلاشٍ عبر الأسود، انزلاق، مسح، قطع مباشر",
            "شعار أو علامة مائية في أي زاوية مع التحكم بالحجم والعتامة",
            "معاينة حية تطابق الفيديو المصدَّر إطارا بإطار",
            "حفظ أي إطار صورة لاستخدامه صورة مصغرة",
            "تراجع وإعادة لكل تغيير، واسترداد تلقائي بعد الإغلاق المفاجئ",
            "العثور على الملفات المنقولة، ونسخ كل الوسائط إلى مجلد المشروع",
            "واجهة عربية وإنجليزية مع سمتين فاتحة وداكنة",
            "يعمل دون إنترنت: لا حساب ولا إعلانات ولا تتبع",
        ],
        "search-terms": ["صانع فيديو شرح", "فيديو بتعليق صوتي", "ترجمة الفيديو", "صانع ترجمة", "تعليق صوتي",
                         "فيديو عمودي", "لوحة مشاهد"],
        "whats-new": "",
        "system-requirements": "ويندوز 10 الإصدار 1809 أو أحدث، أو ويندوز 11 (64 بت). ذاكرة 4 غيغابايت، ويُنصح بـ 8 غيغابايت لتصدير 4K. "
                               "لا يلزم الميكروفون إلا لتسجيل التعليق داخل التطبيق.",
        "copyright": "حقوق النشر © 2026 Jotech",
        "developed-by": "Jotech",
        "screenshot-captions": [
            "ابنِ الفيديو مشهدا بعد مشهد: صورة وتعليق وترجمة",
            "راجع النسخة العمودية قبل التصدير: يُعاد تأطير كل صورة حول نقطة تركيزها",
            "تنخفض الموسيقى تحت التعليق، واختر شكل الترجمة",
            "صدّر النسخ الأفقية والعمودية والمربعة دفعة واحدة مع الترجمة والفصول",
            "لا تظهر الملفات إلا بعد اكتمالها وفحصها",
            "سجّل التعليق وأنت تقرأ نصك على الشاشة",
            "الصق نصا لتحصل على مشهد لكل فقرة",
            "بطاقات عنوان بألوانك",
            "سمتان فاتحة وداكنة",
        ],
        "promotional-text": "صورك. صوتك. فيديو جاهز لكل شاشة.",
        "accessibility": "تشغيل كامل بلوحة المفاتيح مع اختصارات لكل الأوامر الرئيسية (يعرضها F1)، وأسماء مقروءة لقارئات الشاشة على "
                         "أزرار الأيقونات، وسمتان فاتحة وداكنة، وواجهة تتبع إعدادات تكبير العرض في ويندوز. لم يخضع التطبيق لتدقيق رسمي لإمكانية الوصول.",
    },
}

BRAND_WORDS = ["youtube", "tiktok", "instagram", "facebook", "reels", "shorts", "snapchat", "whatsapp", "android", "iphone",
               "ipad", "mac", "apple", "google", "chrome", "adobe", "premiere", "canva", "capcut", "clipchamp", "powerpoint",
               "office", "teams", "netflix", "amazon", "x.com", "twitter", "linkedin", "ffmpeg", "python", "qt ",
               "يوتيوب", "تيك توك", "انستغرام", "إنستغرام", "فيسبوك", "واتساب", "أندرويد", "آيفون"]


def check(texts: list[str]) -> list[str]:
    bad = []
    for t in texts:
        low = t.lower()
        for w in BRAND_WORDS:
            if (" " + w) in (" " + low) and not (w == "mac" and "machine" in low):
                bad.append(f"'{w}' in: {t[:60]}")
    return bad


def main():
    problems = []
    for lang, d in L.items():
        folder = OUT / lang
        folder.mkdir(parents=True, exist_ok=True)
        for key, value in d.items():
            text = "\n".join(value) if isinstance(value, list) else value
            (folder / f"{key}.txt").write_text(text + ("\n" if text else ""), encoding="utf-8")
        all_text = [v if isinstance(v, str) else "\n".join(v) for v in d.values()]
        problems += check(all_text)
        assert len(d["short-description"]) <= 500, "short description too long"
        assert len(d["description"]) <= 10000, "description too long"
        assert all(len(f) <= 200 for f in d["product-features"]) and len(d["product-features"]) <= 20
        assert len(d["search-terms"]) <= 7 and all(len(t) <= 30 for t in d["search-terms"])
        assert sum(len(t.split()) for t in d["search-terms"]) <= 21
        assert all(len(c) <= 200 for c in d["screenshot-captions"]) and len(d["screenshot-captions"]) <= 10
        title = "English (United States)" if lang == "en" else "Arabic"
        md = [f"# Store listing — {title}", "",
              "Copy each field into Partner Center › Store listings. The same text is in one .txt file per field in this folder.", ""]
        labels = [("product-name", "Product name (reserved name)"), ("product-name-long", "Alternative longer name, if you reserve it"),
                  ("short-title", "Short title"), ("sort-title", "Sort title"), ("voice-title", "Voice title"),
                  ("short-description", "Short description"), ("description", "Description (prose only)"),
                  ("product-features", "Product features (one per box)"), ("search-terms", "Search terms (7 max)"),
                  ("whats-new", "What's new in this version"), ("system-requirements", "Additional system requirements"),
                  ("copyright", "Copyright and trademark info"), ("developed-by", "Developed by"),
                  ("screenshot-captions", "Screenshot captions (in upload order)"), ("promotional-text", "Promotional line (website, social posts)"),
                  ("accessibility", "Accessibility notes (website / support page)")]
        for key, lab in labels:
            v = d[key]
            md.append(f"## {lab}")
            md.append("")
            if isinstance(v, list):
                md += [f"{i + 1}. {x}" for i, x in enumerate(v)]
            else:
                md.append(v if v else "_Leave empty for the first submission._")
            md.append("")
        md.append(f"Characters: short description {len(d['short-description'])}, description {len(d['description'])}.")
        (OUT / f"Listing-{'English' if lang == 'en' else 'Arabic'}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    if problems:
        print("\n".join(problems))
        sys.exit(1)
    print("listing written; brand-word check passed")


if __name__ == "__main__":
    main()
