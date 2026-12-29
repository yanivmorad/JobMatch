"""
כל המשרות הפתוחות של חברה, מה-API הציבורי של לוח הגיוס שלה (בלי מפתח, בלי דפדפן, בלי Gemini/Jina).

    ref = parse_board_url("https://jobs.lever.co/acme/123")   # קישור לחברה או למשרה; None = לא נתמך
    result = fetch_board(ref, session)                        # לא זורק. ok=False -> reason
    ok, why = matches(posting, include, exclude, locations, allow_remote)
    text = posting.description or fetch_description(ref, posting, session)

ספרייה בלבד: בלי DB ובלי worker. הקריאות סינכרוניות (requests), ולכן מתוך async מריצים ב-to_thread.

שרת חלש (0.1 CPU, 512MB): לכל תשובה יש תקרת גודל, הדפדוף מוגבל, והתיאורים לא נשמרים בזיכרון
אלא אם הקורא ביקש אותם (keep_description).
"""
import html as html_lib
import json
import re
import time
import unicodedata
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Callable, Iterable, List, Optional, Tuple
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

import requests

from scraper_service.site_apis import _WORKDAY_LOCALE, _document, fetch_from_site_api

TIMEOUT = 15  # חיבור, והמתנה לכל קטע של התשובה
MAX_TOTAL_SECONDS = 60  # תשובה שמטפטפת לאט לא מחזיקה את ה-worker
MAX_RESPONSE_BYTES = 12 * 1024 * 1024  # אחרי פתיחת gzip. Lever של חברה גדולה החזיר 6MB
_CHUNK = 16 * 1024

SMARTRECRUITERS_PAGE = 100
SMARTRECRUITERS_MAX_PAGES = 10
WORKDAY_PAGE = 20  # המקסימום ש-Workday מקבל
WORKDAY_MAX_PAGES = 20

DEFAULT_COUNTRY = "IL"

_HEADERS = {"User-Agent": "Mozilla/5.0 (JobMatch)", "Accept-Language": "en-US,en;q=0.9"}


@dataclass
class BoardRef:
    """לוח של חברה. key יציב וייחודי (לזיהוי כפילויות), to_dict/from_dict לשמירה כ-JSON."""

    platform: str  # greenhouse / lever / ashby / smartrecruiters / comeet / workday
    slug: str  # כמו שהופיע בקישור (לא מורידים רישיות: יש פלטפורמות שמבחינות)
    extra: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        if self.platform == "comeet":
            ident = self.extra["uid"]  # ה-slug משתנה עם שם החברה, ה-uid לא
        elif self.platform == "workday":
            ident = f"{self.extra['host']}/{self.extra['site']}"
        elif self.extra.get("region"):
            ident = f"{self.extra['region']}/{self.slug}"
        else:
            ident = self.slug
        return f"{self.platform}:{ident}".lower()

    def to_dict(self) -> dict:
        return {"platform": self.platform, "slug": self.slug, "extra": dict(self.extra)}

    @classmethod
    def from_dict(cls, data: dict) -> "BoardRef":
        return cls(data["platform"], data["slug"], dict(data.get("extra") or {}))

    def __repr__(self) -> str:  # בלי extra: ב-Comeet יש שם טוקן, והוא לא אמור להגיע ללוג
        return f"BoardRef({self.key})"


@dataclass(slots=True)
class Posting:
    external_id: str
    title: str
    location: Optional[str]  # כמה מיקומים מופרדים ב-" / ". None = לא ידוע
    country: Optional[str]  # קוד ISO בן 2 אותיות כשאפשר
    is_remote: Optional[bool]  # None = הלוח לא אומר
    url: str
    published_at: Optional[datetime]  # UTC. ב-Comeet: מועד העדכון; ב-Workday: משוער, מטקסט יחסי
    description: Optional[str] = None  # באותו פורמט של site_apis: "Title: ...\n\n<markdown>"


@dataclass
class BoardResult:
    """
    reason כש-ok: "ok" / "empty" / "empty_unconfirmed" (Ashby ו-SmartRecruiters עונים רשימה ריקה
    גם על חברה שלא קיימת). אחרת: "not_found" / "http_503" / "network: ..." / "too_large" / "bad_json" ...
    truncated: הרשימה אולי חלקית (תקרת דפים, או סינון Workday לפי אתרים). אסור להסיק שמשרה שחסרה ברשימה נסגרה.
    """

    ok: bool
    postings: List[Posting]
    reason: str
    truncated: bool = False


class _BoardError(Exception):
    def __init__(self, reason: str, status: Optional[int] = None):
        super().__init__(reason)
        self.reason = reason
        self.status = status


# ---------------------------------------------------------------- זיהוי קישור

_SLUG = re.compile(r"^\w[\w .&+-]{0,99}$")
_COMEET_UID = re.compile(r"^[0-9A-Za-z]{1,6}\.[0-9A-Za-z]{1,6}$")
_GREENHOUSE_HOSTS = {
    # גם לוחות של אזור ה-EU מוגשים מ-boards-api.greenhouse.io (נבדק חי), ולכן האזור לא נשמר
    f"{prefix}{region}.greenhouse.io" for prefix in ("boards", "job-boards") for region in ("", ".eu")
}
_LEVER_HOSTS = {"jobs.lever.co": None, "jobs.eu.lever.co": "eu"}


def parse_board_url(url: str) -> Optional[BoardRef]:
    """קישור לדף החברה או למשרה בודדת -> BoardRef. פלטפורמה לא מוכרת / קישור בלי חברה -> None."""
    url = (url or "").strip()
    if "://" not in url:
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https"):
        return None
    path = [unquote(s) for s in parts.path.split("/") if s]

    if host in _GREENHOUSE_HOSTS:
        slug = parse_qs(parts.query).get("for", [""])[0] if path[:1] == ["embed"] else _first(path)
        return _ref("greenhouse", slug)
    if host in _LEVER_HOSTS:
        region = _LEVER_HOSTS[host]
        return _ref("lever", _first(path), {"region": region} if region else {})
    if host == "jobs.ashbyhq.com":
        return _ref("ashby", _first(path))
    if host in ("jobs.smartrecruiters.com", "careers.smartrecruiters.com"):
        if path[:2] == ["oneclick-ui", "company"]:  # .../oneclick-ui/company/{slug}/publication/{uuid}
            path = path[2:]
        return _ref("smartrecruiters", _first(path))
    if host in ("www.comeet.com", "comeet.com", "www.comeet.co", "comeet.co"):
        if len(path) >= 3 and path[0] == "jobs" and _COMEET_UID.match(path[2]):
            return _ref("comeet", path[1], {"uid": path[2].upper()})
        return None
    if host.endswith(".myworkdayjobs.com"):
        if path and _WORKDAY_LOCALE.match(path[0]):
            path = path[1:]
        if not path or path[0] == "wday" or not _SLUG.match(path[0]):
            return None
        return _ref("workday", host.split(".")[0], {"host": host, "site": path[0]})
    return None


def _first(path: List[str]) -> str:
    return path[0] if path else ""


def _ref(platform: str, slug: str, extra: Optional[dict] = None) -> Optional[BoardRef]:
    slug = slug.strip()
    return BoardRef(platform, slug, extra or {}) if _SLUG.match(slug) else None


# ---------------------------------------------------------------- HTTP


def _read(session, url: str, body: Optional[dict] = None, accept: str = "application/json", until=None) -> bytearray:
    """
    גוף התשובה, עד MAX_RESPONSE_BYTES. until: regex על bytes; מפסיקים להוריד ברגע שהוא נמצא.
    הסיבות בלי ה-URL: ב-Comeet יש בו טוקן, וחריגות של requests כוללות את ה-URL בטקסט.
    """
    kwargs = {"headers": {**_HEADERS, "Accept": accept}, "timeout": TIMEOUT, "stream": True}
    deadline = time.monotonic() + MAX_TOTAL_SECONDS
    data = bytearray()
    try:
        res = session.get(url, **kwargs) if body is None else session.post(url, json=body, **kwargs)
        with closing(res):
            if res.status_code in (404, 410):
                raise _BoardError("not_found", res.status_code)
            if res.status_code != 200:
                raise _BoardError(f"http_{res.status_code}", res.status_code)
            for chunk in res.iter_content(_CHUNK):
                data += chunk
                if len(data) > MAX_RESPONSE_BYTES:
                    raise _BoardError("too_large")
                # רק הקטע החדש (עם חפיפה), אחרת סורקים שוב ושוב את כל מה שכבר ירד
                if until is not None and until.search(data, max(0, len(data) - len(chunk) - 256)):
                    break
                if time.monotonic() > deadline:
                    raise _BoardError("network: too slow")
    except requests.RequestException as e:
        raise _BoardError(f"network: {type(e).__name__}") from None
    return data


def _json(session, url: str, body: Optional[dict] = None):
    raw = _read(session, url, body)
    try:
        return json.loads(raw)
    except ValueError:
        raise _BoardError("bad_json") from None


def _items(data, key: Optional[str] = None) -> list:
    """רשימת המשרות מתוך התשובה. מבנה אחר הוא כישלון, ולא לוח ריק."""
    if key:
        data = data.get(key) if isinstance(data, dict) else None
    if not isinstance(data, list):
        raise _BoardError("unexpected_json")
    return data


def _total(data: dict, key: str) -> int:
    total = data.get(key)
    if not isinstance(total, int):
        raise _BoardError("unexpected_json")
    return total


def _collect(items: list, parse: Callable[[dict], Optional[Posting]], text=None, keep=None) -> List[Posting]:
    """
    פריט פגום מדולג, אבל אם אף פריט לא תקין המבנה השתנה: כישלון, ולא לוח ריק.
    text: בונה תיאור מהפריט עצמו (כשהוא ממילא בתשובה), רק למשרות ש-keep בחר.
    """
    out, dropped = [], 0
    for item in items:
        try:
            posting = parse(item)
        except (AttributeError, KeyError, TypeError, ValueError):
            dropped += 1
            continue
        if posting is None:
            continue
        if text and keep and keep(posting):
            try:
                posting.description = text(posting, item)
            except (AttributeError, KeyError, TypeError, ValueError):
                pass  # המשרה עצמה תקינה; fetch_description יכול לנסות שוב
        out.append(posting)
    if dropped and not out:
        raise _BoardError("unexpected_json")
    return out


# ---------------------------------------------------------------- שדות


def _posting(external_id, title, url, location=None, country=None, is_remote=None, published_at=None) -> Posting:
    title = " ".join((title or "").split())
    if not external_id or not title or not str(url or "").startswith(("https://", "http://")):
        raise ValueError("posting without id / title / url")
    location = location or None
    if is_remote is None and location and _is_remote_text(_norm(location)):
        is_remote = True
    return Posting(str(external_id), title, location, _country_code(country), is_remote, url, published_at)


def _join(values: Iterable, sep: str) -> str:
    """איחוד בלי ריקים ובלי כפילויות, בסדר המקורי."""
    return sep.join(dict.fromkeys(v.strip() for v in values if isinstance(v, str) and v.strip()))


def _iso_date(value) -> Optional[datetime]:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _ms_date(value) -> Optional[datetime]:
    try:
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _workday_date(text, now: Optional[datetime] = None) -> Optional[datetime]:
    """'Posted Today' / 'Posted Yesterday' / 'Posted 5 Days Ago' / 'Posted 30+ Days Ago' (לפחות 30) -> משוער."""
    text = (text or "").lower()
    m = re.search(r"(\d+)\+? day", text)
    days = 0 if "today" in text else 1 if "yesterday" in text else int(m.group(1)) if m else None
    return None if days is None else (now or datetime.now(timezone.utc)) - timedelta(days=days)


def _workplace_remote(value) -> Optional[bool]:
    """'Remote' -> True, 'Hybrid' / 'on-site' -> False, 'unspecified' / חסר -> None."""
    value = (value or "").lower()
    if not value or value == "unspecified":
        return None
    return "remote" in value and "hybrid" not in value


def _describe(posting: Posting, body_html: str, company: Optional[str] = None) -> Optional[str]:
    """None כשאין תיאור: ציון על סמך כותרת בלבד מטעה (כבר קרה ב-HireMeTech)."""
    if not re.sub(r"<[^>]*>|&nbsp;", "", body_html).strip():
        return None
    return _document(posting.title, {"Company": company, "Location": posting.location}, body_html)


def _sections(pairs: Iterable[Tuple[Optional[str], Optional[str]]]) -> str:
    return "\n".join(
        (f"<h3>{html_lib.escape(title)}</h3>" if title else "") + f"<div>{text}</div>" for title, text in pairs if text
    )


# ---------------------------------------------------------------- הפלטפורמות
# כל _fetch_X מחזיר (postings, truncated) או זורק _BoardError.


def _slug(ref: BoardRef) -> str:
    return quote(ref.slug, safe="")


def _greenhouse_posting(job: dict) -> Posting:
    return _posting(
        job["id"], job["title"], job["absolute_url"],
        location=(job.get("location") or {}).get("name"),
        published_at=_iso_date(job.get("first_published")) or _iso_date(job.get("updated_at")),
    )


def _fetch_greenhouse(ref, session, country, keep):
    # בלי content=true: התיאורים של כל הלוח שוקלים מגה-בייטים. מביאים רק למשרות שנבחרו.
    data = _json(session, f"https://boards-api.greenhouse.io/v1/boards/{_slug(ref)}/jobs")
    return _collect(_items(data, "jobs"), _greenhouse_posting), False


def _describe_greenhouse(ref, posting, session):
    job = _json(session, f"https://boards-api.greenhouse.io/v1/boards/{_slug(ref)}/jobs/{posting.external_id}")
    # ה-HTML מגיע escaped: "&lt;p&gt;"
    return _describe(posting, html_lib.unescape(job.get("content") or ""), job.get("company_name"))


def _lever_api(ref) -> str:
    region = ref.extra.get("region")
    return f"https://api.{region + '.' if region else ''}lever.co/v0/postings/{_slug(ref)}"


def _lever_posting(job: dict) -> Posting:
    categories = job.get("categories") or {}
    return _posting(
        job["id"], job["text"], job["hostedUrl"],
        location=_join([categories.get("location"), *(categories.get("allLocations") or [])], " / "),
        country=job.get("country"),
        is_remote=_workplace_remote(job.get("workplaceType")),
        published_at=_ms_date(job.get("createdAt")),
    )


def _lever_text(posting, job) -> Optional[str]:
    lists = [(x.get("text"), x.get("content")) for x in job.get("lists") or []]
    body = _sections([(None, job.get("description")), *lists, (None, job.get("additional"))])
    return _describe(posting, body)


def _fetch_lever(ref, session, country, keep):
    data = _json(session, f"{_lever_api(ref)}?mode=json")
    return _collect(_items(data), _lever_posting, _lever_text, keep), False


def _describe_lever(ref, posting, session):
    job = _json(session, f"{_lever_api(ref)}/{quote(posting.external_id, safe='')}?mode=json")
    return _lever_text(posting, job)


def _ashby_posting(job: dict) -> Optional[Posting]:
    if job.get("isListed") is False:
        return None
    places = []
    address = ((job.get("address") or {}).get("postalAddress")) or {}
    for place in [job, *(job.get("secondaryLocations") or [])]:
        postal = ((place.get("address") or {}).get("postalAddress")) or {}
        # "TLV" בלבד לא אומר הרבה, ו-"EU" יכול להיות אמסטרדם: מצרפים עיר ומדינה מהכתובת
        places.append(_join([place.get("location"), postal.get("addressLocality"), postal.get("addressCountry")], ", "))
    remote = _workplace_remote(job.get("workplaceType"))  # Hybrid מגיע עם isRemote=true
    return _posting(
        job["id"], job["title"], job["jobUrl"],
        location=_join(places, " / "),
        country=address.get("addressCountry"),
        is_remote=job.get("isRemote") if remote is None else remote,
        published_at=_iso_date(job.get("publishedAt")),
    )


def _ashby_text(posting, job) -> Optional[str]:
    return _describe(posting, job.get("descriptionHtml") or "")


def _ashby_jobs(ref, session) -> list:
    return _items(_json(session, f"https://api.ashbyhq.com/posting-api/job-board/{_slug(ref)}"), "jobs")


def _fetch_ashby(ref, session, country, keep):
    return _collect(_ashby_jobs(ref, session), _ashby_posting, _ashby_text, keep), False


def _describe_ashby(ref, posting, session):
    # אין endpoint ציבורי למשרה בודדת: מורידים שוב את הלוח. עדיף keep_description
    for job in _ashby_jobs(ref, session):
        if job.get("id") == posting.external_id:
            return _ashby_text(posting, job)
    return None


def _smartrecruiters_api(ref) -> str:
    return f"https://api.smartrecruiters.com/v1/companies/{_slug(ref)}/postings"


def _fetch_smartrecruiters(ref, session, country, keep):
    def parse(job: dict) -> Posting:
        loc = job.get("location") or {}
        full = _join((loc.get("fullLocation") or "").split(","), ", ")  # "Tel Aviv, , Israel"
        return _posting(
            job["id"], job["name"], f"https://jobs.smartrecruiters.com/{_slug(ref)}/{job['id']}",
            location=full or loc.get("city"),
            country=loc.get("country"),
            is_remote=loc.get("remote"),
            published_at=_iso_date(job.get("releasedDate")),
        )

    out, seen, total = [], 0, 0
    for _ in range(SMARTRECRUITERS_MAX_PAGES):
        query = {"limit": SMARTRECRUITERS_PAGE, "offset": seen}
        if country:
            query["country"] = country.lower()
        data = _json(session, f"{_smartrecruiters_api(ref)}?{urlencode(query)}")
        items = _items(data, "content")
        total = _total(data, "totalFound")
        out += _collect(items, parse)
        seen += len(items)
        if not items or seen >= total:
            break
    return out, seen < total


def _describe_smartrecruiters(ref, posting, session):
    job = _json(session, f"{_smartrecruiters_api(ref)}/{quote(posting.external_id, safe='')}")
    if job.get("active") is False:
        return None
    sections = (job.get("jobAd") or {}).get("sections") or {}
    names = ("companyDescription", "jobDescription", "qualifications", "additionalInformation")
    body = _sections((s.get("title"), s.get("text")) for s in (sections.get(n) or {} for n in names))
    return _describe(posting, body, (job.get("company") or {}).get("name"))


# הטוקן ציבורי: דף הקריירה של כל חברה שולח אותו לדפדפן, קרוב לתחילת ה-HTML
_COMEET_TOKEN = re.compile(rb'"token"\s*:\s*"([0-9A-Za-z]{8,})"')


def _comeet_json(ref, session, path: str):
    """קריאה עם הטוקן מ-extra. חסר או נדחה: שולפים אותו מחדש מהדף (ושומרים ב-extra) ומנסים פעם אחת."""
    def call():
        query = urlencode({"token": ref.extra["token"], "details": "true"})
        return _json(session, f"https://www.comeet.com/careers-api/2.0/company/{ref.extra['uid']}/{path}?{query}")

    if ref.extra.get("token"):
        try:
            return call()
        except _BoardError as e:
            if e.status not in (400, 401, 403, 404):
                raise
    # Accept של JSON מחזיר מהדף 406
    page = _read(session, f"https://www.comeet.com/jobs/{_slug(ref)}/{ref.extra['uid']}", accept="text/html", until=_COMEET_TOKEN)
    found = _COMEET_TOKEN.search(page)
    if not found:
        raise _BoardError("comeet_token_missing")
    ref.extra["token"] = found.group(1).decode()
    return call()


def _comeet_posting(job: dict) -> Posting:
    loc = job.get("location") or {}
    return _posting(
        job["uid"], job["name"], job.get("url_active_page") or job["url_comeet_hosted_page"],
        location=_join([loc.get("name"), loc.get("city")], ", "),
        country=loc.get("country"),
        is_remote=True if loc.get("is_remote") else _workplace_remote(job.get("workplace_type")),
        published_at=_iso_date(job.get("time_updated")),
    )


def _comeet_text(posting, job) -> Optional[str]:
    details = sorted(job.get("details") or [], key=lambda d: d.get("order") or 0)
    body = _sections((d.get("name"), d.get("value")) for d in details)
    return _describe(posting, body, job.get("company_name"))


def _fetch_comeet(ref, session, country, keep):
    data = _comeet_json(ref, session, "positions")
    return _collect(_items(data), _comeet_posting, _comeet_text, keep), False


def _describe_comeet(ref, posting, session):
    return _comeet_text(posting, _comeet_json(ref, session, f"positions/{quote(posting.external_id, safe='')}"))


def _is_country_param(param: str) -> bool:
    return "country" in param.lower()


def _workday_facet(facets, country: str) -> Optional[Tuple[str, List[str]]]:
    """
    הסינון שמצמצם למדינה: (facetParameter, ids). ids ריק = יש סינון מדינה, ואין בו משרות במדינה.
    None = ה-tenant לא מציע סינון שימושי. השמות משתנים בין tenants (Country, locationCountry,
    locationHierarchy1, locations), ולפעמים הסינון מקונן בתוך קבוצת מיקומים.
    """
    by_param: dict = {}

    def walk(nodes, param):
        for node in nodes if isinstance(nodes, list) else ():
            if not isinstance(node, dict):
                continue
            if isinstance(node.get("values"), list):
                walk(node["values"], node.get("facetParameter") or param)
            elif param and node.get("id"):
                by_param.setdefault(param, []).append((node.get("descriptor") or "", node["id"]))

    walk(facets, None)
    places = [p for p in by_param if re.search(r"country|location", p, re.I)]
    places.sort(key=lambda p: not _is_country_param(p))  # סינון מדינה אמיתי קודם לרשימת אתרים
    for param in places:
        ids = [i for name, i in by_param[param] if _in_country(_norm(name), country)]
        if ids:
            return param, ids
    if places and _is_country_param(places[0]):
        return places[0], []
    return None


def _fetch_workday(ref, session, country, keep):
    host, site = ref.extra["host"], ref.extra["site"]

    def page(offset: int, applied: dict) -> dict:
        body = {"limit": WORKDAY_PAGE, "offset": offset, "searchText": "", "appliedFacets": applied}
        data = _json(session, f"https://{host}/wday/cxs/{quote(ref.slug, safe='')}/{quote(site, safe='')}/jobs", body)
        _items(data, "jobPostings")
        return data

    data, applied, known_country, partial = page(0, {}), {}, None, False
    if country and _total(data, "total"):
        facet = _workday_facet(data.get("facets"), country)
        if facet and not facet[1]:
            return [], False
        if facet:
            applied, known_country = {facet[0]: facet[1]}, country
            # סינון לפי אתרים תלוי בשמות ערים שאנחנו מכירים, ולכן ייתכן שהרשימה חלקית
            partial = not _is_country_param(facet[0])
            data = page(0, applied)

    def parse(job: dict) -> Posting:
        path = job["externalPath"]
        tail = path.rsplit("_", 1)[-1]  # ".../QA-Engineer_R1234-1" -> "R1234-1": נשאר גם כשהכותרת משתנה
        location = (job.get("locationsText") or "").strip()
        return _posting(
            tail if "_" in path and re.search(r"\d", tail) else path,
            job["title"], f"https://{host}/{site}{path}",
            location=None if re.fullmatch(r"\d+ locations", location, re.I) else location,
            country=known_country,
            is_remote=_workplace_remote(job.get("remoteType")),
            published_at=_workday_date(job.get("postedOn")),
        )

    total = _total(data, "total")  # רק מהדף הראשון: יש tenants שמחזירים 0 בדפים הבאים
    out: dict = {}
    seen = 0
    for number in range(WORKDAY_MAX_PAGES):
        if number:
            data = page(seen, applied)
        items = data["jobPostings"]
        for posting in _collect(items, parse):
            out.setdefault(posting.external_id, posting)  # משרה חדשה באמצע הדפדוף מזיזה את הדפים
        seen += len(items)
        if not items or seen >= total:
            break
    return list(out.values()), partial or seen < total


def _describe_workday(ref, posting, session):
    result = fetch_from_site_api(posting.url, session)
    return result.text if result and result.reason == "ok" else None


_PLATFORMS = {
    "greenhouse": (_fetch_greenhouse, _describe_greenhouse),
    "lever": (_fetch_lever, _describe_lever),
    "ashby": (_fetch_ashby, _describe_ashby),
    "smartrecruiters": (_fetch_smartrecruiters, _describe_smartrecruiters),
    "comeet": (_fetch_comeet, _describe_comeet),
    "workday": (_fetch_workday, _describe_workday),
}
_EMPTY_IS_AMBIGUOUS = ("ashby", "smartrecruiters")


def fetch_board(
    ref: BoardRef,
    session,
    country: Optional[str] = DEFAULT_COUNTRY,
    keep_description: Optional[Callable[[Posting], bool]] = None,
) -> BoardResult:
    """
    כל המשרות הפתוחות בלוח. לא זורק: כל תקלה חוזרת כ-ok=False עם reason ורשימה ריקה.

    country: סינון בצד הלוח, רק ב-SmartRecruiters וב-Workday (שם הוא חוסך דפים). בשאר חוזר הכול,
        והסינון הוא ב-matches. None = בלי סינון (כולל משרות מרחוק של מדינות אחרות).
    keep_description: ב-Lever, Ashby ו-Comeet התיאור מגיע עם הרשימה. הוא נשמר רק למשרות
        שהפונקציה מחזירה עליהן True, וחוסך קריאה ל-fetch_description. ברירת המחדל: לא נשמר.

    ב-Comeet הטוקן הציבורי נשמר ב-ref.extra, ואם שומרים את ה-ref הקריאה הבאה חוסכת את הדף.
    """
    try:
        postings, truncated = _PLATFORMS[ref.platform][0](ref, session, country, keep_description)
    except _BoardError as e:
        return BoardResult(False, [], e.reason)
    except Exception as e:  # מבנה שלא צפינו. בלי טקסט החריגה: הוא יכול להכיל URL עם טוקן
        return BoardResult(False, [], f"error: {type(e).__name__}")
    if postings:
        return BoardResult(True, postings, "ok", truncated)
    return BoardResult(True, [], "empty_unconfirmed" if ref.platform in _EMPTY_IS_AMBIGUOUS else "empty", truncated)


def fetch_description(ref: BoardRef, posting: Posting, session) -> Optional[str]:
    """תיאור של משרה אחת, בפורמט של site_apis. None = נסגרה, אין לה תיאור, או תקלה (לא זורק)."""
    try:
        return _PLATFORMS[ref.platform][1](ref, posting, session)
    except Exception:
        return None


# ---------------------------------------------------------------- התאמה לפי כותרת ומיקום

_COUNTRIES = {
    "IL": ("israel", "ישראל"),
    "US": ("united states", "united states of america", "usa", "us", "u.s.", "ארהב", "ארצות הברית"),
    "GB": ("united kingdom", "uk", "england", "scotland", "great britain", "בריטניה", "אנגליה"),
    "CA": ("canada", "קנדה"),
    "DE": ("germany", "deutschland", "גרמניה"),
    "FR": ("france", "צרפת"),
    "ES": ("spain", "ספרד"),
    "PT": ("portugal", "פורטוגל"),
    "IT": ("italy", "איטליה"),
    "NL": ("netherlands", "the netherlands", "הולנד"),
    "BE": ("belgium", "בלגיה"),
    "CH": ("switzerland", "שוויץ"),
    "AT": ("austria", "אוסטריה"),
    "IE": ("ireland", "אירלנד"),
    "PL": ("poland", "פולין"),
    "CZ": ("czech republic", "czechia", "צכיה"),
    "RO": ("romania", "רומניה"),
    "BG": ("bulgaria", "בולגריה"),
    "GR": ("greece", "יוון"),
    "CY": ("cyprus", "קפריסין"),
    "HU": ("hungary", "הונגריה"),
    "UA": ("ukraine", "אוקראינה"),
    "RS": ("serbia", "סרביה"),
    "LT": ("lithuania", "ליטא"),
    "SE": ("sweden", "שוודיה"),
    "DK": ("denmark", "דנמרק"),
    "NO": ("norway", "נורווגיה"),
    "FI": ("finland", "פינלנד"),
    "TR": ("turkey", "turkiye", "טורקיה"),
    "AE": ("united arab emirates", "uae", "איחוד האמירויות"),
    "IN": ("india", "הודו"),
    "CN": ("china", "סין"),
    "JP": ("japan", "יפן"),
    "KR": ("south korea", "korea", "דרום קוריאה"),
    "TW": ("taiwan", "טאיוואן"),
    "SG": ("singapore", "סינגפור"),
    "PH": ("philippines", "הפיליפינים"),
    "AU": ("australia", "אוסטרליה"),
    "BR": ("brazil", "ברזיל"),
    "MX": ("mexico", "מקסיקו"),
    "AR": ("argentina", "ארגנטינה"),
    "CO": ("colombia", "קולומביה"),
}
# כל שורה: עיר אחת על כל הכתיבים שלה, אחרי _norm (בלי גרשיים, מקף = רווח)
_ISRAEL_CITIES = (
    ("tel aviv", "telaviv", "tlv", "תל אביב", "תא"),
    ("jerusalem", "ירושלים"),
    ("haifa", "חיפה"),
    ("herzliya", "herzeliya", "herzlia", "hertzliya", "hertzeliya", "הרצליה"),
    ("raanana", "רעננה"),
    ("kfar saba", "kefar sava", "כפר סבא"),
    ("hod hasharon", "הוד השרון"),
    ("ramat hasharon", "רמת השרון"),
    ("netanya", "נתניה"),
    ("petah tikva", "petach tikva", "petah tikvah", "petach tikvah", "petah tiqwa", "פתח תקווה", "פתח תקוה"),
    ("ramat gan", "רמת גן"),
    ("givatayim", "גבעתיים"),
    ("bnei brak", "bene beraq", "בני ברק"),
    ("holon", "חולון"),
    ("bat yam", "בת ים"),
    ("rishon lezion", "rishon letzion", "rishon le zion", "ראשון לציון"),
    ("rehovot", "רחובות"),
    ("ness ziona", "nes ziona", "nes tziona", "נס ציונה"),
    ("yavne", "יבנה"),
    ("ashdod", "אשדוד"),
    ("ashkelon", "אשקלון"),
    ("beer sheva", "beersheva", "beersheba", "beer sheba", "באר שבע"),
    ("kiryat gat", "qiryat gat", "קריית גת", "קרית גת"),
    ("rosh haayin", "rosh ha ayin", "ראש העין"),
    ("lod", "לוד"),
    ("modiin", "מודיעין"),
    ("airport city", "איירפורט סיטי"),
    ("or yehuda", "אור יהודה"),
    ("yehud", "יהוד"),
    ("shoham", "שוהם"),
    ("yokneam", "yoqneam", "יקנעם", "יוקנעם"),
    ("migdal haemek", "migdal ha emek", "מגדל העמק"),
    ("caesarea", "קיסריה"),
    ("hadera", "חדרה"),
    ("tirat carmel", "tirat hacarmel", "טירת כרמל", "טירת הכרמל"),
    ("nazareth", "נצרת"),
    ("afula", "עפולה"),
    ("karmiel", "carmiel", "כרמיאל"),
    ("eilat", "אילת"),
    ("sderot", "שדרות"),
)
_REMOTE_WORDS = ("remote", "work from home", "wfh", "מרחוק", "עבודה מהבית")
# EMEA ו-Worldwide לא כאן: הם כוללים את ישראל
_REGIONS_WITHOUT_ISRAEL = (
    "europe", "eu", "european union", "אירופה", "latam", "latin america", "apac", "asia pacific",
    "north america", "south america", "americas", "amer", "nordics", "dach", "benelux",
)
# "New York, NY (Remote)". בלי IL: "Haifa, IL" ו-"Chicago, IL" נראים אותו דבר
_US_STATE = re.compile(
    r",\s*(?:A[KLRZ]|C[AOT]|D[CE]|FL|GA|HI|I[ADN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[AT]|W[AIVY])\b"
)
_QUOTES = re.compile(r"[\"'`´‘’“”׳״]")
_SEPARATORS = re.compile(r"[\s\-_‐‑‒–—־]+")


@lru_cache(maxsize=2048)
def _norm(text: str) -> str:
    """בלי רישיות, ניקוד, סימני כיווניות וגרשיים; מקף וקו תחתון = רווח ("Full-Stack" = "full stack")."""
    text = unicodedata.normalize("NFKD", text or "").casefold()
    text = "".join(c for c in text if unicodedata.category(c) not in ("Mn", "Cf"))
    return _SEPARATORS.sub(" ", _QUOTES.sub("", text)).strip()


@lru_cache(maxsize=2048)
def _pattern(term: str) -> "re.Pattern":
    """
    ביטוי שלם. גבול נדרש רק בצד שבו יש אות או ספרה: "C++" תופס "C++17", ו-".NET" תופס "ASP.NET".
    אות בודדת מחמירה יותר, כדי ש-"C" לא יתפוס "C++" / "C#" ו-"R" לא יתפוס "R&D".
    """
    before, after = (r"(?<![\w&])", r"(?![\w&+#])") if len(term) == 1 else (r"(?<!\w)", r"(?!\w)")
    return re.compile(
        (before if re.match(r"\w", term) else "") + re.escape(term) + (after if re.search(r"\w$", term) else "")
    )


def _has(text: str, term: str) -> bool:
    """שניהם אחרי _norm."""
    return bool(term) and _pattern(term).search(text) is not None


def _is_remote_text(text: str) -> bool:
    return any(_has(text, w) for w in _REMOTE_WORDS)


def _countries_in(text: str) -> set:
    return {code for code, names in _COUNTRIES.items() if any(_has(text, n) for n in names)}


def _country_code(value) -> Optional[str]:
    """'il' / 'Israel' / 'USA' -> קוד ISO. מדינה שלא ברשימה נשארת כמו שהיא."""
    value = value.strip() if isinstance(value, str) else ""
    if len(value) == 2 and value.isalpha() and value.isascii():
        return {"UK": "GB"}.get(value.upper(), value.upper())
    norm = _norm(value)
    return next((code for code, names in _COUNTRIES.items() if norm in names), value) or None


def _in_country(text: str, code: str) -> bool:
    """האם טקסט מיקום (אחרי _norm) נמצא במדינה. בלי הקוד עצמו: "Chicago, IL" הוא אילינוי."""
    if any(_has(text, n) for n in _COUNTRIES.get(code, ())):
        return True
    return code == "IL" and any(_has(text, name) for city in _ISRAEL_CITIES for name in city)


def _wanted(term: str) -> Tuple[Optional[str], Tuple[str, ...]]:
    """מיקום מבוקש -> (קוד מדינה אם ידוע, כתיבים של העיר). אין כתיבים = המדינה כולה."""
    norm = _norm(term)
    for city in _ISRAEL_CITIES:
        if any(_has(norm, name) for name in city):
            return "IL", city
    if norm.upper() in _COUNTRIES:
        return norm.upper(), ()
    code = next(iter(sorted(_countries_in(norm))), None)
    if code:
        return code, ()
    return ("IL" if re.search("[א-ת]", norm) else None), (norm,)  # שם בעברית שלא ברשימה: יישוב בארץ


def _only_country(text: str, code: str) -> bool:
    """המיקום אומר רק את המדינה ("Israel", "Remote, Israel"), בלי עיר."""
    for word in (*_COUNTRIES.get(code, ()), *_REMOTE_WORDS, "hybrid"):
        text = _pattern(word).sub(" ", text)
    return not re.search(r"\w", text)


def _match_location(posting: Posting, locations: Iterable[str], allow_remote: bool) -> Tuple[bool, str]:
    text, country = _norm(posting.location or ""), posting.country
    remote = posting.is_remote or _is_remote_text(text)  # "New York / Remote" מגיע גם עם is_remote=False
    wanted = [_wanted(t) for t in locations or () if _norm(t)]

    for code, names in wanted:
        in_country = bool(code) and (country == code or _in_country(text, code))
        if any(_has(text, n) for n in names) or (in_country and not names):
            return True, "מיקום תואם"
        if in_country and _only_country(text, code):
            return True, "המדינה תואמת, העיר לא צוינה"

    if remote:
        if not allow_remote:
            return False, "עבודה מרחוק, מחוץ למיקומים שנבחרו"
        home = {code for code, _ in wanted if code}
        found = _countries_in(text) | ({country} if country else set())
        if not found and _US_STATE.search(posting.location or ""):
            found = {"US"}
        elsewhere = found and not found & home
        if home == {"IL"} and not found and any(_has(text, r) for r in _REGIONS_WITHOUT_ISRAEL):
            elsewhere = True
        if home and elsewhere:
            return False, f"עבודה מרחוק שמוגבלת למיקום אחר: {posting.location or country}"
        return True, "עבודה מרחוק"

    if not wanted:
        return True, "לא הוגדר מיקום"
    if not country and (not text or re.search(r"\b(?:multiple|various) locations\b", text)):
        return True, "מיקום לא ידוע"
    return False, f"מיקום לא תואם: {posting.location or country}"


def matches(
    posting: Posting, include: Iterable[str], exclude: Iterable[str], locations: Iterable[str], allow_remote: bool
) -> Tuple[bool, str]:
    """
    סינון זול לפני AI: כותרת ומיקום בלבד. פונקציה טהורה.

    - include / exclude: ביטויים שלמים בכותרת, בלי רישיות. exclude גובר. include ריק = לא תואם.
    - locations: ערים או מדינות, בעברית או באנגלית. "ישראל" תופס גם קוד IL וערים נפוצות. ריק = בלי הגבלה.
    - מיקום לא ידוע = תואם, והסיבה אומרת זאת.
    - משרה במיקום מתאים תואמת גם כשהיא מסומנת remote. משרת remote אחרת עוברת רק עם allow_remote,
      וכשאין לה הגבלה ברורה למדינה אחרת.
    """
    title = _norm(posting.title)
    include = [t for t in include or () if _norm(t)]
    if not include:
        return False, "לא הוגדרו מילות חיפוש"
    for term in exclude or ():
        if _has(title, _norm(term)):
            return False, f"הכותרת כוללת ביטוי חסום: {term}"
    hit = next((t for t in include if _has(title, _norm(t))), None)
    if hit is None:
        return False, "הכותרת לא כוללת אף מילת חיפוש"
    ok, why = _match_location(posting, locations, allow_remote)
    return ok, f"{hit}, {why}" if ok else why
