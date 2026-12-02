"""
T23: console.error(..., err) בדשבורד הדפיס את אובייקט השגיאה של axios כמו שהוא, כולל config.data
(גוף הבקשה: טקסט משרה, קורות חיים, הקשר אישי) ו-config.headers (Authorization עם הטוקן).
זה המשך של F16 (T12a), שטיפל רק ב-interceptors של taskService.js.

אחרי התיקון כל קריאה ל-console מקבלת describeError(err) (dashboard/src/utils/errorLog.js): method,
נתיב בלי query, status או network ו-detail קצר. הלוגיקה נבדקת ב-Node (tests/js/error_log.test.mjs).
כאן: הרצת הבדיקות האלה, ובדיקה מבנית על כל dashboard/src שאף קריאה ל-console לא מעבירה אובייקט
שגיאה כמו שהוא. החריג היחיד: הלוגים המפורטים בתוך `if (import.meta.env.DEV)` ב-taskService.js,
שנמחקים מה-bundle של הייצור (נבדק ב-test_dashboard_prod_logging.py).

הסורק (סבב ביקורת 1):
- קודם "ממסך" את הקוד: תוכן מחרוזות, טקסט של template, regex literals והערות הופכים לרווחים (באותו
  אורך, כך שמספרי השורות נשמרים). קוד בתוך `${...}` נשאר קוד.
- console.x שמועבר כ-callback (`.catch(console.error)`) נפסל: הוא מקבל את השגיאה כמו שהיא.
- ארגומנט עם JSON.stringify( או .toJSON( נפסל: AxiosError.toJSON כולל את config.data וה-headers.
- שמות השגיאה נאספים מכל קובץ (`catch (X)`, `.catch((X) =>`, `.catch(X =>`), בנוסף ל-err/error/e/reason.
  ארגומנט שמשתמש בשם כזה מחוץ ל-describeError(...) נפסל, חוץ משדות שטוחים (SAFE_CHAINS).
- שרשרת עם .reason/.config/.request/.response/.headers נפסלת מכל שורש (למשל result.reason).
- בדיקת עקביות: מספר ה-console בקוד הממוסך שווה למספר שנמצא בסריקה נאיבית (אחרי הסרת הערות).
  כך מרכאה תועה (למשל ה-regex `we'?re` ב-jobView.js, או קו"ח בטקסט JSX) לא מסתירה קריאה.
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

CONSOLE_REF = re.compile(r"(?<![\w$.])console\s*\.\s*([\w$]+)")

# שמות שתמיד נחשבים לשגיאה, גם אם לא נאספו מ-catch בקובץ
MIN_ERROR_NAMES = frozenset({"err", "error", "e", "reason"})
# שדות "שטוחים" של שגיאה שמותר להדפיס. config.url/config.method: שורת הייצור של T12a ב-taskService.js
# (`API error: METHOD url -> status`). הקישור של המשרה עובר שם ב-params, לא ב-url.
SAFE_CHAINS = frozenset({
    ".message", ".name", ".code", ".status", ".response.status", ".config.url", ".config.method",
})
# חלקים של שגיאת axios שמכילים את גוף הבקשה, headers או גוף התשובה, מכל שורש
RAW_PARTS = frozenset({"reason", "config", "request", "response", "headers", "toJSON"})

CATCH_PARAM = re.compile(r"\bcatch\s*\(\s*([\w$]+)\s*\)")
PROMISE_CATCH_PARAM = re.compile(r"\.\s*catch\s*\(\s*(?:\(\s*([\w$]+)\s*\)|([\w$]+))\s*=>")
CHAIN = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)((?:\s*\??\.\s*[\w$]+)*)")
STRINGIFY = re.compile(r"\bJSON\s*\.\s*stringify\s*\(|\.\s*toJSON\s*\(")

# תו או מילה שאחריהם `/` פותח regex literal (ולא חילוק)
_REGEX_PREV = set("(,=:[!&|?{};+-*%<>~^")
_REGEX_KEYWORDS = frozenset({
    "return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void", "throw", "yield", "await",
})


def _mask(src: str) -> str:
    """
    אותו טקסט באותו אורך, כשתוכן מחרוזות, טקסט של template, regex literals והערות הם רווחים
    (ירידות שורה נשמרות). קוד בתוך `${...}` נשאר. מחרוזת או regex לא נמשכים מעבר לסוף השורה,
    כדי שמרכאה תועה (טקסט JSX) תפגע לכל היותר בשורה אחת - ובדיקת העקביות תתפוס את זה.
    """
    out = list(src)
    n = len(src)

    def blank(a: int, b: int) -> None:
        for k in range(a, min(b, n)):
            if out[k] != "\n":
                out[k] = " "

    def line_literal(i: int, quote: str) -> int:
        j = i + 1
        while j < n and src[j] != "\n":
            if src[j] == "\\":
                j += 2
                continue
            if src[j] == quote:
                blank(i + 1, j)
                return j + 1
            j += 1
        blank(i + 1, j)
        return j

    def regex_literal(i: int) -> int:
        j, in_class = i + 1, False
        while j < n and src[j] != "\n":
            c = src[j]
            if c == "\\":
                j += 2
                continue
            if c == "[":
                in_class = True
            elif c == "]":
                in_class = False
            elif c == "/" and not in_class:
                blank(i + 1, j)
                j += 1
                while j < n and src[j].isalpha():
                    j += 1
                return j
            j += 1
        blank(i + 1, j)
        return j

    def template(i: int) -> int:
        start = i
        while i < n:
            c = src[i]
            if c == "\\":
                i += 2
                continue
            if c == "`":
                blank(start, i)
                return i + 1
            if c == "$" and src.startswith("{", i + 1):
                blank(start, i)
                i = code(i + 2, nested=True)
                start = i
                continue
            i += 1
        blank(start, n)
        return n

    def code(i: int, nested: bool = False) -> int:
        depth, prev = 0, ""
        while i < n:
            c = src[i]
            if c in "'\"":
                i, prev = line_literal(i, c), "lit"
                continue
            if c == "`":
                i, prev = template(i + 1), "lit"
                continue
            if src.startswith("//", i):
                j = src.find("\n", i)
                j = n if j == -1 else j
                blank(i, j)
                i = j
                continue
            if src.startswith("/*", i):
                j = src.find("*/", i + 2)
                j = n if j == -1 else j + 2
                blank(i, j)
                i = j
                continue
            if c == "/":
                if prev == "" or prev in _REGEX_PREV or prev in _REGEX_KEYWORDS:
                    i, prev = regex_literal(i), "lit"
                else:
                    i, prev = i + 1, "/"
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                if nested and depth == 0:
                    return i + 1
                depth -= 1
            if c.isspace():
                i += 1
                continue
            if c.isalnum() or c in "_$":
                j = i
                while j < n and (src[j].isalnum() or src[j] in "_$"):
                    j += 1
                i, prev = j, src[i:j]
                continue
            i, prev = i + 1, c
        return n

    code(0)
    return "".join(out)


def _naive_console_count(src: str) -> int:
    """כמה console.x יש בקובץ, בסריקה "טיפשה": מוחקים /* */ ו-// בתחילת שורה או אחרי רווח/;{}),."""
    s = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    s = "\n".join(re.sub(r"(?:^|(?<=[\s;{}),]))//.*$", "", line) for line in s.split("\n"))
    return len(CONSOLE_REF.findall(s))


def _matching(masked: str, open_idx: int) -> int | None:
    """אינדקס הסוגר שסוגר את open_idx בקוד הממוסך, או None."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    stack = []
    for k in range(open_idx, len(masked)):
        c = masked[k]
        if c in pairs:
            stack.append(pairs[c])
        elif c in ")]}":
            if not stack or stack.pop() != c:
                return None
            if not stack:
                return k
    return None


def _split_args(masked: str, open_idx: int, close_idx: int) -> list[str]:
    args, depth, start = [], 0, open_idx + 1
    for k in range(open_idx + 1, close_idx):
        c = masked[k]
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
        elif c == "," and depth == 0:
            args.append(masked[start:k])
            start = k + 1
    args.append(masked[start:close_idx])
    return [a for a in args if a.strip()]


def _without_describe_error(arg: str) -> str:
    """מוחק את הקריאות describeError(...) (עם הארגומנטים שלהן) מארגומנט ממוסך."""
    while True:
        m = re.search(r"\bdescribeError\s*\(", arg)
        if not m:
            return arg
        close = _matching(arg, m.end() - 1)
        if close is None:
            return arg
        arg = arg[: m.start()] + " " * (close + 1 - m.start()) + arg[close + 1 :]


def _normalize_chain(chain: str) -> str:
    chain = re.sub(r"[\s?]", "", chain)
    while True:
        stripped = re.sub(r"\.(?:toUpperCase|toLowerCase)$", "", chain)
        if stripped == chain:
            return chain
        chain = stripped


def _arg_problem(arg: str, names: frozenset) -> str | None:
    """למה הארגומנט (ממוסך) מדפיס שגיאה כמו שהיא, או None."""
    if STRINGIFY.search(arg):
        return "JSON.stringify / toJSON"
    code = _without_describe_error(arg).replace("...", "   ")
    for m in CHAIN.finditer(code):
        root, chain = m.group(1), _normalize_chain(m.group(2))
        before = code[: m.start()].rstrip()
        if re.match(r"\s*:", code[m.end():]) and (not before or before[-1] in "{,"):
            continue  # מפתח באובייקט: { error: ... }
        if root in names:
            if chain not in SAFE_CHAINS:
                return f"{root}{chain}"
        elif RAW_PARTS & set(chain.split(".")):
            return f"{root}{chain}"
    return None


def _error_names(masked: str) -> frozenset:
    names = set(MIN_ERROR_NAMES)
    names.update(m.group(1) for m in CATCH_PARAM.finditer(masked))
    names.update(m.group(1) or m.group(2) for m in PROMISE_CATCH_PARAM.finditer(masked))
    return frozenset(names)


def _blank_dev_block(masked: str) -> str:
    """הבלוק `if (import.meta.env.DEV) { ... }` (הלוגים המפורטים, רק ב-vite dev) הופך לרווחים."""
    m = re.search(r"if\s*\(\s*import\.meta\.env\.DEV\s*\)\s*\{", masked)
    assert m, "DEV-only logging block not found in taskService.js"
    close = _matching(masked, m.end() - 1)
    assert close is not None, "unbalanced DEV block in taskService.js"
    return masked[: m.start()] + re.sub(r"[^\n]", " ", masked[m.start() : close + 1]) + masked[close + 1 :]


def _scan(src: str, *, skip_dev_block: bool = False) -> tuple[list[str], int]:
    """(הבעיות, מספר ההפניות ל-console שנסרקו). src הוא הקוד המקורי."""
    masked = _mask(src)
    if skip_dev_block:
        masked = _blank_dev_block(masked)
    names = _error_names(masked)
    bad, seen = [], 0
    for m in CONSOLE_REF.finditer(masked):
        seen += 1
        line = masked.count("\n", 0, m.start()) + 1
        call = re.match(r"\s*\(", masked[m.end():])
        if not call:
            bad.append(f"line {line}: console.{m.group(1)} passed as a callback (gets the raw error)")
            continue
        open_idx = m.end() + call.end() - 1
        close = _matching(masked, open_idx)
        if close is None:
            bad.append(f"line {line}: could not parse the arguments of console.{m.group(1)}(")
            continue
        for arg in _split_args(masked, open_idx, close):
            problem = _arg_problem(arg, names)
            if problem:
                snippet = " ".join(src[m.start() : close + 1].split())
                bad.append(f"line {line}: {problem}: {snippet}")
                break
    return bad, seen


def _raw_error_logs(src: str) -> list[str]:
    return _scan(src)[0]


def _sources():
    for path in sorted(DASHBOARD_SRC.rglob("*")):
        if path.suffix in (".js", ".jsx") and path.is_file():
            yield path, path.relative_to(ROOT).as_posix(), path.read_text(encoding="utf-8")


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
    """הבדיקה המבנית עצמה: תופסת את הדפוסים שהיו בקוד ואת העקיפות שלהם, ולא את מה שמותר."""
    flagged = [
        "console.error('Update Failed:', err);",
        "console.error(err);",
        "console.error('❌ Error in handleActionWrapper:', e);",
        "console.error(`Error saving profile ${key}:`, result.reason);",
        "console.error('Error loading profile:', error);",
        "console.warn('x', error.response?.data);",
        "console.log(err.config);",
        "console.error('x', err.response.data.detail);",
        "console.error(`failed: ${err}`);",
        "console.error('x', { err });",
        # console כ-callback מקבל את השגיאה כמו שהיא
        "taskService.getJobs().catch(console.error);",
        "p.then(ok, console.warn);",
        "const log = console.error;",
        # AxiosError.toJSON כולל config.data ו-headers
        "console.error('x', JSON.stringify(err));",
        "console.error(`x ${JSON.stringify(data)}`);",
        "console.error('x', failure.toJSON());",
        "console.error('x', JSON.stringify(describeError(err)));",
        # שם השגיאה נאסף מ-catch בקובץ
        "try { a(); } catch (failure) { console.error('Save failed', failure); }",
        "p.catch((boom) => { console.error('x', boom); });",
        "p.catch(oops => console.warn('x', { detail: oops }));",
        "try { a(); } catch (ex) { console.error(`x ${ex.response?.data}`); }",
        # מרכאה תועה ב-regex לא מסתירה את הקריאה שאחריה
        "const R = /we'?re hiring/iu;\nconsole.error(err);",
    ]
    allowed = [
        "console.error('Update Failed:', describeError(err));",
        "console.error(`Error saving profile ${key}: ${describeError(result.reason)}`);",
        "console.error(`API error: ${method} ${error.config?.url ?? '?'} -> ${status}`);",
        "console.error('x', err.message);",
        "console.log('✅ Action completed successfully');",
        "console.error('a, b (c)', describeError(e), 'd');",
        "console.error('error: e, err, reason', describeError(x));",
        "try { a(); } catch (failure) { console.error('x', describeError(failure)); }",
        "p.catch((boom) => console.error('x', { error: describeError(boom), status: boom.status }));",
        "// console.error(..., err)\n/* console.log(e) */",
        "const u = 'http://x'; // console.error(err)\nconsole.log('done');",
    ]
    for snippet in flagged:
        assert _raw_error_logs(snippet), snippet
    for snippet in allowed:
        assert not _raw_error_logs(snippet), (snippet, _raw_error_logs(snippet))


def test_consistency_check_catches_a_hidden_call():
    """טקסט JSX עם מרשאים (קו"ח) "פותח מחרוזת" עד סוף השורה; בדיקת העקביות תופסת את הקריאה שהוסתרה."""
    src = '<p>קו"ח</p>{console.error(err)}\n'
    assert _scan(src)[1] != _naive_console_count(src)


def test_dev_block_is_the_only_exception():
    """בלי החריג, הבדיקה הייתה תופסת את הלוגים המפורטים של ה-DEV: היא באמת רצה על taskService."""
    src = TASK_SERVICE.read_text(encoding="utf-8")
    assert _raw_error_logs(src), "expected the DEV block to contain detailed logs"
    assert not _scan(src, skip_dev_block=True)[0]


def test_scanner_sees_every_console_reference():
    """אותו מספר console.x בסורק ובסריקה הנאיבית, בכל קובץ: שום מחרוזת או regex לא "בלעו" קריאה."""
    total, mismatched = 0, []
    for _, rel, src in _sources():
        seen, naive = _scan(src)[1], _naive_console_count(src)
        total += naive
        if seen != naive:
            mismatched.append(f"{rel}: scanner saw {seen}, naive count {naive}")
    assert total >= 10, f"found only {total} console references - is dashboard/src there?"
    assert not mismatched, "\n".join(mismatched)


def test_no_console_call_passes_an_error_object():
    bad = []
    for path, rel, src in _sources():
        bad += [f"{rel} {b}" for b in _scan(src, skip_dev_block=path == TASK_SERVICE)[0]]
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
