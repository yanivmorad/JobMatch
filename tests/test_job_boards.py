"""
לוחות הגיוס הציבוריים (src/services/job_boards.py). בלי רשת: session מזויף עם תשובות מקוצרות
בצורה של ה-APIs האמיתיים, על חברה מומצאת (acme). Comeet: ה-sandbox מהתיעוד הרשמי.
"""
import json
from datetime import datetime, timedelta, timezone

import pytest
import requests

from services import job_boards as jb
from services.job_boards import BoardRef, Posting, fetch_board, fetch_description, matches, parse_board_url
from services.link_extractor import normalize_job_url

UTC = timezone.utc


class _Resp:
    def __init__(self, payload=None, status=200, raw=None):
        self.status_code = status
        self._raw = raw if raw is not None else json.dumps(payload).encode()
        self.read = 0
        self.closed = False

    def iter_content(self, size):
        for i in range(0, len(self._raw), size):
            chunk = self._raw[i:i + size]
            self.read += len(chunk)
            yield chunk

    def json(self):  # site_apis (תיאור של Workday) קורא כך
        return json.loads(self._raw)

    def raise_for_status(self):
        assert self.status_code < 400

    def close(self):
        self.closed = True


class _Session:
    """routes: תחילת URL -> תשובה, חריגה, או רשימת תשובות לפי הסדר. ההתאמה הארוכה ביותר מנצחת."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []  # (url, body, kwargs)

    def _answer(self, url, body, kwargs):
        self.calls.append((url, body, kwargs))
        hits = [p for p in self.routes if url.startswith(p)]
        if not hits:
            return _Resp({"error": "not found"}, 404)
        answer = self.routes[max(hits, key=len)]
        if isinstance(answer, list):
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def get(self, url, **kwargs):
        return self._answer(url, None, kwargs)

    def post(self, url, json=None, **kwargs):
        return self._answer(url, json, kwargs)

    @property
    def urls(self):
        return [c[0] for c in self.calls]


# ================================================================ parse_board_url


@pytest.mark.parametrize(
    "url, key",
    [
        ("https://boards.greenhouse.io/acme", "greenhouse:acme"),
        ("https://boards.greenhouse.io/acme/jobs/8203750?gh_src=x", "greenhouse:acme"),
        ("https://job-boards.greenhouse.io/acme/jobs/8203750", "greenhouse:acme"),
        ("https://job-boards.eu.greenhouse.io/acme/jobs/1", "greenhouse:acme"),
        ("https://boards.eu.greenhouse.io/acme", "greenhouse:acme"),
        ("https://boards.greenhouse.io/embed/job_board?for=acme&b=x", "greenhouse:acme"),
        ("https://boards.greenhouse.io/embed/job_app?for=acme&token=123", "greenhouse:acme"),
        ("https://job-boards.eu.greenhouse.io/embed/job_board/js?for=acme", "greenhouse:acme"),
        ("https://jobs.lever.co/acme", "lever:acme"),
        ("https://jobs.lever.co/acme/0808b2c0-80f7-478b-9067-812416ac0634/apply", "lever:acme"),
        ("https://jobs.eu.lever.co/acme/0808b2c0", "lever:eu/acme"),
        ("https://jobs.ashbyhq.com/Acme/9a6153da-639d-413e-b9bf-68ebf5f8c269/application", "ashby:acme"),
        ("https://jobs.ashbyhq.com/Acme%20Labs", "ashby:acme labs"),
        ("https://jobs.smartrecruiters.com/Acme2/744000169243375-qa-engineer", "smartrecruiters:acme2"),
        ("https://careers.smartrecruiters.com/Acme2", "smartrecruiters:acme2"),
        ("https://jobs.smartrecruiters.com/oneclick-ui/company/Acme2/publication/ab-1", "smartrecruiters:acme2"),
        ("https://www.comeet.com/jobs/careersapi-sandbox/E5.007", "comeet:e5.007"),
        ("https://www.comeet.com/jobs/careersapi-sandbox/E5.007/android-developer/E8.91F", "comeet:e5.007"),
        ("https://www.comeet.co/jobs/careersapi-sandbox/e5.007/", "comeet:e5.007"),
        ("https://acme.wd1.myworkdayjobs.com/Search", "workday:acme.wd1.myworkdayjobs.com/search"),
        ("https://acme.wd1.myworkdayjobs.com/en-US/Search/job/Haifa/QA_R1", "workday:acme.wd1.myworkdayjobs.com/search"),
        ("https://acme.wd1.myworkdayjobs.com/he-IL/Search/details/QA_R1", "workday:acme.wd1.myworkdayjobs.com/search"),
        ("  jobs.lever.co/acme ", "lever:acme"),
        ("HTTPS://JOBS.LEVER.CO/acme", "lever:acme"),
    ],
)
def test_parse_board_url(url, key):
    ref = parse_board_url(url)
    assert ref is not None and ref.key == key


@pytest.mark.parametrize(
    "url",
    [
        "", None, "not a url", "ftp://jobs.lever.co/acme", "http://[bad",
        "https://example.com/careers/1",
        "https://jobs.lever.co/", "https://boards.greenhouse.io", "https://jobs.ashbyhq.com/",
        "https://boards.greenhouse.io/embed/job_app?token=123",  # בלי for אין דרך לדעת איזו חברה
        "https://jobs.lever.co.evil.com/acme", "https://evil.com/jobs.lever.co/acme",
        "https://jobs.lever.co/%2e%2e%2fadmin", "https://jobs.lever.co/a%2Fb",
        "https://www.comeet.com/jobs/acme", "https://www.comeet.com/about/acme/E5.007",
        "https://acme.wd1.myworkdayjobs.com/", "https://acme.wd1.myworkdayjobs.com/en-US",
        "https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/Search/jobs",
    ],
)
def test_parse_board_url_not_supported(url):
    assert parse_board_url(url) is None


def test_company_link_and_job_link_share_a_key_and_survive_json():
    for company, job in [
        ("https://acme.wd1.myworkdayjobs.com/Search", "https://acme.wd1.myworkdayjobs.com/en-US/Search/job/Haifa/QA_R1"),
        ("https://www.comeet.com/jobs/acme/E5.007", "https://www.comeet.com/jobs/acme-new-name/E5.007/qa/11.22A"),
        ("https://jobs.ashbyhq.com/acme", "https://jobs.ashbyhq.com/Acme/9a6153da"),
    ]:
        ref = parse_board_url(company)
        assert ref.key == parse_board_url(job).key
        assert BoardRef.from_dict(json.loads(json.dumps(ref.to_dict()))) == ref


# ================================================================ הפלטפורמות

GREENHOUSE = "https://boards-api.greenhouse.io/v1/boards/acme/jobs"
LEVER = "https://api.lever.co/v0/postings/acme"
ASHBY = "https://api.ashbyhq.com/posting-api/job-board/acme"
SMART = "https://api.smartrecruiters.com/v1/companies/acme/postings"
COMEET_PAGE = "https://www.comeet.com/jobs/careersapi-sandbox/E5.007"
COMEET = "https://www.comeet.com/careers-api/2.0/company/E5.007/positions"
WORKDAY = "https://acme.wd1.myworkdayjobs.com/wday/cxs/acme/Search"
SANDBOX_TOKEN = "5E7236A0BCE5E7295111B55E70BCE"  # מהתיעוד הציבורי של Comeet

REFS = {
    "greenhouse": BoardRef("greenhouse", "acme"),
    "lever": BoardRef("lever", "acme"),
    "ashby": BoardRef("ashby", "acme"),
    "smartrecruiters": BoardRef("smartrecruiters", "acme"),
    "workday": BoardRef("workday", "acme", {"host": "acme.wd1.myworkdayjobs.com", "site": "Search"}),
}
LISTS = {"greenhouse": GREENHOUSE, "lever": LEVER, "ashby": ASHBY, "smartrecruiters": SMART, "workday": WORKDAY}


def _comeet_ref(**extra):
    return BoardRef("comeet", "careersapi-sandbox", {"uid": "E5.007", **extra})


def _greenhouse_job(**over):
    return {
        "id": 8203750, "title": "QA  Engineer ", "absolute_url": "https://job-boards.greenhouse.io/acme/jobs/8203750",
        "location": {"name": "Tel Aviv, Israel"}, "company_name": "Acme",
        "first_published": "2026-09-15T06:15:46-04:00", "updated_at": "2026-12-04T05:53:03-05:00", **over,
    }


def test_greenhouse():
    session = _Session({
        GREENHOUSE: _Resp({"jobs": [_greenhouse_job(), _greenhouse_job(id=2, absolute_url="https://job-boards.greenhouse.io/acme/jobs/2", location=None, first_published=None)], "meta": {"total": 2}}),
        f"{GREENHOUSE}/8203750": _Resp(_greenhouse_job(content="&lt;p&gt;Test &amp;amp; automate&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Python&lt;/li&gt;&lt;/ul&gt;")),
    })
    result = fetch_board(REFS["greenhouse"], session)
    assert (result.ok, result.reason, result.truncated) == (True, "ok", False)
    first, second = result.postings
    assert first == Posting(
        "8203750", "QA Engineer", "Tel Aviv, Israel", None, None,
        "https://job-boards.greenhouse.io/acme/jobs/8203750", datetime(2026, 9, 15, 10, 15, 46, tzinfo=UTC),
    )
    assert second.location is None and second.published_at == datetime(2026, 12, 4, 10, 53, 3, tzinfo=UTC)
    assert "content" not in session.urls[0]  # רשימה קלה, בלי התיאורים של כל הלוח

    text = fetch_description(REFS["greenhouse"], first, session)
    assert text.startswith("Title: QA Engineer\n") and "Company: Acme" in text
    assert "Test & automate" in text and "* Python" in text and "&lt;" not in text


def _lever_job(**over):
    return {
        "id": "0808b2c0", "text": "Data Analyst", "hostedUrl": "https://jobs.lever.co/acme/0808b2c0", "createdAt": 1779974249905,
        "categories": {"location": "Tel Aviv", "allLocations": ["Tel Aviv", "London"]}, "country": "IL", "workplaceType": "hybrid",
        "description": "<div>About Acme</div>", "lists": [{"text": "What You'll Own", "content": "<li>Dashboards</li>"}],
        "additional": "<div>Equal opportunity</div>", **over,
    }


def test_lever():
    jobs = [_lever_job(), _lever_job(id="2", workplaceType="remote", country="US", categories={"location": "New York"}),
            _lever_job(id="3", workplaceType="unspecified", categories={})]
    session = _Session({LEVER: _Resp(jobs), f"{LEVER}/0808b2c0": _Resp(_lever_job())})
    result = fetch_board(REFS["lever"], session)
    first, second, third = result.postings
    assert (first.location, first.country, first.is_remote) == ("Tel Aviv / London", "IL", False)
    assert first.published_at == datetime.fromtimestamp(1779974249.905, tz=UTC)
    assert (second.country, second.is_remote) == ("US", True)
    assert (third.location, third.is_remote) == (None, None)
    assert [p.description for p in result.postings] == [None] * 3  # לא נשמרים בלי בקשה

    text = fetch_description(REFS["lever"], first, session)
    for part in ("About Acme", "What You'll Own", "Dashboards", "Equal opportunity"):
        assert part in text


def test_lever_eu_uses_its_own_api():
    session = _Session({"https://api.eu.lever.co/v0/postings/acme": _Resp([_lever_job()])})
    assert fetch_board(parse_board_url("https://jobs.eu.lever.co/acme"), session).ok
    assert session.urls == ["https://api.eu.lever.co/v0/postings/acme?mode=json"]


def _ashby_job(**over):
    return {
        "id": "9a61", "title": "Backend Engineer", "location": "TLV", "secondaryLocations": [], "publishedAt": "2025-02-04T08:47:42.681+00:00",
        "isListed": True, "isRemote": None, "workplaceType": None,
        "address": {"postalAddress": {"addressRegion": "Israel", "addressCountry": "Israel", "addressLocality": "Tel Aviv"}},
        "jobUrl": "https://jobs.ashbyhq.com/Acme/9a61", "descriptionHtml": "<p>Build services</p>", **over,
    }


def test_ashby():
    usa = {"postalAddress": {"addressCountry": "USA", "addressLocality": "New York City"}}
    jobs = [
        _ashby_job(),
        _ashby_job(id="2", location="NYC", address=usa, isRemote=True, workplaceType="Hybrid",
                   secondaryLocations=[{"location": "Remote (Canada)", "address": {"postalAddress": {"addressCountry": "Canada"}}}]),
        _ashby_job(id="3", isListed=False),
        _ashby_job(id="4", location="Remote", address=None),
    ]
    session = _Session({ASHBY: [_Resp({"jobs": jobs}), _Resp({"jobs": jobs}), _Resp({"jobs": jobs})]})
    result = fetch_board(REFS["ashby"], session)
    assert [p.external_id for p in result.postings] == ["9a61", "2", "4"]  # משרה שלא פורסמה מדולגת
    first, second, third = result.postings
    assert (first.location, first.country, first.is_remote) == ("TLV, Tel Aviv, Israel", "IL", None)
    assert second.location == "NYC, New York City, USA / Remote (Canada), Canada"
    assert (second.country, second.is_remote) == ("US", False)  # isRemote=true, אבל Hybrid
    assert (third.location, third.country, third.is_remote) == ("Remote", None, True)
    assert "Build services" in fetch_description(REFS["ashby"], first, session)
    assert fetch_description(REFS["ashby"], Posting("gone", "x", None, None, None, "https://x", None), session) is None


def _smart_job(i, **over):
    return {
        "id": str(i), "name": f"QA Engineer {i}", "releasedDate": "2026-12-29T15:10:04.157Z",
        "location": {"city": "Tel Aviv", "country": "il", "remote": False, "fullLocation": "Tel Aviv, , Israel"}, **over,
    }


def test_smartrecruiters_pages_and_country_filter():
    session = _Session({SMART: [
        _Resp({"totalFound": 130, "content": [_smart_job(i) for i in range(100)]}),
        _Resp({"totalFound": 130, "content": [_smart_job(i) for i in range(100, 130)]}),
    ]})
    result = fetch_board(REFS["smartrecruiters"], session)
    assert result.ok and not result.truncated and len(result.postings) == 130
    assert session.urls == [f"{SMART}?limit=100&offset=0&country=il", f"{SMART}?limit=100&offset=100&country=il"]
    first = result.postings[0]
    assert (first.location, first.country, first.is_remote) == ("Tel Aviv, Israel", "IL", False)
    assert first.url == "https://jobs.smartrecruiters.com/acme/0"

    session = _Session({SMART: _Resp({"totalFound": 1, "content": [_smart_job(1)]})})
    fetch_board(REFS["smartrecruiters"], session, country=None)
    assert "country" not in session.urls[0]


def test_smartrecruiters_page_cap_marks_the_list_as_truncated(monkeypatch):
    monkeypatch.setattr(jb, "SMARTRECRUITERS_MAX_PAGES", 1)
    session = _Session({SMART: _Resp({"totalFound": 130, "content": [_smart_job(i) for i in range(100)]})})
    result = fetch_board(REFS["smartrecruiters"], session)
    assert result.ok and result.truncated and len(session.calls) == 1


def test_smartrecruiters_description():
    sections = {
        "companyDescription": {"title": "Company Description", "text": ""},
        "jobDescription": {"title": "Job Description", "text": "<p>Own the tests</p>"},
        "qualifications": {"title": "Qualifications", "text": "<ul><li>SQL</li></ul>"},
    }
    detail = {"id": "1", "active": True, "company": {"name": "Acme"}, "jobAd": {"sections": sections}}
    posting = Posting("1", "QA Engineer", "Tel Aviv", "IL", False, "https://x", None)
    text = fetch_description(REFS["smartrecruiters"], posting, _Session({f"{SMART}/1": _Resp(detail)}))
    assert "Company: Acme" in text and "Own the tests" in text and "Qualifications" in text
    assert "Company Description" not in text  # סעיף ריק
    closed = _Session({f"{SMART}/1": _Resp({**detail, "active": False})})
    assert fetch_description(REFS["smartrecruiters"], posting, closed) is None


def _comeet_job(**over):
    return {
        "name": "Android Developer", "uid": "E8.91F", "company_name": "Careers API Sandbox",
        "url_comeet_hosted_page": f"{COMEET_PAGE}/android-developer/E8.91F", "url_active_page": f"{COMEET_PAGE}/android-developer/E8.91F",
        "location": {"name": "New York", "country": "US", "city": "Brooklyn", "is_remote": False}, "workplace_type": "On-site",
        "time_updated": "2020-10-08T16:19:06Z",
        "details": [{"name": "Requirements", "value": "<p>Kotlin</p>", "order": 2}, {"name": "Description", "value": "<p>Build apps</p>", "order": 1}],
        **over,
    }


def _comeet_page(token=SANDBOX_TOKEN, tail=b""):
    head = f'<html><script>COMPANY_DATA = {{"company_uid": "E5.007", "token": "{token}", "slug": "x"}};</script>'
    return _Resp(raw=head.encode() + tail)


def test_comeet_takes_the_token_from_the_page_once():
    page = _comeet_page(tail=b"x" * 700_000)
    session = _Session({COMEET_PAGE: page, COMEET: _Resp([_comeet_job(), _comeet_job(uid="F8.912", location=None, workplace_type=None, url_active_page=None)]),
                        f"{COMEET}/E8.91F": _Resp(_comeet_job())})
    ref = _comeet_ref()
    result = fetch_board(ref, session)
    first, second = result.postings
    assert (first.external_id, first.location, first.country, first.is_remote) == ("E8.91F", "New York, Brooklyn", "US", False)
    assert first.published_at == datetime(2020, 10, 8, 16, 19, 6, tzinfo=UTC)
    assert (second.location, second.country, second.is_remote) == (None, None, None)
    assert second.url.startswith(COMEET_PAGE)
    assert session.calls[0][2]["headers"]["Accept"] == "text/html"  # עם Accept של JSON הדף עונה 406
    assert page.read < 50_000 and page.closed  # הטוקן בתחילת הדף: לא מורידים את שאר ה-750KB

    text = fetch_description(ref, first, session)
    assert text.index("Build apps") < text.index("Kotlin")  # לפי order
    assert [u.startswith(COMEET_PAGE) for u in session.urls] == [True, False, False]  # הדף נקרא פעם אחת


def _comeet_urls(*jobs):
    result = fetch_board(_comeet_ref(token=SANDBOX_TOKEN), _Session({COMEET: _Resp(list(jobs))}))
    return [p.url for p in result.postings]


def _hosted(uid):
    return f"{COMEET_PAGE}/some-title/{uid}"


@pytest.mark.parametrize(
    "active, own",
    [
        ("https://acme.example/careers/", False),  # באג חי: דף קריירה כללי, זהה לכל המשרות של החברה
        ("https://acme.example/careers/qa-engineer", False),
        ("https://acme.example/careers/qa-engineer-8c-c6b", True),
        ("https://acme.example/careers/8C.C6B/", True),
        ("https://acme.example/careers?comeet_pos=8c%2Ec6b", True),
        ("https://acme.example/careers/8c_c6b?utm_source=x", True),
        ("https://acme.example/careers/qa-18c-c6b", False),  # uid של משרה אחרת שמסתיים אותו דבר
        ("https://acme.example/careers/qa-8c-c6b1", False),
        ("http://[bad-8c-c6b", False), (None, False), ("", False), (7, False),
    ],
)
def test_comeet_active_page_is_used_only_when_it_names_the_posting(active, own):
    job = _comeet_job(uid="8C.C6B", url_active_page=active, url_comeet_hosted_page=_hosted("8C.C6B"))
    assert _comeet_urls(job) == [active if own else _hosted("8C.C6B")]


def test_comeet_active_page_shared_by_two_postings_is_not_used():
    shared = "https://acme.example/careers/8c-c6b/11-22a"
    jobs = [_comeet_job(uid=uid, url_active_page=shared, url_comeet_hosted_page=_hosted(uid)) for uid in ("8C.C6B", "11.22A")]
    assert _comeet_urls(*jobs) == [_hosted("8C.C6B"), _hosted("11.22A")]


@pytest.mark.parametrize(
    "links, expected",
    [
        # אותו דף לשתי משרות: הדף עדיין נפתח, אבל הקישורים שונים
        (["https://acme.example/careers", "https://acme.example/careers?utm_source=x"],
         ["https://acme.example/careers?posting_id=1", "https://acme.example/careers?utm_source=x&posting_id=2"]),
        # הנרמול מוריד #fragment, ולכן גם אלה זהים. ה-fragment נשאר: הוא מוביל למשרה
        (["https://acme.example/jobs?a=1#qa", "https://acme.example/jobs?a=1#dev"],
         ["https://acme.example/jobs?a=1&posting_id=1#qa", "https://acme.example/jobs?a=1&posting_id=2#dev"]),
        (["https://acme.example/careers?gh_jid=1", "https://acme.example/careers?gh_jid=2"],
         ["https://acme.example/careers?gh_jid=1", "https://acme.example/careers?gh_jid=2"]),
    ],
)
def test_postings_of_one_board_never_share_a_link(links, expected):
    jobs = [_greenhouse_job(id=i, absolute_url=url) for i, url in enumerate(links, 1)]
    postings = fetch_board(REFS["greenhouse"], _Session({GREENHOUSE: _Resp({"jobs": jobs})})).postings
    assert [p.url for p in postings] == expected
    assert len({normalize_job_url(p.url) for p in postings}) == len(postings)


def test_the_same_posting_twice_is_returned_once():
    pages = [_Resp({"totalFound": 3, "content": [_smart_job(1), _smart_job(2)]}), _Resp({"totalFound": 3, "content": [_smart_job(2)]})]
    result = fetch_board(REFS["smartrecruiters"], _Session({SMART: pages}))
    assert [(p.external_id, p.url[-2:]) for p in result.postings] == [("1", "/1"), ("2", "/2")]


def test_comeet_stored_token_that_was_rejected_is_replaced():
    session = _Session({COMEET_PAGE: _comeet_page(), COMEET: [_Resp({}, 401), _Resp([_comeet_job()])]})
    ref = _comeet_ref(token="OLDTOKEN1")
    assert fetch_board(ref, session).ok
    assert ref.extra["token"] == SANDBOX_TOKEN
    # תקלת שרת היא לא טוקן פסול: לא מורידים את הדף
    session = _Session({COMEET: _Resp({}, 503)})
    assert fetch_board(_comeet_ref(token="OLDTOKEN1"), session).reason == "http_503"
    assert len(session.calls) == 1


def test_comeet_token_never_reaches_reason_or_repr():
    ref = _comeet_ref(token=SANDBOX_TOKEN)
    session = _Session({COMEET: requests.ConnectionError(f"Max retries: /positions?token={SANDBOX_TOKEN}")})
    result = fetch_board(ref, session)
    assert not result.ok and SANDBOX_TOKEN not in result.reason
    assert SANDBOX_TOKEN not in repr(ref) and SANDBOX_TOKEN not in str(ref)
    no_token = fetch_board(_comeet_ref(), _Session({COMEET_PAGE: _Resp(raw=b"<html></html>")}))
    assert (no_token.ok, no_token.reason) == (False, "comeet_token_missing")


# --- Workday ---

_COUNTRY_FACET = {"facetParameter": "Country", "values": [{"descriptor": "United States of America", "id": "us1", "count": 528},
                                                          {"descriptor": "Israel", "id": "il1", "count": 45}]}


def _workday_page(start, count, total, facets=()):
    jobs = [{"title": f"QA Engineer {i}", "externalPath": f"/job/Yavne-Israel/QA-Engineer_{i}-1", "locationsText": "Yavne, Israel",
             "postedOn": "Posted 5 Days Ago"} for i in range(start, start + count)]
    return _Resp({"total": total, "jobPostings": jobs, "facets": list(facets)})


def test_workday_filters_by_country_and_pages():
    session = _Session({f"{WORKDAY}/jobs": [
        _workday_page(900, 20, 1230, [_COUNTRY_FACET]),  # הדף הלא מסונן: רק כדי לקבל את ה-facets
        _workday_page(0, 20, 45), _workday_page(20, 20, 0), _workday_page(39, 6, 0),  # total=0 מהדף השני, ומשרה 39 חוזרת
    ]})
    result = fetch_board(REFS["workday"], session)
    assert (result.ok, result.truncated, len(result.postings)) == (True, False, 45)
    bodies = [b for _, b, _ in session.calls]
    assert [(b["limit"], b["offset"]) for b in bodies] == [(20, 0), (20, 0), (20, 20), (20, 40)]
    assert [b["appliedFacets"] for b in bodies] == [{}] + [{"Country": ["il1"]}] * 3
    first = result.postings[0]
    assert (first.external_id, first.location, first.country) == ("0-1", "Yavne, Israel", "IL")
    assert first.url == "https://acme.wd1.myworkdayjobs.com/Search/job/Yavne-Israel/QA-Engineer_0-1"
    assert timedelta(days=5) <= datetime.now(UTC) - first.published_at < timedelta(days=5, minutes=5)


def test_workday_page_cap(monkeypatch):
    monkeypatch.setattr(jb, "WORKDAY_MAX_PAGES", 2)
    session = _Session({f"{WORKDAY}/jobs": [_workday_page(0, 20, 1230), _workday_page(20, 20, 1230)]})
    result = fetch_board(REFS["workday"], session, country=None)
    assert result.ok and result.truncated and len(result.postings) == 40 and len(session.calls) == 2


def test_workday_nested_and_site_level_facets():
    nested = [{"facetParameter": "locationMainGroup", "values": [
        {"facetParameter": "locations", "values": [{"descriptor": "Israel, Haifa", "id": "s1"}, {"descriptor": "Austin", "id": "s2"}]},
        {"facetParameter": "locationCountry", "values": [{"descriptor": "Israel", "id": "c1"}]},
    ]}]
    assert jb._workday_facet(nested, "IL") == ("locationCountry", ["c1"])
    sites = [{"facetParameter": "locations", "values": [{"descriptor": "Haifa", "id": "s1"}, {"descriptor": "Austin", "id": "s2"},
                                                        {"descriptor": "Tel-Aviv, Israel", "id": "s3"}]}]
    assert jb._workday_facet(sites, "IL") == ("locations", ["s1", "s3"])
    assert jb._workday_facet([{"facetParameter": "timeType", "values": [{"descriptor": "Full time", "id": "f"}]}], "IL") is None
    assert jb._workday_facet(None, "IL") is None
    # סינון לפי אתרים תלוי בשמות שאנחנו מכירים: הרשימה מסומנת כחלקית
    session = _Session({f"{WORKDAY}/jobs": [_workday_page(0, 20, 300, sites), _workday_page(0, 3, 3)]})
    assert fetch_board(REFS["workday"], session).truncated


def test_workday_without_jobs_in_the_country_is_empty_and_stops():
    facet = {"facetParameter": "Country", "values": [{"descriptor": "Singapore", "id": "sg", "count": 144}]}
    session = _Session({f"{WORKDAY}/jobs": _workday_page(0, 20, 144, [facet])})
    result = fetch_board(REFS["workday"], session)
    assert (result.ok, result.postings, result.reason, len(session.calls)) == (True, [], "empty", 1)


def test_workday_multiple_locations_and_remote():
    jobs = [{"title": "QA", "externalPath": "/job/QA_R1", "locationsText": "3 Locations", "remoteType": "Fully Remote", "postedOn": "Posted 30+ Days Ago"},
            {"title": "QA", "externalPath": "/job/no-id", "locationsText": "Remote, Israel"}]
    result = fetch_board(REFS["workday"], _Session({f"{WORKDAY}/jobs": _Resp({"total": 2, "jobPostings": jobs})}))
    first, second = result.postings
    assert (first.external_id, first.location, first.is_remote) == ("R1", None, True)
    assert datetime.now(UTC) - first.published_at >= timedelta(days=30)
    assert (second.external_id, second.is_remote, second.published_at) == ("/job/no-id", True, None)


def test_workday_description_uses_site_apis():
    posting = Posting("1-1", "QA", None, "IL", None, "https://acme.wd1.myworkdayjobs.com/Search/job/Yavne/QA_1-1", None)
    detail = {"jobPostingInfo": {"title": "QA", "jobDescription": "<p>Own the tests</p>"}, "hiringOrganization": {"name": "Acme"}}
    session = _Session({f"{WORKDAY}/job/Yavne/QA_1-1": _Resp(detail)})
    assert "Own the tests" in fetch_description(REFS["workday"], posting, session)
    assert fetch_description(REFS["workday"], posting, _Session({})) is None


# ================================================================ keep_description


@pytest.mark.parametrize("platform, job, api", [("lever", _lever_job, LEVER), ("ashby", _ashby_job, ASHBY)])
def test_keep_description_only_for_chosen_postings(platform, job, api):
    jobs = [job(id="1"), job(id="2")]
    session = _Session({api: _Resp(jobs if platform == "lever" else {"jobs": jobs})})
    first, second = fetch_board(REFS[platform], session, keep_description=lambda p: p.external_id == "2").postings
    assert first.description is None
    assert second.description.startswith(f"Title: {second.title}\n")
    assert len(session.calls) == 1


def test_keep_description_comeet_and_malformed_description():
    session = _Session({COMEET: _Resp([_comeet_job(), _comeet_job(uid="2", details="oops"), _comeet_job(uid="3", details=[])])})
    postings = fetch_board(_comeet_ref(token=SANDBOX_TOKEN), session, keep_description=lambda p: True).postings
    assert "Kotlin" in postings[0].description
    # תיאור פגום או חסר לא מפיל את המשרה, ולא יוצר "תיאור" שהוא רק כותרת
    assert [p.description for p in postings[1:]] == [None, None]


# ================================================================ כישלון מול לוח ריק


@pytest.mark.parametrize("platform", list(REFS))
@pytest.mark.parametrize(
    "answer, reason",
    [
        (_Resp({}, 404), "not_found"),
        (_Resp({}, 429), "http_429"),
        (_Resp({}, 503), "http_503"),
        (requests.ConnectTimeout("x"), "network: ConnectTimeout"),
        (requests.ConnectionError("x"), "network: ConnectionError"),
        (_Resp(raw=b"<html>maintenance</html>"), "bad_json"),
        (_Resp(raw=b""), "bad_json"),
        (_Resp({"error": "x"}), "unexpected_json"),
        (_Resp("text"), "unexpected_json"),
        (_Resp(None), "unexpected_json"),
    ],
)
def test_failure_is_not_an_empty_board(platform, answer, reason):
    result = fetch_board(REFS[platform], _Session({LISTS[platform]: answer}))
    assert (result.ok, result.postings, result.reason) == (False, [], reason)


@pytest.mark.parametrize(
    "platform, payload, reason",
    [
        ("greenhouse", {"jobs": [], "meta": {"total": 0}}, "empty"),
        ("lever", [], "empty"),
        ("workday", {"total": 0, "jobPostings": [], "facets": []}, "empty"),
        # כאן גם חברה שלא קיימת עונה רשימה ריקה
        ("ashby", {"jobs": [], "apiVersion": "1"}, "empty_unconfirmed"),
        ("smartrecruiters", {"offset": 0, "limit": 100, "totalFound": 0, "content": []}, "empty_unconfirmed"),
    ],
)
def test_empty_board_is_ok(platform, payload, reason):
    result = fetch_board(REFS[platform], _Session({LISTS[platform]: _Resp(payload)}))
    assert (result.ok, result.postings, result.reason) == (True, [], reason)


def test_changed_item_shape_is_a_failure_but_one_bad_item_is_skipped():
    renamed = [{"jobId": 1, "name": "QA"}, {"jobId": 2, "name": "Dev"}]
    assert fetch_board(REFS["greenhouse"], _Session({GREENHOUSE: _Resp({"jobs": renamed})})).reason == "unexpected_json"
    mixed = [_greenhouse_job(), {"id": 2}, None, _greenhouse_job(id=3, absolute_url="javascript:alert(1)")]
    result = fetch_board(REFS["greenhouse"], _Session({GREENHOUSE: _Resp({"jobs": mixed})}))
    assert result.ok and [p.external_id for p in result.postings] == ["8203750"]


def test_failure_in_a_later_page_fails_the_board():
    pages = [_Resp({"totalFound": 130, "content": [_smart_job(i) for i in range(100)]}), _Resp({}, 500)]
    result = fetch_board(REFS["smartrecruiters"], _Session({SMART: pages}))
    assert (result.ok, result.postings, result.reason) == (False, [], "http_500")


def test_response_size_cap_stops_the_download(monkeypatch):
    monkeypatch.setattr(jb, "MAX_RESPONSE_BYTES", 100_000)
    big = _Resp(raw=b"[" + b" " * 5_000_000 + b"]")
    result = fetch_board(REFS["lever"], _Session({LEVER: big}))
    assert (result.ok, result.reason) == (False, "too_large")
    assert big.read < 150_000 and big.closed


def test_slow_response_is_abandoned(monkeypatch):
    monkeypatch.setattr(jb, "MAX_TOTAL_SECONDS", -1)
    result = fetch_board(REFS["lever"], _Session({LEVER: _Resp([])}))
    assert (result.ok, result.reason) == (False, "network: too slow")


def test_every_request_has_a_timeout_and_streams():
    session = _Session({GREENHOUSE: _Resp({"jobs": []}), f"{WORKDAY}/jobs": _Resp({"total": 0, "jobPostings": []})})
    fetch_board(REFS["greenhouse"], session)
    fetch_board(REFS["workday"], session)
    assert [(k["timeout"], k["stream"]) for _, _, k in session.calls] == [(15, True)] * 2


def test_unknown_platform_and_description_errors_do_not_raise():
    assert not fetch_board(BoardRef("nope", "acme"), _Session({})).ok
    posting = Posting("1", "QA", None, None, None, "https://x", None)
    for ref in REFS.values():
        assert fetch_description(ref, posting, _Session({"https://": requests.ConnectionError("x")})) is None


# ================================================================ matches


def _p(title="QA Engineer", location="Tel Aviv", country="IL", is_remote=None):
    return Posting("1", title, location, country, is_remote, "https://x", None)


def _title(title, include, exclude=()):
    return matches(_p(title), include, exclude, [], False)[0]


@pytest.mark.parametrize(
    "title, term, expected",
    [
        ("Senior QA Engineer", "qa", True),
        ("Qatar Sales Manager", "QA", False),
        ("QA/Automation Engineer", "QA", True),
        ("C++ Developer", "C++", True),
        ("Developer (C++17)", "c++", True),
        ("C Developer", "C++", False),
        ("C++ Developer", "C", False),
        ("C# Developer", "C", False),
        ("Embedded C/C++ Developer", "C", True),
        ("R&D Manager", "R", False),
        ("Head of R&D", "R&D", True),
        (".NET Developer", ".NET", True),
        ("ASP.NET Developer", ".net", True),
        ("Network Engineer", ".NET", False),
        ("Full-Stack Developer", "full stack", True),
        ("Full Stack Developer", "Full-Stack", True),
        ("Fullstack Developer", "full stack", False),
        ("Seniority Researcher", "senior", False),
        ("Product Data Analyst", "data analyst", True),
        ("Data Science Analyst", "data analyst", False),
        ("מפתח/ת תוכנה", "מפתח", True),
        ("דרוש/ה אנליסט/ית נתונים", "אנליסט", True),
        ("מנהל/ת מו״פ", 'מו"פ', True),
        ("בודק תוכנה QA", "בודק תוכנה", True),
        ("\u200fבודק\u200f תוכנה", "בודק תוכנה", True),
    ],
)
def test_matches_title_terms(title, term, expected):
    assert _title(title, [term]) is expected


_MANAGER = ("מנהל", "מנהלת", "מנהל/ת", "מנהל.ת", "מנהל /ת", "מנהל(ת)")


@pytest.mark.parametrize("term", _MANAGER)
@pytest.mark.parametrize("form", [*_MANAGER, "המנהל", "למנהלת", "ומנהל/ת"])
def test_hebrew_gender_forms_and_prefixes_are_one_word(form, term):
    assert _title(f"דרוש/ה {form} לקוחות", [f"{term} לקוחות"])
    assert not _title(f"QA {form}", ["QA"], [term])  # אותו כלל גם ב-exclude


@pytest.mark.parametrize(
    "title, term",
    [
        ("נציגה לשירות לקוחות", "נציג"), ("נציג.ה", "נציגה"), ("נציג/ת שירות", "נציג"), ("רכזת גיוס", "רכז"), ("רכז/ת גיוס", "רכזת"),
        ("יועצת הטמעה", "יועץ"), ("יועץ/ת", "יועצת"), ("סוכנת מכירות", "סוכן"), ("מתאמת פגישות", "מתאם"), ("מדריכה", "מדריך"),
        ("אנליסטית", "אנליסט"), ("אנליסט/ית נתונים", "אנליסטית"), ("סטודנטית", "סטודנט"), ("מתכנתת", "מתכנת"), ("מתכנת/ת", "מתכנתת"),
        ("אחראית משמרת", "אחראי"), ("יועצת משפטית", "יועץ משפטי"), ("מנהל המכירות", "מנהל מכירות"), ("נציג לשירות ומכירות", "מכירות"),
        ("מנהלת מערכת", "מערכת"), ("ניהול המערכת", "מערכת"), ("מפתח תוכנה", "תוכנה"), ("לרכז", "רכז"),
    ],
)
def test_hebrew_title_matches(title, term):
    assert _title(title, [term])


@pytest.mark.parametrize(
    "title, term",
    [
        ("עובד/ת מנהלה", "מנהל"), ("עוזרת מנהלית", "מנהל"), ("עוזר/ת מנהלי/ת", "מנהל"), ("מנהלים", "מנהל"), ("ניהול", "מנהל"),
        ("מנהל מרכז שירות", "רכז"), ("מחשב", "חשב"), ("מבקרת פנים", "בקר"), ("מכתב", "כתב"),  # מ' לפני מילה קצרה
        ("מנהל מערכת", "מערך"), ("מנהל המערכת", "מערך"), ("מנהל תוכן", "תוכנה"), ("מפתח תוכנה", "תוכן"), ("חברת הייטק", "חבר"),
        ("מכירות", "מכירה"), ("לקוחות", "לקוח"), ("ושלמנהל", "מנהל"),  # אות שימוש אחת בלבד
    ],
)
def test_hebrew_title_false_friends(title, term):
    assert not _title(title, [term])


def test_matches_exclude_wins_and_empty_include_never_matches():
    assert _title("Senior QA Engineer", ["QA"], ["student"])
    ok, why = matches(_p("Senior QA Engineer"), ["QA"], ["Senior"], [], False)
    assert not ok and "Senior" in why
    assert not _title("מנהל QA", ["QA"], ["מנהל"])
    for include in ([], None, ["", "  "]):
        ok, why = matches(_p(), include, [], [], True)
        assert not ok and why
    assert _title("QA Engineer", ["QA"], ["", None])  # ערך ריק ב-exclude לא חוסם הכול


@pytest.mark.parametrize("wanted", ["ישראל", "Israel", "IL", "israel"])
@pytest.mark.parametrize(
    "location, country, expected",
    [
        ("Tel Aviv-Yafo", None, True), ("TLV", None, True), ("תל אביב", None, True), ("Migdal Ha'emek", None, True),
        ("Petach-Tikva", None, True), ("Be'er Sheva", None, True), ("באר שבע", None, True),
        ("HQ", "IL", True), (None, "IL", True), ("Berlin / Haifa", "DE", True), ("Israel", None, True),
        ("Chicago, IL", None, False), ("Chicago, IL", "US", False), ("Berlin", None, False), ("Berlin", "DE", False), (None, "US", False),
    ],
)
def test_matches_israel(wanted, location, country, expected):
    assert matches(_p(location=location, country=country), ["QA"], [], [wanted], False)[0] is expected


def test_matches_city():
    def go(location, country, *wanted):
        return matches(_p(location=location, country=country), ["QA"], [], wanted, False)

    assert go("Tel Aviv-Yafo, Tel Aviv District, Israel", "IL", "תל אביב")[0]
    assert go("הרצליה", None, "Herzliya")[0]
    assert not go("Haifa, Israel", "IL", "תל אביב")[0]
    assert go("Haifa, Israel", "IL", "תל אביב", "חיפה")[0]
    ok, why = go("Israel", "IL", "תל אביב")  # העיר לא ידועה: לא פוסלים, ואומרים את זה
    assert ok and "העיר לא צוינה" in why
    assert go("Berlin", "DE", "Germany")[0] and go("Berlin", None, "berlin")[0]
    assert go("עומר", None, "עומר")[0]  # יישוב שלא ברשימה


@pytest.mark.parametrize(
    "region, inside, outside",
    [
        ("מרכז", ("Tel Aviv-Yafo, Israel", "פתח תקווה", "Herzliya", "Rishon LeZion"), ("Haifa", "Netanya, Israel", "באר שבע")),
        ("אזור המרכז", ("Ramat Gan",), ("Jerusalem",)),
        ("center", ("גבעתיים",), ("Yokneam",)),
        ("שרון", ("Ra'anana", "הרצליה", "Kfar Saba", "נתניה"), ("Tel Aviv", "Rehovot")),
        ("השרון", ("Hod HaSharon",), ("Holon",)),
        ("שפלה", ("Rehovot", "יבנה", "Lod"), ("Tel Aviv", "Haifa")),
        ("ירושלים", ("Jerusalem, Israel", "בית שמש"), ("Tel Aviv",)),
        ("צפון", ("Haifa", "Migdal Ha'emek, Israel", "יקנעם"), ("Tel Aviv", "Ashdod")),
        ("צפון הארץ", ("כרמיאל",), ("אילת",)),
        ("North", ("Caesarea",), ("Beer Sheva",)),
        ("דרום", ("Be'er Sheva, Israel", "אשדוד"), ("Haifa", "Tel Aviv")),
        ("south", ("Kiryat Gat",), ("Netanya",)),
    ],
)
def test_matches_region(region, inside, outside):
    for location in inside:
        assert matches(_p(location=location), ["QA"], [], [region], False)[0], location
        assert matches(_p(location=location, country=None), ["QA"], [], [region], False)[0], location
    for location in outside:
        assert not matches(_p(location=location), ["QA"], [], [region], False)[0], location
    assert not matches(_p(location="Berlin", country="DE"), ["QA"], [], [region], False)[0]
    ok, why = matches(_p(location="Kfar Blum, Israel"), ["QA"], [], [region], False)
    assert ok and "האזור לא ידוע" in why


def test_city_with_a_region_word_in_its_name_is_still_a_city():
    assert not matches(_p(location="Netanya"), ["QA"], [], ["הוד השרון"], False)[0]
    assert not matches(_p(location="Netanya"), ["QA"], [], ["רמת השרון"], False)[0]


@pytest.mark.parametrize("wanted", ["מרכז", "חיפה", "ישראל"])
@pytest.mark.parametrize(
    "location, country, expected",
    [
        ("Kfar Blum", "IL", True), ("Kfar Blum, Israel", None, True), ("כפר בלום", None, True), ("Berlin / Kfar Blum, Israel", "DE", True),
        ("Kfar Blum", None, False),  # באנגלית ובלי מדינה אין סימן שזה בארץ; הסיבה מציגה את המיקום
        ("ברלין, גרמניה", None, False), ("ברלין", "DE", False),
    ],
)
def test_unknown_place_in_israel_is_not_rejected_silently(wanted, location, country, expected):
    ok, why = matches(_p(location=location, country=country), ["QA"], [], [wanted], False)
    assert ok is expected
    assert location in why or "לא ידוע" in why or "תואם" in why


def test_hebrew_remote_is_not_a_place():
    assert not matches(_p(location="עבודה מרחוק", country=None), ["QA"], [], ["מרכז"], False)[0]
    assert matches(_p(location="עבודה מרחוק", country=None), ["QA"], [], ["מרכז"], True)[0]


def test_matches_unknown_location_passes_and_says_so():
    for location in (None, "", "Multiple Locations"):
        ok, why = matches(_p(location=location, country=None), ["QA"], [], ["ישראל"], False)
        assert ok and "מיקום לא ידוע" in why
    assert matches(_p(location="Berlin", country="DE"), ["QA"], [], [], False)[0]  # בלי הגבלת מיקום


@pytest.mark.parametrize(
    "location, country, is_remote, expected",
    [
        ("Remote", None, True, True),
        (None, None, True, True),
        ("Remote - EMEA", None, None, True),
        ("Worldwide", None, True, True),
        ("Remote, Israel", None, None, True),
        ("Remote (US)", None, None, False),
        ("US, Remote", None, None, False),
        ("Remote", "US", True, False),
        ("Austria, Germany - Remote", None, True, False),
        ("Remote - Europe", None, True, False),
        ("New York, NY (Remote)", None, True, False),
        ("New York / Remote", None, False, True),
        ("Remote (Germany / Israel)", None, True, True),
        ("Berlin", "DE", False, False),
    ],
)
def test_matches_remote(location, country, is_remote, expected):
    posting = _p(location=location, country=country, is_remote=is_remote)
    assert matches(posting, ["QA"], [], ["ישראל"], True)[0] is expected
    assert matches(posting, ["QA"], [], ["חיפה"], True)[0] is expected


def test_matches_remote_needs_allow_remote_unless_the_location_fits():
    remote = _p(location="Remote", country=None, is_remote=True)
    assert not matches(remote, ["QA"], [], ["ישראל"], False)[0]
    assert not matches(remote, ["QA"], [], [], False)[0]
    assert matches(remote, ["QA"], [], [], True)[0]
    assert matches(_p(location="Tel Aviv (Remote)", is_remote=True), ["QA"], [], ["ישראל"], False)[0]


def test_matches_is_deterministic_and_does_not_change_the_posting():
    posting = _p()
    results = {matches(posting, ["QA"], ["x"], ["ישראל"], True) for _ in range(3)}
    assert len(results) == 1 and posting == _p()
