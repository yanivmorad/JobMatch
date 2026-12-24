"""
חילוץ תיאור משרה מ-HTML גולמי (בלי Jina ובלי דפדפן).

למה: יש אתרים שמגישים את המשרה מוכנה ב-HTML (WordPress, אתרי קריירה של חברות), אבל
ה-Reader של Jina "מסכם" אותם ומפיל חלקים. MazeBolt: ב-HTML יש את כל התיאור, ו-Jina החזיר
1,840 תווים בלי הדרישות - הבדיקה פסלה אותם (no_job_content) והמשרה סומנה "אין מידע".
בשרת החינמי אין דפדפן, אז זה הגיבוי היחיד לאתרים כאלה.

    html_to_document(html, url) -> str   # בפורמט של Jina: "Title: ...\n\nURL Source: ...\n\nMarkdown Content:\n..."

סינון זבל: מחרוזות JSON שהאתר שותל בדף (Qualcomm: ~194K תווים של הגדרות מיתוג) מוסרות, ואם
אחרי זה אין תוכן משרה - לוקחים את התיאור מ-JSON-LD של JobPosting (אם יש ולא פג תוקפו).
"""
import html as html_lib
import json
import re
from datetime import date
from typing import Optional

from bs4 import BeautifulSoup
from markdownify import markdownify

from scraper_service.utils import MIN_JOB_SIGNALS, MIN_LENGTH, count_job_signals

# תגיות שאף פעם לא חלק מתיאור המשרה. לא <form> (ב-ASP.NET כל הדף בתוך form) ולא <header>
# (בהרבה אתרים כותרת המשרה והמיקום בתוך <header> של ה-article)
_DROP_TAGS = ("script", "style", "noscript", "template", "svg", "iframe", "footer", "nav", "aside", "button")
# סדר העדיפות לבחירת האזור הראשי של הדף
_CONTENT_SELECTORS = (
    # SuccessFactors: ה-#content / role=main מתחיל בטופס חיפוש המשרות, והמשרה עצמה כאן
    ".jobDisplayShell",
    "main",
    "article",
    "[role=main]",
    ".job-description",
    "#job-detail",
    "#content",
)
# אזור קטן מזה כנראה לא התיאור (למשל <main> שיש בו רק כותרת) - לוקחים את כל ה-body
_MIN_CONTENT_CHARS = 500
# מחרוזת קצרה מזה לא שווה בדיקה (ואולי דוגמת קוד בתוך תיאור המשרה)
_MIN_JSON_CHARS = 200


def _title(soup: BeautifulSoup) -> str:
    og = soup.find("meta", attrs={"property": "og:title"})
    if og and (og.get("content") or "").strip():
        return og["content"].strip()
    if soup.title and soup.title.string:
        return soup.title.string.strip()
    h1 = soup.find("h1")
    return h1.get_text(" ", strip=True) if h1 else ""


def _is_json_blob(text: str) -> bool:
    """מחרוזת שלמה שהיא JSON תקין. תיאור משרה (גם בשורה אחת ארוכה) לא עובר json.loads."""
    value = text.strip()
    if len(value) < _MIN_JSON_CHARS or value[0] not in "{[":
        return False
    try:
        json.loads(value)
    except (ValueError, RecursionError):
        return False
    return True


def _job_posting_description(soup: BeautifulSoup) -> str:
    """התיאור מ-JSON-LD של JobPosting, או "" (אין / פג תוקף)."""
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except (ValueError, RecursionError):
            continue
        items = data if isinstance(data, list) else [data]
        items += [i for item in items if isinstance(item, dict) for i in item.get("@graph") or []]
        for item in items:
            if not isinstance(item, dict) or item.get("@type") != "JobPosting":
                continue
            expires = str(item.get("validThrough") or "")[:10]
            if expires and expires < date.today().isoformat():
                continue
            description = html_lib.unescape(str(item.get("description") or ""))
            if re.search(r"</?[a-zA-Z][^>]*>", description):
                description = markdownify(description, heading_style="ATX")
            return description.strip()
    return ""


def _content_node(soup: BeautifulSoup):
    for selector in _CONTENT_SELECTORS:
        node = soup.select_one(selector)
        if node and len(node.get_text(" ", strip=True)) >= _MIN_CONTENT_CHARS:
            return node
    return soup.body or soup


def html_to_document(html: str, url: str, final_url: Optional[str] = None) -> str:
    """final_url: לאן הגענו אחרי הפניות - כדי ש-validate_content יזהה הפניה לרשימת המשרות."""
    soup = BeautifulSoup(html or "", "html.parser")
    title = _title(soup)
    posting = _job_posting_description(soup)  # לפני שה-script נמחק
    for tag in soup(_DROP_TAGS):
        tag.decompose()
    for blob in soup.find_all(string=_is_json_blob):
        blob.extract()
    # "javascript:alert('...')" - משאירים את הטקסט של הקישור, בלי הקוד
    for link in soup.select('a[href^="javascript:"]'):
        link.unwrap()
    node = _content_node(soup)
    markdown = markdownify(str(node), heading_style="ATX")
    markdown = re.sub(r"[ \t]+\n", "\n", markdown)
    markdown = re.sub(r"\n{3,}", "\n\n", markdown).strip()
    if posting and (len(markdown) < MIN_LENGTH or count_job_signals(markdown) < MIN_JOB_SIGNALS):
        markdown = f"{markdown}\n\n{posting}".strip()
    header = f"Title: {title}\n\nURL Source: {url}\n"
    if final_url and final_url.rstrip("/?") != url.rstrip("/?"):
        header += f"Final URL: {final_url}\n"
    return f"{header}\nMarkdown Content:\n{markdown}"
