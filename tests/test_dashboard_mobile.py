"""
T29: הדשבורד בטלפון, כאפליקציה מותקנת (Add to Home Screen).

- PWA: manifest מקושר מ-index.html, בעברית וב-RTL, standalone, start_url/scope מול השרת שמגיש את
  dashboard/dist ב-/ (src/server.py: app.mount("/", StaticFiles(...))). אייקונים PNG 192/512 ו-180 ל-iOS.
  בלי service worker (לא נדרש להתקנה, ומסבך cache של API עם טוקן).
- safe-area: env(safe-area-inset-*) מוגדר פעם אחת ב-tokens.css, והרכיבים משתמשים במשתנים / ב-utilities.
- מקלדת: dvh ולא 100vh, משתנה --keyboard-inset מ-visualViewport, ופס הפעולות בקליטה sticky מעליו.
  font-size של שדות קלט ≥ 16px במכשירי מגע (iOS לא עושה zoom).
- טקסט ארוך: הלוגיקה ב-dashboard/src/utils/intakeText.js נבדקת ב-Node (tests/js/intake_text.test.mjs).
- מטרות לחיצה: variant "touch" (מגע או מסך צר) ו-44px לכפתורים.
"""
import json
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD = ROOT / "dashboard"
SRC = DASHBOARD / "src"
PUBLIC = DASHBOARD / "public"
JS_DIR = Path(__file__).resolve().parent / "js"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _png_size(path: Path):
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} is not a PNG"
    assert data[12:16] == b"IHDR"
    return struct.unpack(">II", data[16:24])


def _manifest() -> dict:
    path = PUBLIC / "manifest.webmanifest"
    assert path.exists(), "dashboard/public/manifest.webmanifest missing"
    return json.loads(_read(path))


def _token(name: str) -> str:
    # הערך הבהיר (:root הראשון) של טוקן מ-tokens.css
    m = re.search(rf"--{name}:\s*([^;]+);", _read(SRC / "styles" / "tokens.css"))
    assert m, name
    return m.group(1).strip()


def _jsx_files():
    return [p for p in SRC.rglob("*") if p.suffix in (".jsx", ".js", ".css")]


# --- PWA ---

def test_manifest_fields():
    m = _manifest()
    assert re.search(r"[\u0590-\u05FF]", m["name"]), "name should be Hebrew"
    assert m["short_name"]
    assert m["lang"] == "he"
    assert m["dir"] == "rtl"
    assert m["display"] == "standalone"
    # השרת מגיש את dist ב-/ (StaticFiles(html=True)), והניווט ב-hash (#/job/<id>)
    assert m["start_url"] == "/"
    assert m["scope"] == "/"
    assert m["theme_color"].lower() == _token("bg").lower()
    assert m["background_color"].lower() == _token("bg").lower()


def test_manifest_icons_exist_with_declared_sizes():
    icons = _manifest()["icons"]
    declared = set()
    for icon in icons:
        assert icon["type"] == "image/png"
        path = PUBLIC / icon["src"].lstrip("/")
        assert path.exists(), icon["src"]
        w, h = _png_size(path)
        assert f"{w}x{h}" == icon["sizes"], icon
        declared.add(icon["sizes"])
    assert {"192x192", "512x512"} <= declared


def test_index_html_links_manifest_and_ios_meta():
    html = _read(DASHBOARD / "index.html")
    assert re.search(r'<link rel="manifest" href="/manifest\.webmanifest"', html)
    assert re.search(r'name="apple-mobile-web-app-capable" content="yes"', html)
    assert re.search(r'name="mobile-web-app-capable" content="yes"', html)
    assert re.search(r'name="apple-mobile-web-app-status-bar-style" content="black-translucent"', html)
    m = re.search(r'<link rel="apple-touch-icon"[^>]*href="/([^"]+)"', html)
    assert m, "apple-touch-icon missing"
    assert _png_size(PUBLIC / m.group(1)) == (180, 180)
    assert "viewport-fit=cover" in html


def test_no_service_worker():
    sources = "\n".join(_read(p) for p in _jsx_files()) + _read(DASHBOARD / "index.html")
    assert "serviceWorker" not in sources


# --- safe-area ---

def test_safe_area_defined_once_in_tokens():
    tokens = _read(SRC / "styles" / "tokens.css")
    for name, inset in (("safe-top", "top"), ("safe-bottom", "bottom")):
        assert re.search(rf"--{name}:\s*env\(safe-area-inset-{inset}", tokens), name
    assert re.search(r"--safe-x:\s*max\(env\(safe-area-inset-", tokens)
    # כל השאר משתמשים במשתנים: env() לא מפוזר בקומפוננטות
    offenders = [p.name for p in _jsx_files() if p.name != "tokens.css" and "env(safe-area-inset" in _read(p)]
    assert offenders == []


def test_safe_area_utilities():
    css = _read(SRC / "index.css")
    for util in ("pt-safe", "pb-safe", "px-safe"):
        assert re.search(rf"@utility {util}\s*\{{[^}}]*var\(--safe-", css), util


def test_bottom_nav_and_job_page_use_safe_area():
    nav = _read(SRC / "components" / "layout" / "Navigation.jsx")
    bottom_nav = nav[nav.index("export const BottomNav"):]
    assert "pb-safe" in bottom_nav and "px-safe" in bottom_nav
    # דף המשרה במסך מלא (Dialog sheet): ראש מתחת לשעון / ה-notch, וצדדים בלנדסקייפ
    dialog = _read(SRC / "components" / "ui" / "Dialog.jsx")
    sheet = re.search(r"const panelCls = variant === 'sheet'\s*\?\s*`([^`]*)`", dialog).group(1)
    assert "pt-safe" in sheet and "px-safe" in sheet
    # המקלדת לא מסתירה את תחתית הדף / הדיאלוג
    assert "bottom-[var(--keyboard-inset)]" in sheet
    assert "var(--safe-bottom)" in dialog
    top_bar = _read(SRC / "components" / "layout" / "TopBar.jsx")
    assert "pt-safe" in top_bar
    detail = _read(SRC / "components" / "job" / "JobDetail.jsx")
    assert "var(--safe-bottom)" in detail
    shell = _read(SRC / "components" / "JobDashboard.jsx")
    assert "px-safe" in shell and "var(--safe-bottom)" in shell


# --- גובה המסך והמקלדת ---

def test_no_100vh_in_screens():
    offenders = []
    for p in _jsx_files():
        text = _read(p)
        if re.search(r"100vh|\bh-screen\b|min-h-screen|max-h-screen", text):
            offenders.append(p.name)
    assert offenders == []


def test_inputs_at_least_16px_on_touch():
    css = _read(SRC / "index.css")
    # כלל מחוץ ל-@layer: גובר על text-sm של Tailwind בשדות
    m = re.search(r"@media \(pointer: coarse\), \(max-width: 767\.98px\) \{\s*input,\s*textarea,\s*select\s*\{\s*font-size:\s*max\(16px", css)
    assert m, "input font-size >= 16px rule missing"
    before = css[: m.start()]
    assert before.count("{") == before.count("}"), "the rule must be top-level (not inside @layer)"


def test_keyboard_inset_hook_used():
    hook = _read(SRC / "hooks" / "useKeyboardInset.js")
    assert "visualViewport" in hook
    assert "--keyboard-inset" in hook
    assert "useKeyboardInset" in _read(SRC / "components" / "JobDashboard.jsx")
    tokens = _read(SRC / "styles" / "tokens.css")
    assert "--keyboard-inset" in tokens and "--sticky-bottom" in tokens
    css = _read(SRC / "index.css")
    assert re.search(r"\.sticky-actions\s*\{[^}]*position:\s*sticky[^}]*bottom:\s*var\(--sticky-bottom\)", css)


# --- קליטה של טקסט ארוך ---

def test_intake_long_text():
    intake = _read(SRC / "components" / "screens" / "IntakeScreen.jsx")
    for name in ("MAX_RAW_TEXT_CHARS", "countLinks", "textLimit", "shouldPreview", "previewDelay"):
        assert name in intake, name
    assert "sticky-actions" in intake
    assert "נקה" in intake
    # textarea שגדל עד גובה מקסימלי וגולל בפנים
    assert "field-sizing-content" in intake and re.search(r"max-h-\[\d+dvh\]", intake)


def test_intake_limit_matches_server():
    models = _read(ROOT / "src" / "models" / "job_models.py")
    m = re.search(r"class RawTextSubmission\(BaseModel\):.*?max_length=([\d_]+)", models, re.S)
    assert m
    server_limit = int(m.group(1).replace("_", ""))
    js = _read(SRC / "utils" / "intakeText.js")
    m = re.search(r"MAX_RAW_TEXT_CHARS = ([\d_]+)", js)
    assert m and int(m.group(1).replace("_", "")) == server_limit


@needs_node
def test_intake_text_logic_in_node():
    proc = subprocess.run(
        ["node", "--test", str(JS_DIR / "intake_text.test.mjs")],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert re.search(r"# fail 0", proc.stdout), proc.stdout
    assert int(re.search(r"# pass (\d+)", proc.stdout).group(1)) >= 7


# --- מטרות לחיצה ---

def test_touch_variant_and_button_sizes():
    css = _read(SRC / "index.css")
    assert re.search(r"@custom-variant touch", css)
    button = _read(SRC / "components" / "ui" / "Button.jsx")
    sizes = re.search(r"const SIZES = \{(.*?)\};", button, re.S).group(1)
    for line in sizes.strip().splitlines():
        assert "touch:h-11" in line, line
    assert "touch:w-11" in re.search(r"iconSm:[^\n]*", sizes).group(0)


@pytest.mark.parametrize("rel, snippet", [
    ("components/ui/Dialog.jsx", "touch:size-11"),
    ("components/layout/TopBar.jsx", "touch:size-11"),
    ("components/screens/ReviewScreen.jsx", "touch:h-11"),
    ("components/screens/ArchiveScreen.jsx", "touch:h-11"),
    ("components/screens/IntakeScreen.jsx", "touch:h-11"),
    ("components/job/ApplicationStatus.jsx", "touch:h-11"),
    ("components/run/RunRow.jsx", "touch:h-11"),
    ("components/ui/Feedback.jsx", "touch:min-h-11"),
])
def test_small_controls_grow_on_touch(rel, snippet):
    assert snippet in _read(SRC / rel)
