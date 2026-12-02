"""
T10: מסך הפרופיל מציג ליד כל שדה מתי נשמר לאחרונה (updated_at מה-API), בפורמט עברי ובשעון ישראל,
או "לא נשמר עדיין" כשאין. "שמירה" שומרת רק שדה שנערך, כדי ש"עודכן לאחרונה" לא יזוז בשדה שלא נגעו בו.

הלוגיקה ב-dashboard/src/components/screens/profileSave.js ונבדקת ב-Node (tests/js/profile_save.test.mjs).
כאן: הרצת הבדיקות האלה, ובדיקות מבניות שהמסך באמת משתמש בה (אין כאן סביבת React).
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCREEN = ROOT / "dashboard" / "src" / "components" / "screens" / "ProfileScreen.jsx"
JS_TESTS = Path(__file__).resolve().parent / "js" / "profile_save.test.mjs"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")


def _source() -> str:
    return SCREEN.read_text(encoding="utf-8")


def _function_body(src: str, name: str) -> str:
    """גוף הפונקציה `const name = ...` עד ההגדרה הבאה ברמה של const (מספיק לבדיקה מבנית)."""
    m = re.search(rf"const {name} = .*?(?=\n  const |\n  return \(|\Z)", src, re.S)
    assert m, f"{name} not found"
    return m.group(0)


@needs_node
def test_profile_save_logic_in_node():
    proc = subprocess.run(
        ["node", "--test", str(JS_TESTS)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert re.search(r"# fail 0", proc.stdout), proc.stdout
    passed = int(re.search(r"# pass (\d+)", proc.stdout).group(1))
    assert passed >= 8, proc.stdout


def test_profile_screen_shows_last_updated_per_field():
    src = _source()
    assert "עודכן לאחרונה" in src
    assert "לא נשמר עדיין" in src
    # הזמן מגיע מה-API, לכל שדה בנפרד, ומפורמט ב-profileSave (he-IL, Asia/Jerusalem)
    assert "updated_at" in src
    assert "formatUpdatedAt(" in src
    assert "updatedAt={updatedAt.resume}" in src, "the resume Editor gets its own updatedAt"
    assert "updatedAt={updatedAt.context}" in src, "the context Editor gets its own updatedAt"


def test_handle_save_saves_only_dirty_fields():
    """ביקורת 1: קודם Promise.all על שני השדות בכל לחיצה, ו"עודכן לאחרונה" זז גם בשדה שלא נערך."""
    body = _function_body(_source(), "handleSave")
    assert "saveDirtyFields(" in body
    assert "dirtyResume" in body and "dirtyContext" in body
    assert not re.search(r"Promise\.all\(\s*\[\s*taskService\.saveResume", body)
    # רק שדה שנשמר מתעדכן: מיזוג לתוך הערך הקודם, לא החלפה של שני השדות
    assert re.search(r"setUpdatedAt\(\s*\(?prev\)?\s*=>", body)
    assert re.search(r"setSaved\(\s*\(?prev\)?\s*=>", body)


def test_profile_screen_uses_logical_properties_only():
    """כלל 10: RTL, בלי ml-/mr-/pl-/pr-/left/right."""
    src = _source()
    classes = " ".join(re.findall(r'className="([^"]*)"', src))
    bad = re.findall(r"(?<![\w-])(?:ml|mr|pl|pr|left|right)-[\w\[\]./-]+", classes)
    assert not bad, f"physical direction classes: {bad}"
    assert "text-left" not in src and "text-right" not in src
