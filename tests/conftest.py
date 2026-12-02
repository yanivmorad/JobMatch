import ipaddress
import os
import socket
from urllib.parse import urlparse

import asyncpg
import pytest
from dotenv import dotenv_values, find_dotenv

# TEST_DATABASE_URL יכול להגיע מהסביבה או מ-.env. מה-.env קוראים רק אותו, בלי לטעון את הקובץ לסביבה:
# מתוך worktree ה-.env שנמצא הוא של ה-checkout הראשי, עם המפתחות האמיתיים וה-DB האמיתי (F20).
_dotenv_path = find_dotenv()
TEST_DSN = (
    os.getenv("TEST_DATABASE_URL")
    or (dotenv_values(_dotenv_path).get("TEST_DATABASE_URL") if _dotenv_path else None)
    or ""
).strip() or None

# כל load_dotenv() בהמשך (postgres.py, engine.py, scraper.py, resolvers.py בזמן import) הופך ל-no-op.
# נקבע כבר כאן, לפני שקובצי הבדיקה מייבאים את src, ועובר גם לתהליכי-בן (tests/js, קובצי bat).
os.environ["PYTHON_DOTENV_DISABLED"] = "1"

# מפתחות לשירותים בתשלום / במכסה ופרטי ה-DB האמיתי. בדיקה שצריכה מפתח מגדירה ערך מזויף עם monkeypatch.
_SECRET_VARS = ("GEMINI_API_KEY", "JINA_API_KEY", "HIRE_ME_TECH_TOKEN", "API_TOKEN")
_SECRET_SUFFIXES = ("_API_KEY", "_TOKEN", "_SECRET", "_PASSWORD")
_REAL_DB_VARS = ("PG_HOST", "PG_PORT", "PG_USER", "PG_PASSWORD", "PG_DB")
# בדיקה בלי fixture db: loopback בפורט סגור. חיבור נכשל מיד, ולעולם לא מגיע ל-DB אמיתי.
NO_DB_DSN = "postgresql://no_db:no_db@127.0.0.1:1/no_db_in_unit_tests"
REAL_DB_PORT = 1212  # ה-DB האמיתי המקומי (כלל 1 ב-AGENTS.md)
_PROFILE_VARS = ("RESUME_TEXT", "PERSONAL_CONTEXT_TEXT", "RESUME_FILE", "PERSONAL_CONTEXT_FILE")


def _is_disposable(dsn: str) -> bool:
    """רק DB ששמו מכיל 'test', ולעולם לא בפורט של ה-DB האמיתי (גם אם יש 'test' בשם)."""
    parsed = urlparse(dsn)
    try:
        port = parsed.port
    except ValueError:
        return False
    return "test" in parsed.path.lstrip("/").lower() and port != REAL_DB_PORT


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch):
    """
    F20: כל בדיקה רצה בלי המפתחות האמיתיים ובלי דרך ל-DB האמיתי (פורט 1212).
    DATABASE_URL גובר על PG_* (postgres._connect_kwargs), ולכן מציבים אותו תמיד לכתובת שאין בה DB.
    רק fixture empty_db / db מצביע על DB הבדיקות: בדיקה ששכחה אותו נכשלת, ולא מקבלת בשקט DB עם
    שאריות ו-_pool גלובלי מ-event loop של בדיקה אחרת.
    """
    for key in list(os.environ):
        if (key in _SECRET_VARS or key in _REAL_DB_VARS or key in _PROFILE_VARS
                or key.upper().endswith(_SECRET_SUFFIXES)):
            monkeypatch.delenv(key)
    monkeypatch.setenv("DATABASE_URL", NO_DB_DSN)


@pytest.fixture(autouse=True)
def _isolated_profile(monkeypatch, tmp_path):
    """
    get_profile מאתחל DB ריק מ-RESUME_TEXT / *_FILE / Secret File / data/. בלי זה בדיקה שהגיעה ל-get_profile
    (למשל test_message_to_score) העתיקה את ההקשר האישי האמיתי מ-data/ של ה-checkout ל-DB הבדיקות.
    משתני הסביבה נמחקים ב-_hermetic_env, והנתיבים מפנים לתיקייה ריקה. בדיקה שצריכה קובץ יוצרת אותו שם
    או מחליפה את הנתיב בעצמה (fixture files ב-test_profile_routes).
    """
    from services import profile_service

    empty = tmp_path / "no_profile_files"
    monkeypatch.setattr(profile_service, "RESUME_PATH", str(empty / "resume.txt"))
    monkeypatch.setattr(profile_service, "CONTEXT_PATH", str(empty / "Personal Context.txt"))
    monkeypatch.setattr(profile_service, "SECRETS_DIR", str(empty / "secrets"))


class _NetworkGuard:
    """F21: חוסם חיבור לכל יעד שאינו loopback. כל ניסיון נרשם, והבדיקה נכשלת גם אם הקוד בלע את השגיאה."""

    MESSAGE = "network access is blocked in tests"

    def __init__(self):
        self.attempts = []

    @staticmethod
    def is_local(host) -> bool:
        if host is None:
            return True
        if isinstance(host, bytes):
            host = host.decode(errors="replace")
        host = str(host).strip("[]").rstrip(".").lower()
        if host in ("", "localhost") or host.endswith(".localhost"):
            return True
        try:
            ip = ipaddress.ip_address(host.split("%")[0])
        except ValueError:
            return False
        return ip.is_loopback or ip.is_unspecified

    def check(self, host, port=None):
        if self.is_local(host):
            return
        self.attempts.append(f"{host}:{port}")
        raise RuntimeError(
            f"{self.MESSAGE}: tried to connect to {host}:{port}. "
            "Use a fake (session / transport / monkeypatch) instead of the real service."
        )


@pytest.fixture(autouse=True)
def _network_guard(monkeypatch):
    """
    requests / urllib3 / httpx מגיעים ל-socket.connect, ו-asyncio (aiohttp, asyncpg) עובר ב-getaddrinfo
    לכל שם מארח. חיבור ל-127.0.0.1 (DB הבדיקות ב-5434) מותר. תהליכי-בן (tests/js) לא מושפעים.
    מגבלות ידועות (השומר הוא רשת ביטחון, לא תחליף ל-fake):
    - ב-Windows, ה-Proactor loop של asyncio מתחבר ב-ConnectEx ולא ב-socket.connect, ולכתובת IP מספרית
      הוא גם לא קורא ל-getaddrinfo. חיבור async ישיר ל-IP ציבורי עובר בלי שהשומר יראה אותו.
    - ב-Python 3.10, ipaddress לא מחשיב IPv4-mapped loopback (::ffff:127.0.0.1) כ-loopback, ולכן כתובת
      כזו נחסמת למרות שהיא מקומית.
    """
    guard = _NetworkGuard()
    real_connect, real_connect_ex, real_getaddrinfo = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def _host_port(address):
        return (address[0], address[1]) if isinstance(address, tuple) and len(address) >= 2 else (None, None)

    def connect(self, address):
        guard.check(*_host_port(address))
        return real_connect(self, address)

    def connect_ex(self, address):
        guard.check(*_host_port(address))
        return real_connect_ex(self, address)

    def getaddrinfo(host, port, *args, **kwargs):
        guard.check(host, port)
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    yield guard
    if guard.attempts:
        pytest.fail(f"{_NetworkGuard.MESSAGE}; this test tried to reach: {', '.join(guard.attempts)}")


@pytest.fixture(autouse=True)
def _no_real_bots(monkeypatch):
    """
    WHATSAPP_* / TELEGRAM_* מהסביבה (ופעם גם מה-.env) היו מעלים notifier_worker אמיתי בבדיקה ששולחת
    הודעות אמיתיות. רק fixture מפורש (wa_env, tg_env) מגדיר אותם.
    """
    for key in list(os.environ):
        if key.startswith(("WHATSAPP_", "TELEGRAM_")) or key == "RENDER_EXTERNAL_URL":
            monkeypatch.delenv(key)


def _assert_disposable(dsn: str):
    """הגנה: הבדיקות מוחקות את כל הסכמה, לכן מותר רק DB ששמו מכיל 'test', ולא בפורט 1212."""
    parsed = urlparse(dsn)
    if not _is_disposable(dsn):
        raise RuntimeError(
            "TEST_DATABASE_URL must point to a disposable DB whose name contains 'test' and not to "
            f"port {REAL_DB_PORT} (got '{parsed.netloc.rsplit('@', 1)[-1]}{parsed.path}')"
        )


@pytest.fixture
async def empty_db(monkeypatch):
    """
    DB ריק לגמרי (DROP SCHEMA public) + pool חדש שמצביע עליו.
    מדלג אם לא הוגדר TEST_DATABASE_URL.
    """
    if not TEST_DSN:
        pytest.skip("TEST_DATABASE_URL not set")
    _assert_disposable(TEST_DSN)

    conn = await asyncpg.connect(TEST_DSN)
    try:
        await conn.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    finally:
        await conn.close()

    from db import postgres

    monkeypatch.setenv("DATABASE_URL", TEST_DSN)
    await postgres.close_pool()
    yield TEST_DSN
    await postgres.close_pool()


@pytest.fixture
async def db(empty_db):
    """DB עם סכמה מוכנה."""
    from db.postgres import get_pool

    await get_pool()
    yield empty_db


@pytest.fixture
async def raw_conn(empty_db):
    """חיבור ישיר לבדיקות (מחוץ ל-pool של האפליקציה)."""
    conn = await asyncpg.connect(empty_db)
    yield conn
    await conn.close()
