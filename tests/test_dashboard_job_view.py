"""
T31a: משרה נקראת במבט אחד בטלפון (לפי סקר העיצוב).
1. דף משרה: "הגשתי" / "לא רלוונטי" הם הכפתורים הראשיים בפס התחתון, והבולט ביניהם נקבע לפי ההמלצה
   (decisionPrimary). "לפתיחת המשרה באתר" משני, ול-"…" יש תווית גלויה ("עוד").
2. שורת רשימה (לבדיקה, הבאות בתור, ריצה שהסתיימה): צ'יפ המלצה (verdictChip) והחוסם הראשון בשתי שורות.
3. זמן יחסי בעברית (relativeTime) במקום "8.12", ופריטי מטא מבודדים ב-<bdi> בלי נקודה מפרידה יתומה.
4. BiDi: הציון "88/100" ומונה התווים בקליטה ב-<bdi dir="ltr">. המכסה מוצגת רק מעל 80% (textLimit.showMax).
5. אחרי "הגשתי" / "לא רלוונטי": הודעה עם "ביטול" ל-5 שניות.
6. קישור הדילוג לתוכן לא משנה את ה-hash (הניווט של T30 נשען עליו).

הלוגיקה נבדקת ב-Node (tests/js/job_view.test.mjs, tests/js/intake_text.test.mjs). כאן: הרצה ובדיקות מבניות.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_SRC = ROOT / "dashboard" / "src"
JS_DIR = Path(__file__).resolve().parent / "js"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")


def _read(rel: str) -> str:
    return (DASHBOARD_SRC / rel).read_text(encoding="utf-8")


@needs_node
def test_job_view_logic_in_node():
    proc = subprocess.run(
        ["node", "--test", str(JS_DIR / "job_view.test.mjs")],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert re.search(r"# fail 0", proc.stdout), proc.stdout
    assert int(re.search(r"# pass (\d+)", proc.stdout).group(1)) >= 9


# --- 1. דף משרה: הפעולה היומית ---


def _footer(src: str) -> str:
    m = re.search(r"<footer\b.*?</footer>", src, re.S)
    assert m, "פס הפעולות של דף המשרה חסר"
    return m.group(0)


def test_job_page_main_buttons_follow_the_recommendation():
    src = _read("components/job/JobDetail.jsx")
    assert "decisionPrimary(" in src
    footer = _footer(src)
    assert "הגשתי" in footer and "לא רלוונטי" in footer
    # שני כפתורי ההחלטה (ועוד "נסה שוב" של משרה שנכשלה, T33) ברוחב שווה בנייד; ההחלטה לפי decisionVariant
    assert footer.count("className={decisionCls}") == 3
    assert "נסה שוב" in footer and footer.count('variant="primary"') == 1
    assert re.search(r"const decisionCls = '[^']*max-sm:flex-1", src)
    assert footer.count("variant={decisionVariant(") == 2


def test_external_link_is_secondary():
    footer = _footer(_read("components/job/JobDetail.jsx"))
    m = re.search(r"<Button\b[^>]*href=\{job\.url\}[^>]*>", footer)
    assert m, footer
    assert 'variant="accent"' not in m.group(0) and 'variant="primary"' not in m.group(0)


def test_more_menu_has_a_visible_label():
    footer = _footer(_read("components/job/JobDetail.jsx"))
    menu = re.search(r"<Menu\b.*?</Menu>", footer, re.S).group(0)
    assert "עוד" in re.search(r"trigger=\{.*?\}\s*>", menu, re.S).group(0) or "עוד</span>" in menu


# --- 2. שורת רשימה ---


@pytest.mark.parametrize("rel", ["components/job/JobRow.jsx", "components/screens/OverviewScreen.jsx", "components/run/RunRow.jsx"])
def test_list_rows_show_verdict_chip_and_two_line_blocker(rel):
    src = _read(rel)
    # הבאות בתור משתמשות ב-JobRow עצמה; הקליטה ב-RowReason
    assert "VerdictChip" in src or "RowReason" in src or "<JobRow" in src, rel
    row = _read("components/job/JobRow.jsx")
    assert "line-clamp-2" in row
    assert "VerdictChip" in row
    assert "verdictChip(" in _read("components/ui/Score.jsx")


# --- 3. זמנים ו-BiDi במטא ---


@pytest.mark.parametrize("rel", ["components/job/JobRow.jsx", "components/job/JobDetail.jsx"])
def test_relative_time_instead_of_short_date(rel):
    src = _read(rel)
    assert "relativeTime(" in src
    assert "shortDate(" not in src


def test_meta_items_are_isolated_without_orphan_dots():
    meta = _read("components/ui/Meta.jsx")
    assert "<bdi" in meta
    for rel in ("components/job/JobRow.jsx", "components/job/JobDetail.jsx"):
        src = _read(rel)
        assert "<MetaLine" in src, rel
        # אין יותר "נקודה ואז טקסט" שנבנה בתוך JSX (נקודה מובילה שנשברת לשורה חדשה)
        assert not re.search(r"<>\s*·\s*<", src), rel


# --- 4. באגי BiDi ---


def test_hero_score_is_isolated_ltr():
    src = _read("components/ui/Score.jsx")
    hero = src[src.index("export const HeroScore"):src.index("export const VerdictBadge")]
    assert '<bdi dir="ltr"' in hero and "/100" in hero


def test_intake_counter_is_isolated_and_hides_the_max():
    src = _read("components/screens/IntakeScreen.jsx")
    m = re.search(r'id="raw-input-stats".*?</p>', src, re.S)
    assert m
    stats = m.group(0)
    assert '<bdi dir="ltr"' in stats
    assert "showMax" in stats


# --- 5. ביטול אחרי החלטה ---


def test_toast_supports_an_undo_action():
    feedback = _read("components/ui/Feedback.jsx")
    assert "action" in feedback and "onAction" in feedback
    assert "5000" in feedback


def test_decision_offers_undo():
    detail = _read("components/job/JobDetail.jsx")
    assert "ביטול" in detail and "onUndo" in detail
    dash = _read("components/JobDashboard.jsx")
    assert "onUndo" in dash and "'none'" in dash


# --- 6. קישור הדילוג ---


def test_skip_link_does_not_touch_the_hash():
    src = _read("components/JobDashboard.jsx")
    m = re.search(r"<a\b(?:(?!</a>).)*?דילוג לתוכן</a>", src, re.S)
    assert m
    assert "preventDefault" in m.group(0) and "focus(" in m.group(0)
