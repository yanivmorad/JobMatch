"""T61: נתיבי /api/discovery, האישור לסוכן, והסוכן עצמו (origin, approved_by_user). הלוחות וה-AI מזויפים."""
import asyncio
import json
from datetime import datetime, timezone

import httpx
import pytest

import server
from db import discovery_repository as repo
from db.jobs_repository import (
    add_new_job,
    agent_queue,
    claim_for_user,
    list_application_history,
    update_manual_job,
    update_user_action,
)
from discovery_helpers import Boards, Triage, ai_pool, pass_time, posting, ready, states, track
from engine import InvalidAIResponse, RateLimitError
from routes import discovery_routes
from services import discovery
from services.bot_intake import ingest_for_bot
from services.job_boards import parse_board_url
from services.profile_service import set_profile
from services.role_match import RoleSuggestion, RoleSuggestions
from services.starter_boards import STARTER_BOARDS
from workers import worker_manager

pytestmark = pytest.mark.db

ACME = "https://jobs.lever.co/acme"


@pytest.fixture
async def client(db):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://test") as c:
        yield c


async def _run():
    pool = ai_pool()
    assert await discovery.run_discovery(lambda: pool)


async def _agent(client):
    token = (await client.post("/api/agent-tokens", json={"name": "Muse"})).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _role(title, terms=("Implementation",), tier="core"):
    return RoleSuggestion(title=title, search_terms=list(terms), evidence="ליווי לקוחות", why="ניסיון", gap=None, tier=tier, chance=60)


# --- אבטחה וברירות מחדל ---


async def test_every_route_needs_the_api_token(client, monkeypatch):
    monkeypatch.setenv("API_TOKEN", "secret")
    paths = [(m, r.path) for r in server.app.routes for m in getattr(r, "methods", ())
             if "/discovery" in r.path or "agent-approval" in r.path]
    assert len(paths) == 10
    for method, path in paths:
        path = path.replace("{company_id}", "1").replace("{job_id}", "1")
        assert (await client.request(method, path)).status_code == 401, path


async def test_new_installation_is_off_and_empty(client):
    data = (await client.get("/api/discovery")).json()
    assert data["settings"] == {
        "enabled": False, "include": [], "exclude": [], "locations": ["ישראל"], "allow_remote": False, "daily_limit": 5, "roles": [],
    }
    assert (data["companies"], data["roles"], data["last_run"], data["next_run_at"]) == ([], [], None, None)
    assert (data["running"], data["blocked_by"], data["max_companies"]) == (False, "disabled", 60)
    assert (await client.get("/api/discovery/picks")).json() == []


# --- הגדרות ---


async def test_partial_update_keeps_the_rest(client):
    r = await client.put("/api/discovery/settings", json={"include": [" CSM ", "csm", ""], "daily_limit": 3})
    assert r.status_code == 200 and (r.json()["include"], r.json()["daily_limit"]) == (["CSM"], 3)
    settings = (await client.put("/api/discovery/settings", json={"enabled": True})).json()
    assert settings["include"] == ["CSM"] and settings["enabled"] is True
    # אפשר לשלוח בחזרה את מה שהתקבל
    assert (await client.put("/api/discovery/settings", json=settings)).json() == settings


@pytest.mark.parametrize("body", [
    {"daily_limit": 0}, {"daily_limit": 11}, {"enabled": None}, {"include": None}, {"include": ["x" * 61]},
    {"include": [f"t{i}" for i in range(31)]}, {"locations": [f"t{i}" for i in range(21)]}, {"roles": ["לא הוצע"]},
])
async def test_invalid_settings_change_nothing(client, body):
    r = await client.put("/api/discovery/settings", json={"exclude": ["Intern"], **body})
    assert r.status_code == 422
    assert (await client.get("/api/discovery")).json()["settings"]["exclude"] == []


# --- חברות ---


async def test_add_company_reads_the_board_once(client, monkeypatch):
    boards = Boards(monkeypatch, acme=[posting("a1"), posting("a2")])
    r = await client.post("/api/discovery/companies", json={"url": f"{ACME}/a1?utm_source=x"})
    company = r.json()
    assert r.status_code == 200 and boards.calls == ["acme"]
    assert (company["name"], company["platform"], company["open_count"], company["last_error"]) == ("Acme", "lever", 2, None)

    r = await client.post("/api/discovery/companies", json={"url": "https://jobs.lever.co/ACME"})
    assert r.status_code == 409 and boards.calls == ["acme"]  # כפילות מתגלה בלי לקרוא שוב

    path = f"/api/discovery/companies/{company['id']}"
    assert (await client.patch(path, json={"active": False})).json()["active"] is False
    assert (await client.delete(path)).status_code == 200
    assert (await client.delete(path)).status_code == (await client.patch(path, json={"active": True})).status_code == 404


@pytest.mark.parametrize("url, board, code, text", [
    ("https://acme.test/careers", [], 422, "לא מוכר"),
    ("http://127.0.0.1/acme", [], 422, "לא מוכר"),
    (ACME, "not_found", 422, "לא נמצא"),
    (ACME, "http_503", 502, "לא ענה"),
    (ACME, "network: ConnectTimeout", 502, "לא ענה"),
])
async def test_company_that_cannot_be_added(client, monkeypatch, url, board, code, text):
    Boards(monkeypatch, acme=board)
    r = await client.post("/api/discovery/companies", json={"url": url})
    assert r.status_code == code and text in r.json()["detail"]
    assert (await client.get("/api/discovery")).json()["companies"] == []


async def test_no_more_than_60_companies(client, monkeypatch, raw_conn):
    boards = Boards(monkeypatch, acme=[], beta=[], gamma=[])
    await track(raw_conn, *(f"c{i}" for i in range(58)))
    assert (await client.post("/api/discovery/companies", json={"url": ACME})).status_code == 200
    # שתיים במקביל על המקום האחרון: רק אחת נכנסת
    codes = [r.status_code for r in await asyncio.gather(*(
        client.post("/api/discovery/companies", json={"url": f"https://jobs.lever.co/{slug}"}) for slug in ("beta", "gamma")
    ))]
    assert sorted(codes) == [200, 422]
    assert (await client.post("/api/discovery/companies", json={"url": "https://jobs.lever.co/more"})).status_code == 422
    assert "more" not in boards.calls


async def test_board_token_and_ref_never_leave_the_server(client, raw_conn, monkeypatch):
    await ready(raw_conn)
    ref = {"platform": "comeet", "slug": "acme", "extra": {"uid": "A1.B2C", "token": "COMEETSECRET"}}
    await raw_conn.execute("UPDATE tracked_companies SET ref = $1", json.dumps(ref))
    Boards(monkeypatch, acme=[posting("a1")])
    Triage(monkeypatch)
    await _run()
    for path in ("/api/discovery", "/api/discovery/picks?include_skipped=true", "/api/discovery/suggestions", "/api/results"):
        text = (await client.get(path)).text
        assert "COMEETSECRET" not in text and '"ref"' not in text and "board_key" not in text


# --- הצעות ---


async def test_every_starter_company_is_offered_until_it_is_tracked(client, monkeypatch):
    offered = (await client.get("/api/discovery/suggestions")).json()
    assert offered["from_jobs"] == []
    assert [{k: c[k] for k in ("name", "url", "note")} for c in offered["starter"]] == STARTER_BOARDS

    monkeypatch.setattr(discovery, "fetch_board", lambda ref, session, **_: discovery.BoardResult(True, [], "empty"))
    for board in STARTER_BOARDS:
        r = await client.post("/api/discovery/companies", json={"url": board["url"], "name": board["name"]})
        assert r.status_code == 200 and r.json()["name"] == board["name"], board
        left = (await client.get("/api/discovery/suggestions")).json()["starter"]
        assert board["url"] not in {c["url"] for c in left}
    assert left == []


async def test_companies_from_existing_jobs(client, raw_conn):
    for i, score in enumerate((60, 85, None)):
        await add_new_job(f"{ACME}/{i}", manual_meta={"company": "אקמה" if i else "Unknown", "title": "x"})
        if score:
            await raw_conn.execute("UPDATE jobs SET analysis_result = $1::jsonb WHERE url = $2",
                                   json.dumps({"suitability_score": score}), f"{ACME}/{i}")
    await update_user_action(f"{ACME}/0", "applied")
    await add_new_job("https://boards.greenhouse.io/noma_security/jobs/123")
    await add_new_job("https://other.test/jobs/5")
    # הקישור המקורי נשמר ב-source_url גם אחרי שהפענוח עבר לאתר החברה
    await raw_conn.execute("INSERT INTO jobs (url, source_url) VALUES ('https://beta.test/1', 'https://jobs.ashbyhq.com/beta/1')")

    found = (await client.get("/api/discovery/suggestions")).json()["from_jobs"]
    assert found[0] == {"name": "אקמה", "platform": "lever", "url": ACME, "jobs_count": 3, "best_score": 85, "applied": True}
    assert {c["name"]: c["applied"] for c in found[1:]} == {"Noma Security": False, "Beta": False}
    await track(raw_conn, "acme")
    assert ACME not in {c["url"] for c in (await client.get("/api/discovery/suggestions")).json()["from_jobs"]}


# --- כיווני תפקיד ---


@pytest.fixture
def roles_ai(monkeypatch):
    """suggest_roles מזויף. answer = רשימת כיוונים או חריגה. calls = ההיסטוריה שנשלחה."""
    class AI:
        def __init__(self):
            self.answer, self.calls = [], []

        def __call__(self, resume, context, history=None, *, analyzer=None, requests=None):
            self.calls.append(list(history))
            requests.sent += 1
            if isinstance(self.answer, Exception):
                raise self.answer
            return RoleSuggestions(roles=self.answer, model="m")

    ai = AI()
    monkeypatch.setattr(discovery.role_match, "suggest_roles", ai)
    monkeypatch.setattr(discovery_routes, "shared_ai_pool", ai_pool)
    return ai


async def test_roles_are_saved_and_a_chosen_one_survives_new_suggestions(client, roles_ai):
    await set_profile("resume", "ניסיון בליווי לקוחות")
    roles_ai.answer = [_role("הטמעה"), _role("הצלחת לקוחות", ["Customer Success"])]
    r = await client.post("/api/discovery/roles")
    assert r.status_code == 200 and [(x["title"], x["selected"]) for x in r.json()["roles"]] == [("הטמעה", False), ("הצלחת לקוחות", False)]
    assert (await client.put("/api/discovery/settings", json={"roles": ["הטמעה"]})).status_code == 200

    roles_ai.answer = [_role("ניהול מוצר", tier="stretch")]
    assert [(x["title"], x["selected"]) for x in (await client.post("/api/discovery/roles")).json()["roles"]] == [
        ("ניהול מוצר", False), ("הטמעה", True),
    ]
    data = (await client.get("/api/discovery")).json()
    assert data["settings"]["roles"] == ["הטמעה"] and data["roles_suggested_at"]


async def test_roles_get_up_to_40_past_applications(client, raw_conn, roles_ai):
    await set_profile("resume", "ניסיון")
    await raw_conn.execute(
        """
        INSERT INTO jobs (url, job_title, application_status, applied_at, analysis_result)
        SELECT 'https://x.test/' || i, 'תפקיד ' || i, CASE WHEN i % 2 = 0 THEN 'rejected' ELSE 'applied' END,
               NOW() - make_interval(days => i), '{"suitability_score": 70}' FROM generate_series(1, 45) i;
        INSERT INTO jobs (url, job_title) VALUES ('https://x.test/not-applied', 'לא הוגשה');
        INSERT INTO jobs (url, job_title, application_status, applied_at)
            VALUES ('https://x.test/withdrawn', 'הוסרה', 'not_relevant', NOW());
        """
    )
    await client.post("/api/discovery/roles")
    [history] = roles_ai.calls
    assert len(history) == 40 and history == await list_application_history(40)
    assert history[:2] == [
        {"title": "הוסרה", "score": None, "outcome": "not_relevant"}, {"title": "תפקיד 1", "score": 70, "outcome": "applied"},
    ]


async def test_roles_errors(client, roles_ai, monkeypatch):
    r = await client.post("/api/discovery/roles")
    assert r.status_code == 422 and "קורות חיים" in r.json()["detail"] and roles_ai.calls == []

    await set_profile("resume", "ניסיון")
    roles_ai.answer = InvalidAIResponse("bad: ניסיון")
    r = await client.post("/api/discovery/roles")
    assert r.status_code == 502 and "ניסיון" not in r.text

    def no_key():
        raise RuntimeError("GEMINI_API_KEY missing")

    monkeypatch.setattr(discovery_routes, "shared_ai_pool", no_key)
    assert (await client.post("/api/discovery/roles")).status_code == 502

    pool = ai_pool()
    monkeypatch.setattr(discovery_routes, "shared_ai_pool", lambda: pool)
    roles_ai.answer = RateLimitError("429", quota_ids=["PerDay"])
    for _ in range(2):  # בפעם השנייה המודל מושהה, ולא נשלחת בקשה
        r = await client.post("/api/discovery/roles")
        assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
        assert datetime.fromisoformat(r.json()["detail"]["retry_at"]) > datetime.now(timezone.utc)
    assert len(roles_ai.calls) == 2


async def test_double_click_on_roles_sends_one_request(client, roles_ai, monkeypatch):
    await set_profile("resume", "ניסיון")
    roles_ai.answer = [_role("הטמעה")]
    codes = [r.status_code for r in await asyncio.gather(*(client.post("/api/discovery/roles") for _ in range(3)))]
    assert sorted(codes) == [200, 409, 409] and len(roles_ai.calls) == 1
    assert (await client.post("/api/discovery/roles")).status_code == 200  # משתחרר בסוף


# --- הרצה ---


async def test_run_now(client, raw_conn, monkeypatch):
    signals = []
    monkeypatch.setattr(discovery_routes, "notify", lambda *s: signals.extend(s))
    r = await client.post("/api/discovery/run")
    assert r.status_code == 422 and r.json()["detail"] == "החיפוש כבוי."
    await client.put("/api/discovery/settings", json={"enabled": True})
    assert "מילות חיפוש" in (await client.post("/api/discovery/run")).json()["detail"]
    await ready(raw_conn)
    signals.clear()

    codes = [r.status_code for r in await asyncio.gather(*(client.post("/api/discovery/run") for _ in range(3)))]
    assert sorted(codes) == [202, 409, 409] and signals == [discovery.SIGNAL]
    assert (await client.get("/api/discovery")).json()["running"] is True

    Boards(monkeypatch, acme=[posting("a1")])
    Triage(monkeypatch)
    await _run()
    data = (await client.get("/api/discovery")).json()
    assert data["running"] is False and data["last_run"]["selected"] == data["selected_today"] == 1
    assert data["last_run"]["finished_at"] and data["next_run_at"] > data["last_run"]["finished_at"]

    r = await client.post("/api/discovery/run")
    assert r.status_code == 429 and 0 < int(r.headers["Retry-After"]) <= 600 and r.json()["detail"]["retry_at"]
    await pass_time(raw_conn, 1)
    assert (await client.post("/api/discovery/run")).status_code == 202


# --- הנבחרות ---


async def test_picks_before_and_after_the_full_analysis(client, raw_conn, monkeypatch):
    await ready(raw_conn)
    Boards(monkeypatch, acme=[posting("a1"), posting("a2", "Customer Success Lead"), posting("a3", "Customer Success Intern")])
    Triage(monkeypatch, {"Customer Success Lead": "blocker", "Customer Success Intern": "over_limit"})
    await _run()

    [pick] = (await client.get("/api/discovery/picks")).json()
    assert (pick["company"], pick["state"], pick["chance"], pick["interest"], pick["career_step"]) == ("Acme", "selected", 70, 60, "parallel")
    job = pick["job"]
    assert (job["status"], job["suitability_score"], job["conditions"], job["salary_quote"], job["career_step"]) == (
        "WAITING_FOR_AI", None, [], None, None)

    # ניתוח ישן בלי השדות של T64, ואז ניתוח מלא
    for analysis, expected in (
        ({"suitability_score": 80, "recommendation": "להגיש"}, (80, "להגיש", None, None, None, [])),
        ({"suitability_score": 80, "recommendation": "להגיש", "career_step": "upgrade", "career_step_reason": "צוות",
          "salary_quote": "20,000", "conditions": ["היברידי"]}, (80, "להגיש", "upgrade", "צוות", "20,000", ["היברידי"])),
        ({"suitability_score": "bad", "conditions": "x", "salary_quote": 5}, (None, None, None, None, None, [])),
        ([1], (None, None, None, None, None, [])),
    ):
        await raw_conn.execute("UPDATE jobs SET status = 'COMPLETED', analysis_result = $1::jsonb", json.dumps(analysis))
        [pick] = (await client.get("/api/discovery/picks")).json()
        assert tuple(pick["job"][k] for k in (
            "suitability_score", "recommendation", "career_step", "career_step_reason", "salary_quote", "conditions")) == expected

    skipped = (await client.get("/api/discovery/picks", params={"include_skipped": True})).json()
    assert {(p["title"], p["skip_reason"]) for p in skipped} == {
        ("Customer Success Manager", None), ("Customer Success Lead", "blocker"), ("Customer Success Intern", "over_limit"),
    }
    await pass_time(raw_conn, 24 * 8)
    assert (await client.get("/api/discovery/picks", params={"days": 7})).json() == []
    assert len((await client.get("/api/discovery/picks", params={"days": 9})).json()) == 1
    assert (await client.get("/api/discovery/picks", params={"days": 91})).status_code == 422

    await raw_conn.execute("DELETE FROM jobs")
    [pick] = (await client.get("/api/discovery/picks")).json()
    assert pick["job"] is None and pick["agent_apply_approved"] is False


# --- הסוכן החיצוני ---

CLEARED = {"suitability_score": 90, "recommendation": "להגיש", "ready_to_apply": True, "provisional": False, "hard_filter_hits": []}


async def test_agent_cannot_apply_to_a_discovery_job_before_the_user_approves(client, raw_conn, monkeypatch):
    await ready(raw_conn)
    Boards(monkeypatch, acme=[posting("a1")])
    Triage(monkeypatch)
    await _run()
    await add_new_job("https://user.test/1")
    headers = await _agent(client)
    await client.post("/agent/v1/jobs", headers=headers, json={"text": "https://agent.test/jobs/1"})
    await raw_conn.execute(
        "UPDATE jobs SET status = 'COMPLETED', analyzed_at = NOW() + INTERVAL '1 minute', analysis_result = $1::jsonb", json.dumps(CLEARED))

    async def jobs(**params):
        r = await client.get("/agent/v1/jobs", headers=headers, params=params)
        assert r.status_code == 200, r.text
        return {j["origin"]: j for j in r.json()}

    everything = await jobs()
    assert {o: (j["approved_by_user"], j["ready_to_apply"]) for o, j in everything.items()} == {
        "discovery": (False, False), "agent": (None, True), "user": (None, True),
    }
    found = everything["discovery"]
    assert found["score"] == 90 and found["sent_by_agent"] is False  # הציון גלוי, כדי שאפשר יהיה לדווח
    assert set(await jobs(ready_to_apply=True)) == {"agent", "user"}
    for origin in ("discovery", "agent", "user"):
        assert set(await jobs(origin=origin)) == {origin}
    assert (await client.get("/agent/v1/jobs", headers=headers, params={"origin": "x"})).status_code == 422

    # עריכה ידנית הופכת את source ל-manual: היא לא תחליף לאישור
    assert await update_manual_job(f"{ACME}/a1", "Acme", "CSM", "תיאור")
    await raw_conn.execute("UPDATE jobs SET status = 'COMPLETED'")
    assert (await jobs())["discovery"]["ready_to_apply"] is False

    # לסוכן אין דרך לאשר בעצמו
    path = f"/api/jobs/{found['id']}/agent-approval"
    monkeypatch.setenv("API_TOKEN", "main")
    assert (await client.post(path, headers=headers, json={"approved": True})).status_code == 401
    monkeypatch.delenv("API_TOKEN")

    assert (await client.post(path, json={"approved": True})).json() == {"id": found["id"], "agent_apply_approved": True}
    approved = (await jobs(ready_to_apply=True))["discovery"]
    assert (approved["ready_to_apply"], approved["approved_by_user"]) == (True, True)
    assert (await client.get(f"/api/jobs/{found['id']}")).json()["agent_apply_approved"] is True

    # האישור הוא תנאי נוסף, ולא מחליף את הקיימים
    await update_user_action(f"{ACME}/a1", "ignored")
    assert (await jobs())["discovery"]["ready_to_apply"] is False
    await client.post(path, json={"approved": False})
    assert (await jobs())["discovery"]["approved_by_user"] is False
    assert (await client.post("/api/jobs/999999/agent-approval", json={"approved": True})).status_code == 404
    assert (await client.post(path, json={})).status_code == 422


POSTING = "9f3c-aa12"  # מזהה באורך שמזוהה גם בתוך קישור אחר
SITE_LINK = f"https://acme.test/careers?lever-id={POSTING}"  # אותה מודעה, באתר החברה


async def _picked(client, raw_conn, monkeypatch):
    """משרה אחת שהמערכת בחרה: (המזהה שלה, headers של הסוכן)."""
    await ready(raw_conn)
    Boards(monkeypatch, acme=[posting(POSTING)])
    Triage(monkeypatch)
    await _run()
    return await raw_conn.fetchval("SELECT id FROM jobs"), await _agent(client)


async def _send(client, headers, link):
    r = await client.post("/agent/v1/jobs", headers=headers, json={"text": link})
    assert r.status_code == 200, r.text
    return [j["id"] for j in r.json()["added"]], [j["id"] for j in r.json()["existing"]]


async def _agent_view(client, raw_conn, headers):
    """מה שהסוכן רואה אחרי שכל המשרות נותחו כמוכנות להגשה: id -> (origin, approved_by_user, ready_to_apply)."""
    await raw_conn.execute(
        "UPDATE jobs SET status = 'COMPLETED', analyzed_at = NOW() + INTERVAL '1 minute', analysis_result = $1::jsonb "
        "WHERE status <> 'DUPLICATE'", json.dumps(CLEARED))
    rows = (await client.get("/agent/v1/jobs", headers=headers)).json()
    return {j["id"]: (j["origin"], j["approved_by_user"], j["ready_to_apply"]) for j in rows}


async def _resolve_to(link):
    class Resolver:
        hireme_token = ""

        def resolve(self, url, job_id=None):
            return link

    assert await worker_manager.resolve_next(Resolver())


@pytest.mark.parametrize("link", [f"{ACME}/{POSTING}", f"{ACME}/{POSTING}/apply", SITE_LINK, SITE_LINK.upper()])
async def test_agent_cannot_resubmit_a_pick_through_another_link(client, raw_conn, monkeypatch, link):
    pick, headers = await _picked(client, raw_conn, monkeypatch)
    assert await _send(client, headers, link) == ([], [pick])  # כל עוד המשרה קיימת: אותה משרה, ולא שורה שנייה

    await raw_conn.execute("DELETE FROM jobs")
    [again], _ = await _send(client, headers, link)
    assert (await _agent_view(client, raw_conn, headers))[again] == ("discovery", False, False)
    assert await _send(client, headers, f"{SITE_LINK}&lang=en") == ([], [again])
    # היא שוב המשרה של הכרטיס בנבחרות, ומשם המשתמש מאשר
    [card] = (await client.get("/api/discovery/picks")).json()
    assert card["job"]["id"] == again
    await client.post(f"/api/jobs/{again}/agent-approval", json={"approved": True})
    assert (await _agent_view(client, raw_conn, headers))[again] == ("discovery", True, True)


async def test_agent_cannot_resubmit_a_pick_through_a_short_link(client, raw_conn, monkeypatch):
    pick, headers = await _picked(client, raw_conn, monkeypatch)
    await raw_conn.execute("UPDATE jobs SET status = 'COMPLETED'")
    [first], _ = await _send(client, headers, "https://short.test/1")
    await _resolve_to(SITE_LINK)
    assert await raw_conn.fetchval("SELECT status::text FROM jobs WHERE id = $1", first) == "DUPLICATE"
    assert (await _agent_view(client, raw_conn, headers))[pick] == ("discovery", False, False)

    await raw_conn.execute("DELETE FROM jobs")
    [second], _ = await _send(client, headers, "https://short.test/2")
    await _resolve_to(SITE_LINK)
    row = await raw_conn.fetchrow("SELECT status::text, url FROM jobs WHERE id = $1", second)
    assert tuple(row) == ("WAITING_FOR_SCRAPE", SITE_LINK)
    assert (await _agent_view(client, raw_conn, headers))[second] == ("discovery", False, False)


async def test_job_the_agent_sent_first_stays_its_own(client, raw_conn, monkeypatch):
    await ready(raw_conn)
    headers = await _agent(client)
    [sent], _ = await _send(client, headers, SITE_LINK)
    Boards(monkeypatch, acme=[posting(POSTING), posting("a1", "Customer Success Lead")])
    Triage(monkeypatch, {"Customer Success Lead": "low_chance"})
    await _run()
    assert (await states(raw_conn))[POSTING] == ("skipped", "duplicate")
    assert await _send(client, headers, f"{ACME}/{POSTING}") == ([], [sent])
    # מודעה שהמיון דחה אינה משרה נבחרת, והסוכן יכול לשלוח אותה
    [rejected], _ = await _send(client, headers, f"{ACME}/a1")
    view = await _agent_view(client, raw_conn, headers)
    assert view[sent] == view[rejected] == ("agent", None, True)


async def test_agent_submission_waits_for_a_pick_that_is_being_saved(client, raw_conn, monkeypatch):
    """הסוכן שולח בדיוק כשהנבחרות נשמרות: אחרת שתי הטרנזקציות לא רואות זו את זו, ונכנסת משרה בלי דרישת אישור."""
    await ready(raw_conn)
    Boards(monkeypatch, acme=[posting(POSTING)])
    Triage(monkeypatch)
    insert, sending = repo.insert_job, []

    async def insert_while_the_agent_sends(*args):
        job_id = await insert(*args)
        sending.append(asyncio.create_task(add_new_job(SITE_LINK, source="agent")))
        await asyncio.sleep(0.3)
        return job_id

    monkeypatch.setattr(repo, "insert_job", insert_while_the_agent_sends)
    await _run()
    assert await sending[0] is None
    assert await raw_conn.fetchval("SELECT array_agg(is_discovery) FROM jobs") == [True]


# --- המשתמש שולח משרה שהמערכת כבר מצאה: מעכשיו היא בקשה שלו ---


async def _user_sends(client, how, link):
    if how == "dashboard":
        return await client.post("/api/jobs/raw", json={"text": link})
    if how == "extension":
        return await client.post("/api/jobs/url", json={"urls": [link]})
    if how == "manual":
        return await client.post("/api/jobs/text", json={"text": "תיאור אחר", "title": "CSM", "url": link})
    return await ingest_for_bot("telegram", "1", link)


@pytest.mark.parametrize("how, source", [
    ("dashboard", "web"), ("extension", "extension"), ("manual", "web"), ("telegram", "telegram"),
])
@pytest.mark.parametrize("link", [f"{ACME}/{POSTING}", SITE_LINK])
async def test_pick_that_the_user_sends_becomes_their_job(client, raw_conn, monkeypatch, how, source, link):
    pick, headers = await _picked(client, raw_conn, monkeypatch)
    await add_new_job("https://user.test/1")
    assert (await agent_queue([pick]))["jobs_ahead"] == 1  # סוף התור
    await raw_conn.execute(
        "UPDATE jobs SET analysis_result = '{\"suitability_score\": 80}', application_status = 'phone_screen', user_action = 'applied', "
        "applied_at = NOW() WHERE id = $1", pick)
    keep = "SELECT to_jsonb(jobs) - '{is_discovery,source,updated_at}'::text[] FROM jobs WHERE id = $1"  # כל השאר לא משתנה
    before = await raw_conn.fetchval(keep, pick)
    card = (await client.get("/api/discovery/picks")).json()

    response = await _user_sends(client, how, link)
    if how in ("extension", "manual"):
        assert response.status_code == 409 and response.json()["detail"]["url"] == link

    row = await raw_conn.fetchrow("SELECT is_discovery, source FROM jobs WHERE id = $1", pick)
    assert tuple(row) == (False, source)
    assert await raw_conn.fetchval(keep, pick) == before
    assert await raw_conn.fetchval("SELECT COUNT(*) FROM jobs") == 2
    assert (await client.get("/api/discovery/picks")).json() == card
    assert (await agent_queue([pick]))["jobs_ahead"] == 0
    await raw_conn.execute("UPDATE jobs SET application_status = 'pending', user_action = 'none', applied_at = NULL")
    assert (await _agent_view(client, raw_conn, headers))[pick] == ("user", None, True)


async def test_pick_that_the_user_sends_as_a_short_link_becomes_their_job(client, raw_conn, monkeypatch):
    pick, headers = await _picked(client, raw_conn, monkeypatch)
    await raw_conn.execute("UPDATE jobs SET status = 'COMPLETED', application_status = 'phone_screen', user_action = 'applied'")
    # הסוכן שלח קודם את אותו קישור מקוצר: המשרה נשארת כמו שהיא
    await _send(client, headers, "https://short.test/1")
    await _resolve_to(SITE_LINK)
    assert await raw_conn.fetchval("SELECT is_discovery FROM jobs WHERE id = $1", pick) is True

    await ingest_for_bot("whatsapp", "1", "https://short.test/2")
    await _resolve_to(SITE_LINK)
    row = await raw_conn.fetchrow("SELECT is_discovery, source, status::text, application_status, user_action FROM jobs WHERE id = $1", pick)
    assert tuple(row) == (False, "whatsapp", "COMPLETED", "phone_screen", "applied")
    assert await raw_conn.fetchval("SELECT job_id FROM job_notifications") == pick


async def test_short_link_the_agent_already_sent_still_leads_to_the_pick(client, raw_conn, monkeypatch):
    """הקישור כבר בטבלה, בשורת DUPLICATE של הסוכן. מה שהמשתמש ביקש הוא המשרה שהיא כפילות שלה."""
    pick, headers = await _picked(client, raw_conn, monkeypatch)
    await raw_conn.execute("UPDATE jobs SET status = 'COMPLETED'")
    await _send(client, headers, "https://short.test/1")
    await _resolve_to(SITE_LINK)
    await client.post("/api/jobs/raw", json={"text": "https://short.test/1"})
    assert await raw_conn.fetchval("SELECT is_discovery FROM jobs WHERE id = $1", pick) is False


async def test_deleted_pick_that_the_user_sends_is_their_job(client, raw_conn, monkeypatch):
    """סריקה מחדש: מחיקה ואז הוספה. הכרטיס בנבחרות מצביע על המשרה החדשה."""
    _, headers = await _picked(client, raw_conn, monkeypatch)
    link = f"{ACME}/{POSTING}"
    assert (await client.delete("/api/jobs", params={"url": link})).status_code == 200
    [added] = (await client.post("/api/jobs/url", json={"urls": [link]})).json()["added_jobs"]
    [card] = (await client.get("/api/discovery/picks")).json()
    assert card["job"]["id"] == added["id"]
    assert await _send(client, headers, SITE_LINK) == ([], [added["id"]])
    assert (await _agent_view(client, raw_conn, headers))[added["id"]] == ("user", None, True)


async def test_only_a_user_source_makes_a_pick_theirs(client, raw_conn, monkeypatch):
    pick, headers = await _picked(client, raw_conn, monkeypatch)
    for source in ("agent", "discovery", None, ""):
        await claim_for_user(pick, source)
    assert await raw_conn.fetchval("SELECT is_discovery FROM jobs") is True
    # משרה שהמשתמש ערך ידנית כבר רשומה כ-manual, וניסיון חוזר שלה לא סורק מחדש על חשבון הטקסט שלו
    await update_manual_job(f"{ACME}/{POSTING}", "Acme", "CSM", "תיאור")
    await claim_for_user(pick, "web")
    assert tuple(await raw_conn.fetchrow("SELECT is_discovery, source FROM jobs")) == (False, "manual")


async def test_agent_queue_counts_discovery_jobs_as_last(client, raw_conn, monkeypatch):
    await ready(raw_conn)
    Boards(monkeypatch, acme=[posting("a1"), posting("a2", "Customer Success Lead")])
    Triage(monkeypatch)
    await _run()
    mine = await add_new_job("https://user.test/1")
    picked = [r["id"] for r in await raw_conn.fetch("SELECT id FROM jobs WHERE is_discovery ORDER BY id")]
    assert (await agent_queue([mine]))["jobs_ahead"] == 0
    assert (await agent_queue([picked[-1]]))["jobs_ahead"] == 2
    assert (await agent_queue())["in_progress_ids"][0] == mine


async def test_agent_page_explains_the_approval(client):
    text = (await client.get("/agent/v1/instructions")).text
    assert "approved_by_user" in text and "origin=discovery" in text
    schema = (await client.get("/agent/v1/openapi.json")).json()
    fields = schema["components"]["schemas"]["AgentJob"]["properties"]
    assert {"origin", "approved_by_user"} <= set(fields)
    assert "origin" in {p["name"] for p in schema["paths"]["/agent/v1/jobs"]["get"]["parameters"]}
    assert not any("discovery" in path or "approval" in path for path in schema["paths"])


def test_starter_boards_are_all_supported():
    assert len({parse_board_url(b["url"]).key for b in STARTER_BOARDS}) == len(STARTER_BOARDS)
