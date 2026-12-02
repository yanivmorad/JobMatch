"""
T21 / F20, F21: הבדיקות הרמטיות.
F20: conftest ו-postgres.py טענו את ה-.env האמיתי (גם מתוך worktree, שה-.env של ה-checkout הראשי מעליו),
     ולכן בתוך בדיקה היו המפתחות האמיתיים, ובדיקה בלי fixture db שהגיעה ל-get_pool התחברה ל-DB האמיתי (פורט 1212).
F21: בדיקות של הסורק יצאו לרשת האמיתית (requests.Session אמיתי מול careers.example.com).
"""
import os
import socket
from urllib.parse import urlsplit

import dotenv
import pytest
import requests

from conftest import NO_DB_DSN, TEST_DSN, _assert_disposable
from db import postgres

REAL_SECRETS = ("GEMINI_API_KEY", "JINA_API_KEY", "HIRE_ME_TECH_TOKEN", "API_TOKEN")
REAL_DB_PORT = 1212


def _target(kwargs: dict) -> tuple:
    if "dsn" in kwargs:
        parts = urlsplit(kwargs["dsn"])
        return parts.hostname, parts.port or 5432
    return kwargs["host"], kwargs["port"]


@pytest.mark.parametrize("key", REAL_SECRETS)
def test_real_secrets_are_not_visible_inside_a_test(key):
    assert os.getenv(key) is None, f"{key} leaked into the test environment (from .env or the shell)"


def test_loading_dotenv_inside_a_test_does_not_bring_the_secrets_back():
    """מודול ב-src שמיובא באמצע בדיקה קורא load_dotenv(): זה לא מחזיר את המפתחות האמיתיים."""
    dotenv.load_dotenv()
    assert all(os.getenv(key) is None for key in REAL_SECRETS)


def test_db_connection_cannot_reach_the_real_db():
    """
    בלי fixture db אין DB בכלל, גם כשיש TEST_DATABASE_URL: בדיקה ששכחה את ה-fixture לא מקבלת בשקט את
    DB הבדיקות (עם שאריות ו-_pool גלובלי מ-event loop אחר). כתובת loopback בפורט סגור.
    """
    host, port = _target(postgres._connect_kwargs())
    assert port != REAL_DB_PORT
    assert os.environ["DATABASE_URL"] == NO_DB_DSN
    assert (host, port) == ("127.0.0.1", 1)


@pytest.mark.db
async def test_only_the_db_fixture_points_at_the_test_db(db):
    assert os.environ["DATABASE_URL"] == TEST_DSN


def test_profile_sources_are_isolated_from_the_real_data_dir():
    """
    get_profile מאתחל DB ריק מ-RESUME_TEXT / קובץ / Secret File / data/. בלי בידוד, בדיקה שהגיעה ל-get_profile
    (למשל test_message_to_score) העתיקה את ההקשר האישי האמיתי מ-data/ של ה-checkout ל-DB הבדיקות.
    """
    from services import file_utils, profile_service

    for key in ("RESUME_TEXT", "PERSONAL_CONTEXT_TEXT", "RESUME_FILE", "PERSONAL_CONTEXT_FILE"):
        assert os.getenv(key) is None, key
    data_dir = os.path.normcase(os.path.abspath(file_utils.DATA_DIR))
    for path in (profile_service.RESUME_PATH, profile_service.CONTEXT_PATH):
        assert not os.path.normcase(os.path.abspath(path)).startswith(data_dir), path
    assert profile_service.SECRETS_DIR != "/etc/secrets"
    assert profile_service._initial_content("resume") is None
    assert profile_service._initial_content("context") is None


@pytest.mark.parametrize("dsn", [
    "postgresql://u:p@127.0.0.1:1212/jobmatch_test",  # פורט ה-DB האמיתי, גם עם "test" בשם
    "postgresql://u:p@localhost:1212/test",
    "postgresql://u:p@127.0.0.1:5434/jobmatch",  # בלי "test" בשם
])
def test_assert_disposable_refuses_the_real_db(dsn):
    with pytest.raises(RuntimeError):
        _assert_disposable(dsn)


def test_assert_disposable_accepts_a_test_db():
    _assert_disposable("postgresql://jobmatch:jobmatch@127.0.0.1:5434/jobmatch_test_t11")


def test_a_test_can_still_set_its_own_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-for-tests")
    assert os.getenv("GEMINI_API_KEY") == "fake-key-for-tests"


def test_outbound_connection_is_blocked_with_a_clear_message(_network_guard):
    with pytest.raises(Exception, match="network access is blocked in tests"):
        requests.get("http://careers.example.com/jobs/1", timeout=2)
    assert _network_guard.attempts  # נרשם, וה-fixture היה מכשיל את הבדיקה גם אם הקוד בלע את השגיאה
    _network_guard.attempts.clear()


def test_raw_socket_to_a_public_ip_is_blocked(_network_guard):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s, \
            pytest.raises(Exception, match="network access is blocked in tests"):
        s.connect(("93.184.215.14", 80))
    _network_guard.attempts.clear()


def test_loopback_is_still_allowed(_network_guard):
    """בדיקות ה-DB רצות מול 127.0.0.1:5434, ולכן loopback מותר."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        with socket.create_connection(server.getsockname(), timeout=2):
            pass
    assert _network_guard.attempts == []
