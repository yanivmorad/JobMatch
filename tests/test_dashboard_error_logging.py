"""
T23: console.error(..., err) בדשבורד הדפיס את אובייקט השגיאה של axios כמו שהוא, כולל config.data
(גוף הבקשה: טקסט משרה, קורות חיים, הקשר אישי) ו-config.headers (Authorization עם הטוקן).
זה המשך של F16 (T12a), שטיפל רק ב-interceptors של taskService.js.

אחרי התיקון כל קריאה ל-console מקבלת describeError(err) (dashboard/src/utils/errorLog.js): method,
נתיב בלי query, status או network ו-detail קצר. הלוגיקה נבדקת ב-Node (tests/js/error_log.test.mjs).
כאן: הרצת הבדיקות האלה, ובדיקה מבנית על כל dashboard/src שאף קריאה ל-console לא מעבירה אובייקט
שגיאה כמו שהוא. החריג היחיד: הלוגים המפורטים בתוך `if (import.meta.env.DEV)` ב-taskService.js,
שנמחקים מה-bundle של הייצור (נבדק ב-test_dashboard_prod_logging.py).
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DASHBOARD_SRC = ROOT / "dashboard" / "src"
TASK_SERVICE = DASHBOARD_SRC / "services" / "taskService.js"
JS_TESTS = Path(__file__).resolve().parent / "js" / "error_log.test.mjs"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")

CONSOLE_CALL = re.compile(r"\bconsole\.(?:log|error|warn|info|debug|trace|dir|table)\s*\(")

# ארגומנט שהוא אובייקט שגיאה (או חלק ממנו) כמו שהוא: err / error / e / reason, או שרשרת שלהם
# (err.response.data, result.reason, error.config?.headers). מותר רק סוף "שטוח": message/status/code/name.
_CHAIN = r"[\w$]+(?:\??\.[\w$]+)*"
ERROR_ROOT = re.compile(rf"^(?:err|error|e|reason)(?:\??\.[\w$]+)*$")
ERROR_PART = re.compile(
    rf"^{_CHAIN}\??\.(?:reason|config|request|response|headers)(?:\??\.[\w$]+)*$"
)
FLAT_END = re.compile(r"\??\.(?:message|status|code|name)$")


def _skip_string(src: str, i: int) -> int:
    """i מצביע על מרכאה פותחת; מחזיר את האינדקס שאחרי המרכאה הסוגרת."""
    quote = src[i]
    i += 1
    while i < len(src):
        if src[i] == "\\":
            i += 2
            continue
        if src[i] == quote:
            return i + 1
        i += 1
    return i


def _call_args(src: str, open_paren: int) -> list[str]:
    """הארגומנטים ברמה העליונה של הקריאה שהסוגר שלה ב-open_paren (מספיק לבדיקה מבנית)."""
    args, depth, start, i = [], 0, open_paren + 1, open_paren + 1
    while i < len(src):
        ch = src[i]
        if ch in "'\"`":
            i = _skip_string(src, i)
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                args.append(src[start:i].strip())
                break
            depth -= 1
        elif ch == "," and depth == 0:
            args.append(src[start:i].strip())
            start = i + 1
        i += 1
    return [a for a in args if a]


def _is_raw_error(arg: str) -> bool:
    if ERROR_ROOT.match(arg) or ERROR_PART.match(arg):
        return not FLAT_END.search(arg)
    return False


def _strip_comments(src: str) -> str:
    """מוחק הערות // ו-/* */ (בהערות מותר לכתוב console.error(..., err)), ושומר על מספרי השורות."""
    out, i = [], 0
    while i < len(src):
        ch = src[i]
        if ch in "'\"`":
            j = _skip_string(src, i)
            out.append(src[i:j])
            i = j
        elif src.startswith("//", i):
            j = src.find("\n", i)
            i = len(src) if j == -1 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = len(src) if j == -1 else j + 2
            out.append("\n" * src.count("\n", i, j))
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _strip_dev_block(src: str) -> str:
    """מוחק את הבלוק `if (import.meta.env.DEV) { ... }` (הלוגים המפורטים, רק ב-vite dev)."""
    m = re.search(r"if \(import\.meta\.env\.DEV\) \{", src)
    assert m, "DEV-only logging block not found in taskService.js"
    depth, i = 0, m.end() - 1
    while i < len(src):
        ch = src[i]
        if ch in "'\"`":
            i = _skip_string(src, i)
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[: m.start()] + src[i + 1 :]
        i += 1
    raise AssertionError("unbalanced DEV block in taskService.js")


def _raw_error_logs(src: str) -> list[str]:
    bad = []
    for m in CONSOLE_CALL.finditer(src):
        args = _call_args(src, m.end() - 1)
        if any(_is_raw_error(a) for a in args):
            line = src.count("\n", 0, m.start()) + 1
            bad.append(f"line {line}: {m.group(0)}{', '.join(args)})")
    return bad


def _sources():
    for path in sorted(DASHBOARD_SRC.rglob("*")):
        if path.suffix in (".js", ".jsx") and path.is_file():
            src = _strip_comments(path.read_text(encoding="utf-8"))
            if path == TASK_SERVICE:
                src = _strip_dev_block(src)
            yield path.relative_to(ROOT).as_posix(), src


@needs_node
def test_error_log_helper_in_node():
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
    assert passed >= 11, proc.stdout


def test_scanner_flags_raw_errors_and_allows_descriptions():
    """הבדיקה המבנית עצמה: תופסת את הדפוסים שהיו בקוד, ולא את מה שמותר."""
    flagged = [
        "console.error('Update Failed:', err);",
        "console.error(err);",
        "console.error('❌ Error in handleActionWrapper:', e);",
        "console.error(`Error saving profile ${key}:`, result.reason);",
        "console.error('Error loading profile:', error);",
        "console.warn('x', error.response?.data);",
        "console.log(err.config);",
        "console.error('x', err.response.data.detail);",
    ]
    allowed = [
        "console.error('Update Failed:', describeError(err));",
        "console.error(`Error saving profile ${key}: ${describeError(result.reason)}`);",
        "console.error(`API error: ${method} ${error.config?.url ?? '?'} -> ${status}`);",
        "console.error('x', err.message);",
        "console.log('✅ Action completed successfully');",
        "console.error('a, b (c)', describeError(e), 'd');",
    ]
    for snippet in flagged:
        assert _raw_error_logs(snippet), snippet
    for snippet in allowed:
        assert not _raw_error_logs(snippet), snippet
    # הערה שמתארת את הבאג אינה קריאה, אבל קוד אחרי הערה כן נסרק
    assert not _raw_error_logs(_strip_comments("// console.error(..., err)\n/* console.log(e) */"))
    assert _raw_error_logs(_strip_comments("const u = 'http://x'; // c\nconsole.error(err);"))


def test_dev_block_is_the_only_exception():
    """בלי החריג, הבדיקה הייתה תופסת את הלוגים המפורטים של ה-DEV: היא באמת רצה על taskService."""
    src = TASK_SERVICE.read_text(encoding="utf-8")
    assert _raw_error_logs(src), "expected the DEV block to contain detailed logs"
    assert not _raw_error_logs(_strip_dev_block(src))


def test_no_console_call_passes_an_error_object():
    total, bad = 0, []
    for rel, src in _sources():
        total += len(CONSOLE_CALL.findall(src))
        bad += [f"{rel} {b}" for b in _raw_error_logs(src)]
    assert total >= 10, f"scanned only {total} console calls - is dashboard/src there?"
    assert not bad, "console call with a raw error object (use describeError):\n" + "\n".join(bad)


def test_call_sites_use_describe_error():
    """הקבצים שהדפיסו את השגיאה כמו שהיא עוברים דרך העזר."""
    for rel in (
        "components/JobDashboard.jsx",
        "components/screens/ProfileScreen.jsx",
        "components/screens/profileSave.js",
        "hooks/useJobActions.js",
    ):
        src = (DASHBOARD_SRC / rel).read_text(encoding="utf-8")
        assert "describeError(" in src, rel
        assert re.search(r"import \{[^}]*\bdescribeError\b[^}]*\} from '[./]+/utils/errorLog(\.js)?'", src), rel
