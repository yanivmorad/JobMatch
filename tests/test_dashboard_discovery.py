"""
T62: מסך "נבחרות" - משרות שהמערכת מצאה, ההגדרות שלה, והאישור לסוכן להגיש.

הלוגיקה ב-dashboard/src/utils/{discovery,careerFacts}.js ונבדקת ב-Node. כאן: הרצה שלה, התאמה לערכים
ולמגבלות של השרת, ובדיקות מבניות של מה שאסור שיישבר (אישור הוא לא "הגשתי", שכר לא מוערך).
"""
import re
import shutil
import subprocess
import typing
from pathlib import Path

import pytest

from models import discovery_models as models

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_SRC = ROOT / "dashboard" / "src"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")


def _read(rel: str) -> str:
    return (DASHBOARD_SRC / rel).read_text(encoding="utf-8")


def _keys(src: str, name: str) -> set:
    body = re.search(rf"{name} = \{{(.*?)\n?\}};", src, re.S).group(1)
    return set(re.findall(r"(?:^|[{,\s])(\w+): (?:'|\{)", re.sub(r"\{[^{}]*\}", "{", body)))


@needs_node
def test_logic_in_node():
    proc = subprocess.run(
        ["node", "--test", str(ROOT / "tests" / "js" / "discovery.test.mjs")],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert int(re.search(r"# pass (\d+)", proc.stdout).group(1)) >= 16, proc.stdout


# --- התאמה לשרת ---


def test_every_value_of_the_server_has_a_hebrew_text():
    src = _read("utils/discovery.js")
    assert _keys(src, "SKIP_TEXT") == set(typing.get_args(models.SkipReason))
    tiers = set(typing.get_args(models.DiscoveryRole.model_fields["tier"].annotation))
    assert _keys(src, "ROLE_TIERS") == tiers
    assert _keys(src, "BLOCKED_TEXT") == {"disabled", "no_terms", "no_companies"}


def test_career_steps_are_the_ones_of_the_analysis():
    """unclear הוא הערך היחיד בלי תג."""
    from engine import CAREER_STEPS

    assert _keys(_read("utils/careerFacts.js"), "STEPS") == set(CAREER_STEPS) - {"unclear"}


def test_limits_match_the_server():
    src = _read("utils/discovery.js")
    for name, value in [
        ("MAX_TERMS", models.MAX_TERMS), ("MAX_TERM_CHARS", models.MAX_TERM_CHARS),
        ("MAX_LOCATIONS", models.MAX_LOCATIONS), ("MAX_DAILY", models.MAX_DAILY_LIMIT),
    ]:
        assert re.search(rf"export const {name} = {value};", src), name


def test_every_region_is_known_to_the_scanner():
    """אזור נשלח בשמו, והסורק מתרגם אותו לערים. שם שהסורק לא מכיר היה מסנן את כל המשרות."""
    from services import job_boards

    if not any("שפלה" in city for city in job_boards._ISRAEL_CITIES):
        pytest.skip("תרגום האזורים לערים מגיע עם המיזוג של api/T61-discovery")
    src = _read("utils/discovery.js")
    regions = re.findall(r"'([א-ת]+)'", re.search(r"\.\.\.\[([^\]]*)\]\.map", src).group(1))
    cities = {"מרכז": "Tel Aviv", "שרון": "Netanya", "שפלה": "Rehovot", "ירושלים": "Jerusalem", "צפון": "Haifa", "דרום": "Beer Sheva"}
    assert set(regions) == set(cities)
    for region, city in cities.items():
        posting = job_boards.Posting("1", "CSM", f"{city}, Israel", "IL", False, "https://example.test/1", None)
        assert job_boards.matches(posting, ["CSM"], [], [region], False)[0], region
        assert job_boards.matches(posting, ["CSM"], [], ["ישראל"], False)[0], city
        others = set(regions) - {region}
        assert not all(job_boards.matches(posting, ["CSM"], [], [o], False)[0] for o in others), region


def test_one_name_for_the_chance_of_an_interview():
    """acceptance_probability מוגדר בפרומפט כסיכוי לראיון. "סיכוי קבלה" הבטיח יותר ממה שהמספר אומר."""
    old = [p.name for p in DASHBOARD_SRC.rglob("*.js*") if "סיכוי קבלה" in p.read_text(encoding="utf-8")]
    assert old == []
    for rel in ("components/job/JobDetail.jsx", "utils/jobView.js", "components/discovery/PickCard.jsx"):
        assert "סיכוי לראיון" in _read(rel), rel


# --- אישור לסוכן ---


def test_agent_approval_is_not_an_application():
    """האישור נשמר בנתיב שלו ולא נוגע בסטטוס ההגשה, ומוצג רק למשרה מהמערכת שעוד לא הוגשה."""
    dashboard = _read("components/JobDashboard.jsx")
    handler = re.search(r"const handleAgentApproval = async .*?\n  \};", dashboard, re.S).group(0)
    assert "taskService.setAgentApproval(job.id, approved)" in handler
    assert "application_status" not in handler
    block = _read("components/job/AgentApproval.jsx")
    assert "!job.is_discovery || isApplication(job)" in block
    assert "לאשר לסוכן להגיש" in block and "ביטול האישור" in block


def test_approval_and_offer_are_on_the_job_page_and_in_the_review_pane():
    detail = _read("components/job/JobDetail.jsx")
    assert "<CareerFacts job={view} />" in detail and "<AgentApproval job={job}" in detail
    for rel in ("components/job/JobPage.jsx", "components/screens/ReviewScreen.jsx"):
        assert "onAgentApproval=" in _read(rel), rel


def test_no_brand_name_of_the_agent_in_the_new_screens():
    files = [*(DASHBOARD_SRC / "components" / "discovery").glob("*.jsx"), DASHBOARD_SRC / "components/job/AgentApproval.jsx",
             DASHBOARD_SRC / "components/screens/PicksScreen.jsx", DASHBOARD_SRC / "utils/discovery.js"]
    for f in files:
        assert not re.search(r"מיוז|Muse", f.read_text(encoding="utf-8")), f.name


# --- המסך ---


def test_role_suggestions_run_only_on_click():
    """הצעת כיוונים עולה מכסת AI: אין קריאה בטעינה, ואומרים את זה ליד הכפתור."""
    users = [p.name for p in DASHBOARD_SRC.rglob("*.js*") if "suggestDiscoveryRoles" in p.read_text(encoding="utf-8")]
    assert sorted(users) == ["taskService.js", "useDiscovery.js"]
    picker = _read("components/discovery/RolePicker.jsx")
    assert "onClick={suggest}" in picker and "useEffect" not in picker
    assert "משתמשת במכסת ה-AI" in picker


def test_picks_open_the_shared_job_page():
    dashboard = _read("components/JobDashboard.jsx")
    assert re.search(r"<PicksScreen\b[^>]*onOpenJob=\{openJob\}", dashboard, re.S)


def test_bottom_navigation_has_a_column_for_every_tab():
    tabs = len(re.findall(r"^  \{ id: '", _read("constants/navigation.js"), re.M))
    assert f"grid-cols-{tabs} " in _read("components/layout/Navigation.jsx")
