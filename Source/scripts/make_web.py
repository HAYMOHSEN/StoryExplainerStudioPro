"""Builds the self-contained privacy and support pages (English + Arabic) from the Markdown policies.

Usage: python scripts/make_web.py <StoreListing dir>
Writes StoreListing/web/privacy.html and StoreListing/web/index.html. No external requests, no scripts loaded from elsewhere.
"""
from __future__ import annotations

import base64
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SL = Path(sys.argv[1])
WEB = SL / "web"
WEB.mkdir(parents=True, exist_ok=True)
ICON = "data:image/png;base64," + base64.b64encode((ROOT / "app" / "storyexplainer" / "resources" / "brand" / "app-icon-256.png").read_bytes()).decode()


def md_to_html(md: str) -> str:
    out, in_list = [], False

    def inline(t: str) -> str:
        t = html.escape(t)
        t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
        t = re.sub(r"`(.+?)`", r"<code>\1</code>", t)
        t = re.sub(r"(?<!\w)_(.+?)_(?!\w)", r"<em>\1</em>", t)
        return t

    for line in md.splitlines():
        if line.startswith("- "):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append(f"<li>{inline(line[2:])}</li>")
            continue
        if in_list:
            out.append("</ul>")
            in_list = False
        if line.startswith("## "):
            out.append(f"<h2>{inline(line[3:])}</h2>")
        elif line.startswith("# "):
            out.append(f"<h1>{inline(line[2:])}</h1>")
        elif line.strip():
            out.append(f"<p>{inline(line)}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


CSS = """
:root{--bg:#0E1016;--card:#161922;--text:#ECEEF5;--muted:#A9B0C4;--accent:#8E80FF;--border:#2A3042}
@media (prefers-color-scheme: light){:root{--bg:#F2F3F8;--card:#FFFFFF;--text:#141722;--muted:#4A5167;--accent:#5B4AF0;--border:#E1E4EE}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:16px/1.65 "Segoe UI Variable","Segoe UI",system-ui,-apple-system,"Noto Sans Arabic",sans-serif}
header{display:flex;align-items:center;gap:14px;max-width:860px;margin:0 auto;padding:28px 20px 8px}
header img{width:56px;height:56px}header .name{font-weight:700;font-size:20px}header .by{color:var(--muted);font-size:14px}
nav{margin-inline-start:auto;display:flex;gap:6px}nav a{color:var(--text);text-decoration:none;border:1px solid var(--border);border-radius:999px;padding:6px 14px;font-size:14px}
nav a.on{background:var(--accent);border-color:var(--accent);color:#fff}
main{max-width:860px;margin:0 auto;padding:8px 20px 60px}
section{background:var(--card);border:1px solid var(--border);border-radius:16px;padding:8px 28px 24px;margin-top:16px}
h1{font-size:26px;margin:20px 0 4px}h2{font-size:18px;margin:22px 0 4px}p,li{color:var(--text)}em{color:var(--muted);font-style:normal;font-size:14px}
code{background:rgba(127,127,127,.15);padding:1px 6px;border-radius:6px;direction:ltr;unicode-bidi:isolate}a{color:var(--accent)}
[lang=ar]{direction:rtl;font-family:"Segoe UI","Noto Sans Arabic","Tahoma",sans-serif}.hide{display:none}
footer{max-width:860px;margin:0 auto;padding:0 20px 40px;color:var(--muted);font-size:13px}
"""

SWITCH_JS = """
function show(l){document.querySelectorAll('section[lang]').forEach(s=>s.classList.toggle('hide',s.lang!==l));
document.querySelectorAll('nav a').forEach(a=>a.classList.toggle('on',a.dataset.l===l));document.documentElement.lang=l;
document.documentElement.dir=l==='ar'?'rtl':'ltr';}
show(location.hash==='#ar'?'ar':'en');window.addEventListener('hashchange',()=>show(location.hash==='#ar'?'ar':'en'));
"""


def page(title: str, sections: dict[str, str]) -> str:
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title><style>{CSS}</style></head><body>
<header><img src="{ICON}" alt=""><div><div class="name">StoryExplainer Studio Pro</div><div class="by">Jotech</div></div>
<nav><a href="#en" data-l="en">English</a><a href="#ar" data-l="ar">العربية</a></nav></header>
<main>{''.join(f'<section lang="{lang}">{body}</section>' for lang, body in sections.items())}</main>
<footer>© 2026 Jotech</footer><script>{SWITCH_JS}</script></body></html>
"""


SUPPORT = {
    "en": """# Help and support

StoryExplainer Studio Pro turns pictures, narration and captions into finished story and explainer videos. It works offline and needs no account.

## Getting started
- Open the app and choose **Open the sample story** to see a finished project, then press **Export video**.
- To start your own, choose **Add pictures** (one scene per picture) or **Start from a script** (one scene per paragraph).
- Select a scene and press **Record** to record its narration while reading the caption text on screen.

## Common questions
- **Where are my videos?** In the folder shown when you export; by default Videos\\StoryExplainer Studio. The finished screen has a Show in folder button.
- **The export stopped with an error.** Read the message: it names the scene and the file. If it mentions the video encoder, open File › Settings and choose the built-in software encoder.
- **The microphone does not work.** Open Windows Settings › Privacy & security › Microphone and allow access for StoryExplainer Studio Pro. The Record window has a button that opens this page.
- **I moved my pictures and the project shows them as missing.** Use File › Find missing files and search the folder they are in now.
- **The app closed unexpectedly.** Open it again: it offers to restore your unsaved work.
- **How do I check that everything works on my PC?** Help (?) › Check this computer runs every part of the app, including a short test export.

## Contact
E-mail haymohsen@gmail.com. Please include the app version (Help (?) › About) and, if possible, the log file (Help (?) › Open log folder).

[Privacy policy](privacy)
""",
    "ar": """# المساعدة والدعم

يحوّل استوديو القصص والشروحات الصور والتعليق الصوتي والترجمة إلى فيديوهات قصصية وشروحات جاهزة. يعمل دون اتصال بالإنترنت ولا يحتاج إلى حساب.

## البداية
- افتح التطبيق واختر **افتح القصة النموذجية** لترى مشروعا مكتملا، ثم اضغط **تصدير الفيديو**.
- لتبدأ مشروعك، اختر **إضافة صور** (مشهد لكل صورة) أو **ابدأ من نص** (مشهد لكل فقرة).
- اختر مشهدا واضغط **تسجيل** لتسجيل تعليقه وأنت تقرأ نص الترجمة على الشاشة.

## أسئلة شائعة
- **أين فيديوهاتي؟** في المجلد الظاهر عند التصدير؛ افتراضيا مقاطع الفيديو\\StoryExplainer Studio. وفي شاشة الانتهاء زر إظهار في المجلد.
- **توقف التصدير برسالة خطأ.** اقرأ الرسالة: فهي تذكر المشهد والملف. وإذا ذكرت مرمّز الفيديو فافتح ملف ← الإعدادات واختر المرمّز البرمجي المدمج.
- **الميكروفون لا يعمل.** افتح إعدادات ويندوز ← الخصوصية والأمان ← الميكروفون واسمح للتطبيق باستخدامه. وفي نافذة التسجيل زر يفتح هذه الصفحة.
- **نقلت صوري فظهرت مفقودة في المشروع.** استخدم ملف ← البحث عن الملفات المفقودة وابحث في مجلدها الجديد.
- **أُغلق التطبيق فجأة.** افتحه مجددا فسيعرض استعادة عملك غير المحفوظ.
- **كيف أتأكد أن كل شيء يعمل على حاسوبي؟** المساعدة ← فحص هذا الحاسوب يشغّل كل أجزاء التطبيق، ومنها تصدير تجريبي قصير.

## التواصل
راسلنا على haymohsen@gmail.com، واذكر إصدار التطبيق (المساعدة ← حول) وأرفق ملف السجل إن أمكن (المساعدة ← فتح مجلد السجلات).

[سياسة الخصوصية](privacy)
""",
}


def main():
    pol = {"en": md_to_html((SL / "privacy-policy-en.md").read_text(encoding="utf-8")),
           "ar": md_to_html((SL / "privacy-policy-ar.md").read_text(encoding="utf-8"))}
    (WEB / "privacy.html").write_text(page("StoryExplainer Studio Pro — Privacy Policy", pol), encoding="utf-8")
    sup = {k: re.sub(r"\[(.+?)\]\((.+?)\)", lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', md_to_html(v)) for k, v in SUPPORT.items()}
    (WEB / "index.html").write_text(page("StoryExplainer Studio Pro — Help and support", sup), encoding="utf-8")
    print("web pages written")


if __name__ == "__main__":
    main()
