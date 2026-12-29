"""
T61: המנוע של משרות נבחרות (services/discovery.py) וה-worker שלו, מול DB בדיקות.
הלוחות וה-AI מזויפים (discovery_helpers): שום בדיקה לא יוצאת לרשת.
"""
import asyncio
import json

import pytest
import requests

from db import discovery_repository as repo
from db.jobs_repository import add_new_job, delete_job_by_id, fetch_next_job, find_existing_job, update_manual_job
from discovery_helpers import Analyzer, Boards, Triage, Usage, ai_pool, pass_time, posting, ready, settle, states
from engine import InvalidAIResponse, ModelOverloadedError, ModelUnavailableError, RateLimitError
from services import discovery
from services.job_boards import BoardRef
from workers import worker_manager
from workers.queue_signal import notify
from workers.rate_limiter import AIRateLimiter, ModelPool

pytestmark = pytest.mark.db


async def _jobs(raw_conn):
    return await raw_conn.fetch("SELECT * FROM jobs ORDER BY id")


async def _run(pool=None):
    pool = pool or ai_pool()
    return await discovery.run_discovery(lambda: pool)


# --- הרצה מלאה ---


async def test_a_run_scans_picks_and_queues(db, raw_conn, monkeypatch):
    ids = await ready(raw_conn, "acme", "beta")
    boards = Boards(
        monkeypatch,
        acme=[posting("a1"), posting("a2", "Backend Developer"), posting("a3", "Customer Success Lead", text=None)],
        beta=[posting("b1", "Head of Customer Success", company="beta"), posting("b2", "Customer Success, Berlin",
                                                                              company="beta", location="Berlin", country="DE")],
    )
    triage = Triage(monkeypatch, {"Head of Customer Success": "blocker"})
    usage = Usage()
    assert await _run(ai_pool(usage=usage)) is True

    assert boards.calls == ["acme", "beta"]
    assert len(triage.calls) == usage.count == 1
    # רק מה שתואם את החיפוש נשמר, והחסם נשמר עם הטקסט שלו
    assert await states(raw_conn) == {"a1": ("selected", None), "a3": ("selected", None), "b1": ("skipped", "blocker")}
    assert await raw_conn.fetchval("SELECT reason FROM discovered_postings WHERE external_id = 'b1'") == "נדרשת גרמנית"

    jobs = {j["job_title"]: j for j in await _jobs(raw_conn)}
    full, bare = jobs["Customer Success Manager"], jobs["Customer Success Lead"]
    assert (full["status"], full["source"], full["is_discovery"], full["company"]) == ("WAITING_FOR_AI", "discovery", True, "Acme")
    assert "לקוחות עסקיים" in full["full_description"] and full["agent_apply_approved"] is False
    assert boards.described == ["a3"]  # בלי תיאור: ניסיון אחד להביא אותו, ואז הצינור הרגיל
    assert (bare["status"], bare["full_description"]) == ("PENDING_RESOLVE", None)

    settings = await repo.get_settings()
    assert [settings[f"run_{k}"] for k in ("scanned", "new", "matched", "selected", "error")] == [5, 3, 3, 2, None]
    assert settings["run_finished_at"] and not settings["running"] and settings["selected_today"] == 2
    companies = {c["id"]: c for c in await repo.list_companies()}
    assert (companies[ids["acme"]]["open_count"], companies[ids["acme"]]["matched_count"]) == (3, 2)
    # התיאורים של מה שהוחלט לא נשארים בטבלה
    assert await raw_conn.fetchval("SELECT COUNT(*) FROM discovered_postings WHERE description IS NOT NULL") == 0


async def test_description_fetched_separately_goes_straight_to_ai(db, raw_conn, monkeypatch):
    await ready(raw_conn)
    boards = Boards(monkeypatch, acme=[posting("a1", text=None)])
    boards.texts["a1"] = "Title: x\n\nתיאור מלא"
    triage = Triage(monkeypatch)
    await _run()
    [job] = await _jobs(raw_conn)
    assert (job["status"], job["full_description"]) == ("WAITING_FOR_AI", "Title: x\n\nתיאור מלא")
    assert triage.calls[0]["postings"][0]["description"] == "Title: x\n\nתיאור מלא"


@pytest.mark.parametrize("change", [{"enabled": False}, {"include": []}])
async def test_off_or_without_terms_does_nothing(db, raw_conn, monkeypatch, change):
    await ready(raw_conn)
    await repo.update_settings(change)
    boards, triage = Boards(monkeypatch), Triage(monkeypatch)
    before = await raw_conn.fetchrow("SELECT * FROM discovery_settings")
    assert await _run() is False
    assert boards.calls == triage.calls == []
    assert await raw_conn.fetchrow("SELECT * FROM discovery_settings") == before
    assert await repo.seconds_until_due() is None  # ה-worker ישן עד שינוי, ולא בודק שוב ושוב


async def test_without_active_companies_does_nothing(db, raw_conn, monkeypatch):
    ids = await ready(raw_conn)
    await repo.set_company_active(ids["acme"], False)
    boards = Boards(monkeypatch)
    assert await _run() is False and boards.calls == []


async def test_search_terms_come_from_words_and_chosen_roles(db, raw_conn, monkeypatch):
    await ready(raw_conn, include=[])
    roles = [
        {"title": "הטמעה", "search_terms": ["Implementation"], "evidence": None, "why": "x", "gap": None, "tier": "core", "chance": 50},
        {"title": "מכירות", "search_terms": ["Sales"], "evidence": None, "why": "x", "gap": None, "tier": "stretch", "chance": 20},
    ]
    await repo.save_role_suggestions(roles, "m")
    await repo.update_settings({"roles": ["הטמעה"]})
    await settle(raw_conn)
    Boards(monkeypatch, acme=[posting("a1", "Implementation Manager"), posting("a2", "Sales Manager"), posting("a3")])
    triage = Triage(monkeypatch)
    await _run()
    assert set(await states(raw_conn)) == {"a1"}
    assert [r.title for r in triage.calls[0]["roles"].roles] == ["הטמעה"]


# --- תזמון ונעילה ---


async def test_next_run_only_after_20_hours_or_by_request(db, raw_conn, monkeypatch):
    await ready(raw_conn)
    boards = Boards(monkeypatch, acme=[posting("a1")])
    Triage(monkeypatch)
    assert await _run() is True
    assert await _run() is False
    assert 19.9 * 3600 < await repo.seconds_until_due() <= 20 * 3600

    assert await repo.request_run() == "too_soon"
    await pass_time(raw_conn, 1)
    assert await repo.request_run() is None
    assert await repo.request_run() == "running"  # כבר ממתינה
    assert await repo.seconds_until_due() == 0
    assert await _run() is True and await _run() is False

    await pass_time(raw_conn, 19)
    assert await _run() is False
    await pass_time(raw_conn, 1)
    assert await _run() is True
    assert boards.calls == ["acme"] * 3


async def test_two_runs_at_the_same_time_only_one_works(db, raw_conn, monkeypatch):
    await ready(raw_conn, "acme", "beta")
    boards = Boards(monkeypatch, acme=[posting("a1")], beta=[posting("b1", company="beta")])
    triage = Triage(monkeypatch)
    assert sorted(await asyncio.gather(*(_run() for _ in range(5)))) == [False] * 4 + [True]
    assert boards.calls == ["acme", "beta"] and len(triage.calls) == 1
    assert len(await _jobs(raw_conn)) == 2


async def test_shutdown_in_the_middle_continues_from_the_next_company(db, raw_conn, monkeypatch):
    """כיבוי מסודר (SIGTERM): הנעילה משתחררת, וההפעלה הבאה ממשיכה מיד בלי לסרוק שוב את מי שהספיקה."""
    await ready(raw_conn, "acme", "beta", "gamma")
    boards = Boards(monkeypatch, acme=[posting("a1")], beta=[posting("b1", company="beta")], gamma=[])
    triage = Triage(monkeypatch)
    real = discovery.read_board

    async def cancelled(ref, settings):
        if ref.slug == "beta":
            raise asyncio.CancelledError
        return await real(ref, settings)

    monkeypatch.setattr(discovery, "read_board", cancelled)
    with pytest.raises(asyncio.CancelledError):
        await _run()
    started = (await repo.get_settings())["run_started_at"]
    assert not (await repo.get_settings())["running"] and triage.calls == []

    monkeypatch.setattr(discovery, "read_board", real)
    assert await _run() is True
    assert boards.calls == ["acme", "beta", "gamma"]
    settings = await repo.get_settings()
    assert settings["run_started_at"] == started and settings["run_scanned"] == 2 and settings["run_selected"] == 2
    assert set(await states(raw_conn)) == {"a1", "b1"}


async def test_killed_server_lock_expires_after_30_minutes(db, raw_conn, monkeypatch):
    """השרת נפל בלי לשחרר: אף אחד לא תופס את ההרצה חצי שעה, ואז היא ממשיכה. ההרצה הישנה כבר לא כותבת."""
    ids = await ready(raw_conn, "acme", "beta")
    Boards(monkeypatch, acme=[posting("a1")], beta=[posting("b1", company="beta")])
    Triage(monkeypatch)
    old = (await repo.claim_run())["run_claim"]
    await repo.save_scan(old, ids["acme"], {"platform": "lever", "slug": "acme", "extra": {}}, 1, [])

    assert await _run() is False
    assert 29 * 60 < await repo.seconds_until_due() <= 30 * 60
    assert await repo.request_run() == "running"
    await raw_conn.execute("UPDATE discovery_settings SET run_lock_at = run_lock_at - INTERVAL '31 minutes'")
    assert (await repo.get_settings())["running"] is False
    assert await _run() is True
    assert set(await states(raw_conn)) == {"b1"}  # acme כבר נסרקה בהרצה הזו
    with pytest.raises(repo.RunLost):
        await repo.save_scan(old, ids["acme"], {"platform": "lever", "slug": "acme", "extra": {}}, 1, [])


async def test_turning_off_in_the_middle_stops_before_the_ai(db, raw_conn, monkeypatch):
    await ready(raw_conn, "acme", "beta")
    boards, triage = Boards(monkeypatch, acme=[posting("a1")], beta=[]), Triage(monkeypatch)
    real = discovery.read_board

    async def turned_off(ref, settings):
        await repo.update_settings({"enabled": False})
        return await real(ref, settings)

    monkeypatch.setattr(discovery, "read_board", turned_off)
    assert await _run() is True
    assert boards.calls == ["acme"] and triage.calls == [] and await _jobs(raw_conn) == []
    assert (await repo.get_settings())["running"] is False


@pytest.mark.parametrize("change", ["company", "settings"])
async def test_changes_one_after_the_other_enter_the_first_run_together(db, raw_conn, monkeypatch, change):
    """המיון הוא פעם ביום: בלי ההמתנה ההרצה הראשונה הייתה סוגרת את היום על החברה או המילה הראשונה בלבד."""
    await ready(raw_conn)
    if change == "company":
        await repo.add_company("Beta", {"platform": "lever", "slug": "beta", "extra": {}}, "lever:beta", 0, None, 60)
        await raw_conn.execute("DELETE FROM tracked_companies WHERE board_key = 'lever:beta'")
    else:
        await repo.update_settings({"include": ["Customer Success", "Implementation"]})
    boards = Boards(monkeypatch, acme=[])
    assert await _run() is False
    assert 9 * 60 < await repo.seconds_until_due() <= 10 * 60
    assert await repo.request_run() is None  # המשתמש לא חייב לחכות
    assert await _run() is True and boards.calls == ["acme"]


# --- חברה שנכשלת ---


@pytest.mark.parametrize("failure", ["not_found", "network: ConnectTimeout", ValueError("token=secret-token")])
async def test_failed_company_is_recorded_and_the_rest_continue(db, raw_conn, monkeypatch, caplog, failure):
    ids = await ready(raw_conn, "acme", "beta")
    boards = Boards(monkeypatch, acme=[posting("a1")], beta=[posting("b1", company="beta")])
    Triage(monkeypatch, {"Customer Success Manager": "over_limit"})
    await _run()
    await pass_time(raw_conn, 21)

    boards.boards["acme"] = failure
    await _run()
    companies = {c["id"]: c for c in await repo.list_companies()}
    assert companies[ids["acme"]]["last_error"] and companies[ids["beta"]]["last_error"] is None
    assert companies[ids["acme"]]["last_ok_at"] < companies[ids["beta"]]["last_ok_at"]
    settings = await repo.get_settings()
    assert settings["run_error"] is None and settings["run_finished_at"]
    assert "secret-token" not in caplog.text and "secret-token" not in str(companies)
    # המשרות מהסריקה התקינה האחרונה של acme עוד מועמדות
    assert set(await states(raw_conn)) == {"a1", "b1"}
    claim = settings["run_claim"]
    await raw_conn.execute("UPDATE discovery_settings SET run_lock_at = NOW()")
    assert {c["external_id"] for c in await repo.list_candidates(claim, 40)} == {"a1", "b1"}


async def test_slow_board_does_not_hold_the_run(db, raw_conn, monkeypatch):
    await ready(raw_conn, "acme", "beta")
    Boards(monkeypatch, beta=[posting("b1", company="beta")])
    Triage(monkeypatch)
    fetch = discovery.fetch_board

    def slow(ref, session, **kwargs):
        if ref.slug == "acme":
            import time
            time.sleep(0.5)
        return fetch(ref, session, **kwargs)

    monkeypatch.setattr(discovery, "fetch_board", slow)
    monkeypatch.setattr(discovery, "BOARD_TIMEOUT_SECONDS", 0.1)
    await _run()
    assert set(await states(raw_conn)) == {"b1"}


async def test_refreshed_comeet_token_is_saved(db, raw_conn, monkeypatch):
    await ready(raw_conn)
    Boards(monkeypatch, acme=[])
    fetch = discovery.fetch_board

    def with_token(ref, session, **kwargs):
        ref.extra["token"] = "NEWTOKEN99"
        return fetch(ref, session, **kwargs)

    monkeypatch.setattr(discovery, "fetch_board", with_token)
    await _run()
    assert json.loads(await raw_conn.fetchval("SELECT ref FROM tracked_companies"))["extra"]["token"] == "NEWTOKEN99"


# --- מה נחשב "כבר ראיתי" ---


async def test_changed_link_updates_the_posting_without_a_new_job(db, raw_conn, monkeypatch):
    await ready(raw_conn)
    page = "https://acme.test/careers"
    boards = Boards(monkeypatch, acme=[posting("a1", url=f"{page}?posting_id=a1&v=1")])
    triage = Triage(monkeypatch)
    await _run()
    await pass_time(raw_conn, 25)
    boards.boards["acme"] = [posting("a1", url=f"{page}?v=2")]
    await _run()
    assert len(await _jobs(raw_conn)) == 1 and len(triage.calls) == 1
    assert await raw_conn.fetchval("SELECT url FROM discovered_postings") == f"{page}?v=2"


async def test_postings_that_share_one_page_are_different_jobs(db, raw_conn, monkeypatch):
    """לוח שכל המודעות שלו מפנות לדף אחד: posting_id מבדיל ביניהן, והוא לא יורד בנרמול הקישור."""
    await ready(raw_conn)
    page = "https://acme.test/careers"
    boards = Boards(monkeypatch, acme=[
        posting("a1", url=f"{page}?posting_id=a1"), posting("a2", "Customer Success Lead", url=f"{page}?posting_id=a2", days_ago=2),
    ])
    Triage(monkeypatch)
    await _run()
    assert [j["url"] for j in await _jobs(raw_conn)] == [f"{page}?posting_id=a1", f"{page}?posting_id=a2"]

    # נשארת מודעה אחת בכל פעם, ולכן הקישור בלי סיומת. a3 ו-a4 הן משרות שונות, לא כפילות זו של זו
    for new_id in ("a3", "a4"):
        await pass_time(raw_conn, 25)
        boards.boards["acme"] = [posting(new_id, "Customer Success Specialist", url=page)]
        await _run()
    assert [j["url"] for j in await _jobs(raw_conn)][2:] == [page, f"{page}?posting_id=a4"]


@pytest.mark.parametrize("sent", [
    "https://jobs.lever.co/acme/9f3c-aa12?utm_source=whatsapp",  # אותו קישור
    "https://acme.test/careers?lever-id=9f3c-aa12",  # אתר החברה, עם מזהה המודעה
])
async def test_posting_the_user_already_has_is_not_picked_again(db, raw_conn, monkeypatch, sent):
    from services.link_extractor import normalize_job_url

    await ready(raw_conn)
    mine = await add_new_job(normalize_job_url(sent))
    Boards(monkeypatch, acme=[posting("9f3c-aa12"), posting("9f3c-aa123", "Customer Success Lead")])
    triage = Triage(monkeypatch)
    await _run()
    assert triage.calls[0]["titles"] == ["Customer Success Lead"]  # לא מבזבזים עליה מקום במיון
    assert (await states(raw_conn))["9f3c-aa12"] == ("skipped", "duplicate")
    assert await raw_conn.fetchval("SELECT job_id FROM discovered_postings WHERE external_id = '9f3c-aa12'") == mine
    assert len(await _jobs(raw_conn)) == 2


COMEET = ("comeet", "7A.674", "https://careers.acme.test/career/7A.674?t=1797503039309")  # t משתנה בכל קריאה ללוח
WORKDAY = ("workday", "R1234", "https://acme.wd5.myworkdayjobs.com/Careers/job/Tel-Aviv/CSM_R1234")


@pytest.mark.parametrize("found, link, same", [
    (COMEET, "https://careers.acme.test/career/7A.674", True),
    (COMEET, "https://careers.acme.test/career/7A.674?t=1800000000000", True),
    (COMEET, "https://www.careers.acme.test/he/career/csm-7a-674/", True),
    (COMEET, "https://www.comeet.com/jobs/acme/57.001/csm/7A.674", True),  # הדף של Comeet, באותה חברה
    (COMEET, "https://careers.acme.test/career/7A.675?t=1797503039309", False),
    (COMEET, "https://careers.acme.test/career/17A.674", False),
    (COMEET, "https://careers.acme.test/career", False),
    (COMEET, "https://careers.beta.test/career/7A.674", False),
    (COMEET, "https://www.comeet.com/jobs/beta/99.001/csm/7A.674", False),
    (WORKDAY, "https://acme.wd5.myworkdayjobs.com/en-US/Careers/job/Tel-Aviv/CSM_R1234", True),
    (WORKDAY, "https://acme.wd5.myworkdayjobs.com/Careers/job/Tel-Aviv/CSM-New-Title_R1234/apply?source=x", True),
    (WORKDAY, "https://acme.wd5.myworkdayjobs.com/Careers/job/Haifa/CSM_R1234-1", False),  # אותה דרישה, מודעה אחרת
    (WORKDAY, "https://beta.wd5.myworkdayjobs.com/Careers/job/Tel-Aviv/CSM_R1234", False),
])
@pytest.mark.parametrize("user_first", [True, False])
async def test_same_posting_under_another_link(db, raw_conn, monkeypatch, found, link, same, user_first):
    platform, external_id, url = found
    await ready(raw_conn)
    await raw_conn.execute(
        "UPDATE tracked_companies SET platform = $1, ref = jsonb_build_object("
        "'platform', $1::text, 'slug', 'acme', 'extra', jsonb_build_object('uid', '57.001'))", platform)
    Boards(monkeypatch, acme=[posting(external_id, url=url)])
    Triage(monkeypatch)
    if user_first:
        await add_new_job(link)
    await _run()
    if not user_first:
        await add_new_job(link)
    assert len(await _jobs(raw_conn)) == (1 if same else 2)


async def test_comeet_postings_on_one_page_stay_apart(db, raw_conn, monkeypatch):
    """posting_id הוא מה שמבדיל בין מודעות שחולקות דף, גם כשיש בקישור עוד פרמטר שמשתנה."""
    await ready(raw_conn)
    await raw_conn.execute("UPDATE tracked_companies SET platform = 'comeet'")
    page = "https://acme.test/careers?posting_id="
    Boards(monkeypatch, acme=[posting("7A.674", url=f"{page}7A.674"), posting("7A.675", "Customer Success Lead", url=f"{page}7A.675")])
    Triage(monkeypatch)
    await _run()
    jobs = {j["url"]: j["id"] for j in await _jobs(raw_conn)}
    assert set(jobs) == {f"{page}7A.674", f"{page}7A.675"}
    for url, job_id in jobs.items():
        assert (await find_existing_job(f"{url}&t=5"))["id"] == job_id
    assert await find_existing_job("https://acme.test/careers") is None
    assert await find_existing_job(f"{page}7A.676") is None


async def test_job_added_while_the_ai_is_working_is_not_doubled(db, raw_conn, monkeypatch):
    await ready(raw_conn)
    Boards(monkeypatch, acme=[posting("a1")])
    Triage(monkeypatch)
    ask = discovery._ask

    async def slow_ask(*args):
        await add_new_job("https://jobs.lever.co/acme/a1")
        return await ask(*args)

    monkeypatch.setattr(discovery, "_ask", slow_ask)
    await _run()
    [job] = await _jobs(raw_conn)
    assert job["source"] == "web" and (await states(raw_conn))["a1"] == ("skipped", "duplicate")


async def test_deleted_pick_does_not_come_back(db, raw_conn, monkeypatch):
    await ready(raw_conn)
    Boards(monkeypatch, acme=[posting("a1")])
    triage = Triage(monkeypatch)
    await _run()
    await delete_job_by_id((await _jobs(raw_conn))[0]["id"])
    await pass_time(raw_conn, 25)
    await _run()
    assert await _jobs(raw_conn) == [] and len(triage.calls) == 1
    assert (await states(raw_conn))["a1"] == ("selected", None)


# --- מועמדות, daily_limit ומכסה ---


async def test_candidates_are_spread_between_companies_newest_first(db, raw_conn, monkeypatch):
    await ready(raw_conn, "acme", "beta")
    Boards(
        monkeypatch,
        acme=[posting(f"a{i}", f"Customer Success {i}", days_ago=i) for i in range(1, 51)],
        beta=[posting("b1", "Customer Success B", company="beta", days_ago=30)],
    )
    triage = Triage(monkeypatch)
    await _run()
    titles = triage.calls[0]["titles"]
    assert titles[:3] == ["Customer Success 1", "Customer Success B", "Customer Success 2"] and len(titles) == 40


async def test_posting_that_left_the_board_or_the_search_is_not_ranked_again(db, raw_conn, monkeypatch):
    await ready(raw_conn)
    boards = Boards(monkeypatch, acme=[posting(f"a{i}", f"Customer Success {i}") for i in range(3)])
    triage = Triage(monkeypatch, {f"Customer Success {i}": "over_limit" for i in range(3)})
    await _run()
    await pass_time(raw_conn, 25)
    boards.boards["acme"] = boards.boards["acme"][1:]  # 0 נסגרה, ו-1 כבר לא מתאימה לחיפוש
    await repo.update_settings({"exclude": ["Success 1"]})
    await settle(raw_conn)
    await _run()
    assert triage.calls[1]["titles"] == ["Customer Success 2"]


async def test_daily_limit_holds_over_several_runs_in_a_day(db, raw_conn, monkeypatch):
    await ready(raw_conn, daily_limit=2)
    boards = Boards(monkeypatch, acme=[posting(f"a{i}", f"Customer Success {i}") for i in range(5)])
    triage = Triage(monkeypatch)
    monkeypatch.setattr(repo, "MANUAL_INTERVAL", "INTERVAL '0'")
    await _run()
    assert triage.calls[0]["limit"] == 2 and len(await _jobs(raw_conn)) == 2
    # הטובות שלא נכנסו למכסה עוד מועמדות
    assert sorted((await states(raw_conn)).values()) == [("new", "over_limit")] * 3 + [("selected", None)] * 2

    for i in range(3):  # שוב ושוב באותו יום, גם עם משרות חדשות וגם כשהמכסה הוגדלה
        boards.boards["acme"].append(posting(f"n{i}", f"Customer Success N{i}"))
        await repo.update_settings({"daily_limit": 10})
        await raw_conn.execute("UPDATE discovery_settings SET run_requested_at = NOW()")
        assert await _run() is True
    assert len(triage.calls) == 1 and len(await _jobs(raw_conn)) == 2
    assert (await repo.get_settings())["run_note"] == discovery.TRIAGED_NOTE

    await repo.update_settings({"daily_limit": 4})
    await pass_time(raw_conn, 25)
    await _run()
    assert triage.calls[1]["limit"] == 4 and len(triage.calls[1]["titles"]) == 6  # הנשארות והחדשות יחד
    assert len(await _jobs(raw_conn)) == 6


async def test_limit_lowered_while_the_ai_is_working(db, raw_conn, monkeypatch):
    await ready(raw_conn, daily_limit=5)
    Boards(monkeypatch, acme=[posting(f"a{i}", f"Customer Success {i}") for i in range(4)])
    Triage(monkeypatch)
    ask = discovery._ask

    async def lowered(*args):
        await repo.update_settings({"daily_limit": 1})
        return await ask(*args)

    monkeypatch.setattr(discovery, "_ask", lowered)
    await _run()
    assert len(await _jobs(raw_conn)) == 1


async def test_final_and_open_skips(db, raw_conn, monkeypatch):
    await ready(raw_conn)
    reasons = ["blocker", "low_chance", "low_interest", "over_limit", "unranked"]
    Boards(monkeypatch, acme=[posting(r, f"Customer Success {r}") for r in reasons])
    triage = Triage(monkeypatch, {f"Customer Success {r}": r for r in reasons})
    await _run()
    assert {r: state for r, (state, _) in (await states(raw_conn)).items()} == {
        "blocker": "skipped", "low_chance": "skipped", "low_interest": "skipped", "over_limit": "new", "unranked": "new",
    }
    assert "2 משרות" in (await repo.get_settings())["run_note"]
    await pass_time(raw_conn, 25)
    await _run()
    assert sorted(triage.calls[1]["titles"]) == ["Customer Success over_limit", "Customer Success unranked"]


async def test_quota_is_not_a_failure_and_the_postings_wait(db, raw_conn, monkeypatch):
    await ready(raw_conn)
    Boards(monkeypatch, acme=[posting("a1")])
    triage = Triage(monkeypatch, error=RateLimitError("429", quota_ids=["GenerateRequestsPerDay"]))
    usage = Usage()
    pool = ai_pool(usage=usage)
    await _run(pool)
    settings = await repo.get_settings()
    assert (settings["run_error"], settings["run_note"]) == (None, discovery.NO_MODEL_NOTE)
    assert settings["run_finished_at"] and not settings["triaged_today"]
    assert await states(raw_conn) == {"a1": ("new", None)} and await _jobs(raw_conn) == []
    assert usage.count == 1 and pool.members[0][1].available_at()  # התור הרגיל רואה את אותה הפסקה

    await pass_time(raw_conn, 21)
    await _run(pool)  # המודל עוד מושהה: בלי בקשה נוספת
    assert len(triage.calls) == usage.count == 1

    triage.error = None
    await pass_time(raw_conn, 21)
    await _run(ai_pool())
    assert await states(raw_conn) == {"a1": ("selected", None)}


@pytest.mark.parametrize("error", [ModelOverloadedError("503"), ModelUnavailableError("404"), RateLimitError("429")])
async def test_unavailable_model_moves_to_the_next_one(db, raw_conn, monkeypatch, error):
    await ready(raw_conn)
    Boards(monkeypatch, acme=[posting("a1")])
    triage = Triage(monkeypatch)
    answer = triage._triage

    def first_fails(*args, analyzer, **kwargs):
        if analyzer.model_name == "first":
            raise error
        return answer(*args, analyzer=analyzer, **kwargs)

    monkeypatch.setattr(discovery.role_match, "triage", first_fails)
    pool = ai_pool("first", "second")
    await _run(pool)
    assert triage.calls[0]["model"] == "second" and len(await _jobs(raw_conn)) == 1
    assert pool.members[0][1].available_at() and not pool.members[1][1].available_at()


async def test_every_request_that_was_sent_is_counted(db, raw_conn, monkeypatch):
    await ready(raw_conn)
    Boards(monkeypatch, acme=[posting("a1")])
    Triage(monkeypatch, error=InvalidAIResponse("bad"), sent=2)
    usage = Usage()
    await _run(ai_pool(usage=usage))
    settings = await repo.get_settings()
    assert usage.count == 2
    assert "InvalidAIResponse" in settings["run_error"] and settings["run_finished_at"]
    assert await states(raw_conn) == {"a1": ("new", None)}


async def test_no_resume_is_an_error_without_a_request(db, raw_conn, monkeypatch):
    from services.profile_service import set_profile

    await ready(raw_conn)
    await set_profile("resume", "  ")
    Boards(monkeypatch, acme=[posting("a1")])
    triage = Triage(monkeypatch)
    await _run()
    assert "קורות חיים" in (await repo.get_settings())["run_error"] and triage.calls == []


async def test_nothing_new_costs_no_request_and_keeps_the_day_open(db, raw_conn, monkeypatch):
    await ready(raw_conn)
    Boards(monkeypatch, acme=[posting("a1", "Backend Developer")])
    triage = Triage(monkeypatch)
    await _run()
    assert triage.calls == [] and not (await repo.get_settings())["triaged_today"]


async def test_crash_while_saving_the_picks_saves_nothing(db, raw_conn, monkeypatch):
    """המשרות בתור, הקישור אליהן וסימון היום הם טרנזקציה אחת."""
    await ready(raw_conn)
    Boards(monkeypatch, acme=[posting("a1"), posting("a2", "Customer Success Lead")])
    Triage(monkeypatch)
    insert, calls = repo.insert_job, []

    async def failing(*args):
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("boom")
        return await insert(*args)

    monkeypatch.setattr(repo, "insert_job", failing)
    await _run()
    assert await _jobs(raw_conn) == [] and set((await states(raw_conn)).values()) == {("new", None)}
    settings = await repo.get_settings()
    assert settings["run_error"] and not settings["triaged_today"] and "boom" not in settings["run_error"]


async def test_db_going_down_leaves_the_run_to_continue(db, raw_conn, monkeypatch):
    await ready(raw_conn)
    Boards(monkeypatch, acme=[posting("a1")])

    async def down(*_args):
        raise ConnectionResetError("db")

    monkeypatch.setattr(repo, "mark_duplicates", down)
    with pytest.raises(ConnectionResetError):
        await _run()
    settings = await repo.get_settings()
    assert settings["running"] and settings["run_finished_at"] is None and settings["run_error"] is None


# --- קלט לא מהימן ---


async def test_broken_or_hostile_postings_are_dropped(db, raw_conn, monkeypatch):
    await ready(raw_conn)
    internal = ["http://127.0.0.1:8000/admin", "http://169.254.169.254/latest", "http://localhost/x", "file:///etc/passwd",
                "http://[::1]/", "http://2130706433/", "http://0x7f.1/", "https://db.internal/x", "https://" + "a" * 3000 + ".test/"]
    Boards(monkeypatch, acme=[
        *(posting(f"bad{i}", url=url) for i, url in enumerate(internal)),
        posting("x" * 500),
        posting("ok\x00", "Customer Success \x00Manager \ud800", text="תיאור\x00 \udfff"),
    ])
    Triage(monkeypatch)
    await _run()
    assert set(await states(raw_conn)) == {"ok"}
    [job] = await _jobs(raw_conn)
    assert job["full_description"].strip() == "תיאור" and job["job_title"].startswith("Customer Success Manager")


@pytest.mark.parametrize("url", [
    "https://evil.test/v1", "http://api.lever.co/v0/postings/acme", "https://api.lever.co.evil.test/",
    "https://api.lever.co:8443/", "https://myworkdayjobs.com.evil.test/", "https://127.0.0.1/",
])
def test_session_refuses_unknown_hosts(url):
    with pytest.raises(requests.RequestException, match="known job board"):
        discovery.BoardSession().get(url)


@pytest.mark.parametrize("target, followed", [
    ("https://www.comeet.com/jobs/b", True), ("/jobs/b", True), ("https://evil.test/", False),
    ("https://api.lever.co/x", False), ("http://www.comeet.com/jobs/b", False),
])
def test_session_does_not_follow_redirects_to_another_host(target, followed):
    sent = []

    class Adapter(requests.adapters.BaseAdapter):
        def send(self, request, **kwargs):
            sent.append(request.url)
            response = requests.Response()
            response.url, response.request, response.status_code = request.url, request, 302 if len(sent) == 1 else 200
            response.raw = __import__("io").BytesIO(b"")
            if len(sent) == 1:
                response.headers["location"] = target
            return response

        def close(self):
            pass

    session = discovery.BoardSession()
    session.mount("https://", Adapter())
    session.mount("http://", Adapter())
    if followed:
        assert session.get("https://www.comeet.com/jobs/a").status_code == 200 and len(sent) == 2
    else:
        with pytest.raises(requests.RequestException):
            session.get("https://www.comeet.com/jobs/a")
        assert len(sent) == 1


async def test_real_board_and_real_triage_together(db, raw_conn, monkeypatch):
    """בלי תחליפים ל-job_boards ול-role_match: רק ה-HTTP מזויף."""
    await ready(raw_conn)
    board = [{"id": "9f3c", "text": "Customer Success Manager", "hostedUrl": "https://jobs.lever.co/acme/9f3c",
              "categories": {"location": "Tel Aviv"}, "country": "IL", "createdAt": 1766000000000,
              "description": "<p>Own the customer relationship</p>"}]

    class Adapter(requests.adapters.BaseAdapter):
        def send(self, request, **kwargs):
            assert request.url == "https://api.lever.co/v0/postings/acme?mode=json"
            response = requests.Response()
            response.url, response.request, response.status_code = request.url, request, 200
            response.raw = __import__("io").BytesIO(json.dumps(board).encode())
            return response

        def close(self):
            pass

    monkeypatch.setattr(discovery.BoardSession, "get_adapter", lambda self, url: Adapter())

    class Gemini(Analyzer):
        def _call(self, payload):
            return json.dumps({"postings": [
                {"id": "j1", "blocker": None, "career_step": "upgrade", "reason": "ניסיון ישיר", "chance": 80, "interest": 70},
            ]})

    await _run(ModelPool([(Gemini(), AIRateLimiter("gemini-test", rpm=0, rpd=0))]))
    [job] = await _jobs(raw_conn)
    assert job["status"] == "WAITING_FOR_AI" and "Own the customer relationship" in job["full_description"]
    [pick] = await repo.list_picks(30, False)
    assert (pick["chance"], pick["career_step"], pick["job"]["id"]) == (80, "upgrade", job["id"])


@pytest.mark.parametrize("locations, country", [
    (["ישראל"], "IL"), (["תל אביב", "Haifa", "מרכז"], "IL"), (["ישראל", "London"], None), (["Berlin"], None), ([], None),
])
def test_country_filter_only_when_every_location_is_in_israel(locations, country):
    assert discovery._country(locations) == country


# --- התור ---


async def test_user_jobs_are_taken_before_older_discovery_jobs(db, raw_conn, monkeypatch):
    await ready(raw_conn)
    Boards(monkeypatch, acme=[posting("a1"), posting("a2", "Customer Success Lead")])
    Triage(monkeypatch)
    await _run()
    await add_new_job("https://user.test/1", manual_text="תיאור")
    # עריכה ידנית הופכת את המשרה לבקשה של המשתמש: היא כבר לא בסוף התור
    assert await update_manual_job("https://jobs.lever.co/acme/a2", "Acme", "CS Lead", "תיאור ערוך")
    order = []
    while job := await fetch_next_job("WAITING_FOR_AI", "ANALYZING"):
        order.append(job["url"])
    assert order == ["https://jobs.lever.co/acme/a2", "https://user.test/1", "https://jobs.lever.co/acme/a1"]


# --- תחזוקה וה-worker ---


async def test_postings_not_seen_for_60_days_are_forgotten_except_picks(db, raw_conn, monkeypatch):
    """חברה שהושהתה ל-60 יום והופעלה שוב: משרה שנבחרה והמשתמש מחק אותה לא נבחרת שוב."""
    ids = await ready(raw_conn)
    Boards(monkeypatch, acme=[posting("picked"), posting("old", "Customer Success Lead"), posting("fresh", "Customer Success Rep")])
    triage = Triage(monkeypatch, {"Customer Success Lead": "low_chance", "Customer Success Rep": "low_chance"})
    await _run()
    await delete_job_by_id(await raw_conn.fetchval("SELECT id FROM jobs"))
    await repo.set_company_active(ids["acme"], False)
    await raw_conn.execute("UPDATE discovered_postings SET last_seen_at = NOW() - INTERVAL '61 days' WHERE external_id <> 'fresh'")
    await raw_conn.execute("UPDATE discovered_postings SET last_seen_at = NOW() - INTERVAL '59 days' WHERE external_id = 'fresh'")
    assert await repo.prune_postings() == 1
    assert set(await states(raw_conn)) == {"picked", "fresh"}

    await repo.set_company_active(ids["acme"], True)
    await pass_time(raw_conn, 25)
    await _run()
    assert [c["titles"] for c in triage.calls[1:]] == [["Customer Success Lead"]]
    assert await _jobs(raw_conn) == []


async def test_worker_sleeps_until_a_signal_and_then_runs(db, raw_conn, monkeypatch):
    """כבוי: בדיקה אחת ושינה. הדלקה: שינה עד ההרצה. "הרץ עכשיו": מיד, ואחריה שינה עד מחר, בלי בדיקות באמצע."""
    await ready(raw_conn)
    await repo.update_settings({"enabled": False})
    boards = Boards(monkeypatch, acme=[posting("a1")])
    Triage(monkeypatch)
    monkeypatch.setattr(worker_manager, "ai_pool", ai_pool())
    monkeypatch.setattr(worker_manager, "_state", {})
    waits, real = [], worker_manager.IdleWaiter

    class Waiter(real):
        def __init__(self, status, low, high):
            waits.append(low)
            super().__init__(status, low, high)

    monkeypatch.setattr(worker_manager, "IdleWaiter", Waiter)
    task = asyncio.create_task(worker_manager.discovery_worker())
    try:
        async with asyncio.timeout(10):
            while not waits:
                await asyncio.sleep(0.01)
            assert waits == [worker_manager.DISCOVERY_MAX_SLEEP_SECONDS] and boards.calls == []
            await repo.update_settings({"enabled": True})
            notify(discovery.SIGNAL)
            while len(waits) < 2:
                await asyncio.sleep(0.01)
            assert 9 * 60 < waits[1] <= 10 * 60 and boards.calls == []
            assert await repo.request_run() is None
            notify(discovery.SIGNAL)
            while len(waits) < 3:
                await asyncio.sleep(0.01)
        assert boards.calls == ["acme"] and len(await _jobs(raw_conn)) == 1
        assert 19 * 3600 < waits[2] <= 20 * 3600
        assert worker_manager._state["discovery_worker"]["jobs"] == 1
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_worker_survives_a_db_error(monkeypatch):
    calls = []

    async def failing(_pool):
        calls.append(1)
        raise ConnectionError("db down")

    async def fake_sleep(seconds):
        if len(calls) >= 3:
            raise asyncio.CancelledError

    monkeypatch.setattr(worker_manager.discovery, "run_discovery", failing)
    monkeypatch.setattr(worker_manager.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(worker_manager, "_state", {})
    with pytest.raises(asyncio.CancelledError):
        await worker_manager.discovery_worker()
    assert len(calls) == 3 and "db down" in worker_manager._state["discovery_worker"]["last_error"]


def test_discovery_worker_is_part_of_health():
    assert "discovery_worker" in worker_manager.workers_status()


def test_every_board_url_leads_back_to_the_same_board():
    refs = [
        BoardRef("greenhouse", "acme"), BoardRef("lever", "acme"), BoardRef("lever", "acme", {"region": "eu"}),
        BoardRef("ashby", "Acme Inc"), BoardRef("smartrecruiters", "Acme1"),
        BoardRef("comeet", "acme", {"uid": "A1.B2C", "token": "SECRET123"}),
        BoardRef("workday", "acme", {"host": "acme.wd5.myworkdayjobs.com", "site": "Careers"}),
    ]
    for ref in refs:
        url = discovery.board_url(ref)
        assert discovery.parse_board_url(url).key == ref.key and "SECRET" not in url
