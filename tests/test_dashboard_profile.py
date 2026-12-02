"""
T10: מסך הפרופיל מציג ליד כל שדה מתי נשמר לאחרונה (updated_at מה-API), בפורמט עברי,
או "לא נשמר עדיין" כשאין. בדיקה מבנית על הקומפוננטה (אין כאן סביבת React).
"""
import re
from pathlib import Path

SCREEN = Path(__file__).resolve().parent.parent / "dashboard" / "src" / "components" / "screens" / "ProfileScreen.jsx"


def _source() -> str:
    return SCREEN.read_text(encoding="utf-8")


def test_profile_screen_shows_last_updated_per_field():
    src = _source()
    assert "עודכן לאחרונה" in src
    assert "לא נשמר עדיין" in src
    # הזמן מגיע מה-API, לכל שדה בנפרד, ומפורמט בעברית
    assert "updated_at" in src
    assert "he-IL" in src
    assert "updatedAt={updatedAt.resume}" in src, "the resume Editor gets its own updatedAt"
    assert "updatedAt={updatedAt.context}" in src, "the context Editor gets its own updatedAt"


def test_profile_screen_uses_logical_properties_only():
    """כלל 10: RTL, בלי ml-/mr-/pl-/pr-/left/right."""
    src = _source()
    classes = " ".join(re.findall(r'className="([^"]*)"', src))
    bad = re.findall(r"(?<![\w-])(?:ml|mr|pl|pr|left|right)-[\w\[\]./-]+", classes)
    assert not bad, f"physical direction classes: {bad}"
    assert "text-left" not in src and "text-right" not in src
