"""
השוואת ציונים לפני/אחרי שינוי ב-engine, על אותן משרות. **צורך מכסת Gemini: רק באישור.**

    python scripts/compare_scoring.py --jobs <jobs.json> --phase before            # ה-engine שב---before-ref
    python scripts/compare_scoring.py --jobs <jobs.json> --phase after --runs 2
    python scripts/compare_scoring.py --jobs <jobs.json> --phase second --model gemini-3-flash-preview --only a,b
    python scripts/compare_scoring.py --jobs <jobs.json> --phase report            # בלי קריאות

- בלי DB ובלי סריקה. קורות החיים וההקשר נקראים מ-data/ של ה-checkout הראשי, ו-GEMINI_API_KEY (רק הוא) מה-.env שלו.
- jobs.json (ב-logs/, לא במעקב): [{"id", "url", "full_description", "expect_max"?, "expect_min"?, "note"?}].
  expect_* = הטווח שהכללים שבהקשר מחייבים, נכתב לפני ההרצה.
- מונה קשיח: כל בקשת HTTP נספרת בקובץ לפני שהיא נשלחת (גם 503 וניסיון חוזר), והסקריפט עוצר ב-CALL_LIMIT.
  המונה שורד הרצות חוזרות. 429 של מכסה יומית עוצר את הכל.
- תוצאות: logs/compare_scoring_results.json (מצטבר, ריצה שכבר יש לא נשלחת שוב) ו-.md.
"""
import argparse
import json
import os
import subprocess
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
# engine.py קורא ל-load_dotenv בזמן import: מתוך worktree הוא היה טוען את כל ה-.env של ה-checkout הראשי
os.environ["PYTHON_DOTENV_DISABLED"] = "1"

import requests  # noqa: E402
from dotenv import dotenv_values  # noqa: E402

import engine  # noqa: E402

CALL_LIMIT = 40
MIN_INTERVAL_SECONDS = 6.0  # 10 בקשות בדקה


def main_checkout() -> str:
    """data/, logs/ ו-.env קיימים רק ב-checkout הראשי, לא ב-worktree."""
    git_dir = subprocess.check_output(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=ROOT, text=True
    ).strip()
    return os.path.dirname(git_dir)


class CallLimitReached(BaseException):
    """BaseException: ה-engine לא יכול לבלוע אותה כתקלת רשת."""


class CountedPost:
    """requests.post עם מונה קשיח בקובץ ומרווח בין בקשות."""

    def __init__(self, path: str, limit: int = CALL_LIMIT, post=requests.post, sleep=time.sleep):
        self.path, self.limit, self._post, self._sleep = path, limit, post, sleep
        self._last = 0.0

    def used(self) -> int:
        if not os.path.exists(self.path):
            return 0
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)["calls"]

    def __call__(self, *args, **kwargs):
        used = self.used()
        if used >= self.limit:
            raise CallLimitReached(f"{used}/{self.limit} Gemini calls used")
        with open(self.path, "w", encoding="utf-8") as f:  # לפני השליחה: גם בקשה שנכשלה נספרת
            json.dump({"calls": used + 1, "limit": self.limit}, f)
        wait = MIN_INTERVAL_SECONDS - (time.time() - self._last)
        if wait > 0:
            self._sleep(wait)
        self._last = time.time()
        return self._post(*args, **kwargs)


def engine_at(ref: str) -> types.ModuleType:
    """המודול engine כפי שהיה ב-ref."""
    source = subprocess.check_output(["git", "show", f"{ref}:src/engine.py"], cwd=ROOT).decode("utf-8")
    module = types.ModuleType("engine_before")
    exec(compile(source, f"{ref}:src/engine.py", "exec"), module.__dict__)
    return module


def read_text(path: str) -> str:
    with open(path, encoding="utf-8-sig") as f:
        return f.read()


def run_phase(module, model, jobs, key, runs, results, save, resume, context) -> None:
    analyzer = module.JobAnalyzer(model)
    for job in jobs:
        done = results.setdefault(job["id"], {}).setdefault(key, [])
        while len(done) < runs:
            try:
                result = analyzer.analyze(resume, context, job)
            except (engine.AIError, module.AIError) as e:  # ל-engine_before יש מחלקות משלו
                stop = getattr(e, "per_day", False)
            else:
                done.append(result)
                save()
                print(f"{job['id']} {key}: {result['suitability_score']} "
                      f"(chance {result['acceptance_probability']}, {result['recommendation']})", flush=True)
                continue
            print(f"{job['id']} {key}: failed{' - daily quota, stopping' if stop else ''}", flush=True)
            if stop:
                raise CallLimitReached("Gemini daily quota exhausted")
            break  # לא נתקעים על משרה אחת: הרצה חוזרת משלימה את החסר


def rescored(items: list, context: str) -> list:
    """מחשב מחדש את הציון מהשדות שהמודל החזיר, לפי הנוסחה הנוכחית (שינוי בנוסחה לא דורש קריאות)."""
    return [{**a, **engine.build_result(engine.ModelAnswer.model_validate(a), context)} for a in items]


def report(jobs, results, context) -> str:
    lines = [
        "| משרה | לפני | אחרי 1 | אחרי 2 | בדיקה שנייה | סיכוי | כללים קשיחים | טווח | ready | חריגה |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for job in jobs:
        r = results.get(job["id"], {})
        before, after = r.get("before", []), rescored(r.get("after", []), context)
        second = rescored(next((v for k, v in r.items() if k.startswith("second:") and v), []), context)
        final = engine.merge_second_check(after[0], (second or after[1:])[0]) if after and (second or after[1:]) else None
        low, high = job.get("expect_min", 0), job.get("expect_max", 100)
        broken = [a["suitability_score"] for a in after + second if not low <= a["suitability_score"] <= high]

        def scores(items):
            return "/".join(str(a["suitability_score"]) for a in items) or "-"

        first = after[0] if after else {}
        lines.append(
            f"| {job['id']} | {scores(before)} | {scores(after[:1])} | {scores(after[1:])} | {scores(second)} | "
            f"{'/'.join(str(a['acceptance_probability']) for a in after) or '-'} | "
            f"{len(first.get('hard_filter_hits', []))} | {first.get('score_min')}-{first.get('score_max')} | "
            f"{final['ready_to_apply'] if final else '-'} | {broken or '-'} |"
        )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare job scores before/after an engine change (uses Gemini quota).")
    parser.add_argument("--jobs", required=True)
    parser.add_argument("--phase", required=True, choices=["before", "after", "second", "report"])
    parser.add_argument("--before-ref", default="main")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--model", default=engine.DEFAULT_MODEL)
    parser.add_argument("--only", help="comma separated job ids")
    parser.add_argument("--tag", default="", help="suffix for the results file (a prompt variant)")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    home = main_checkout()
    logs = os.path.join(home, "logs")
    with open(args.jobs, encoding="utf-8") as f:
        jobs = json.load(f)
    if args.only:
        jobs = [j for j in jobs if j["id"] in args.only.split(",")]
    results_path = os.path.join(logs, f"compare_scoring_results{args.tag}.json")
    results = json.loads(read_text(results_path)) if os.path.exists(results_path) else {}

    def save():
        with open(results_path, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)

    context = read_text(os.path.join(home, "data", "Personal Context.txt"))
    counter = CountedPost(os.path.join(logs, "compare_scoring_calls.json"))
    if args.phase != "report":
        os.environ["GEMINI_API_KEY"] = dotenv_values(os.path.join(home, ".env"))["GEMINI_API_KEY"]
        resume = read_text(os.path.join(home, "data", "resume.txt"))
        module = engine_at(args.before_ref) if args.phase == "before" else engine
        key = args.phase if args.phase != "second" else f"second:{args.model}"
        requests.post = counter  # שני ה-engines קוראים ל-requests.post
        try:
            run_phase(module, args.model, jobs, key, args.runs, results, save, resume, context)
        except CallLimitReached as e:
            print(f"STOPPED: {e}")
    text = report(jobs, results, context)
    with open(results_path[:-5] + ".md", "w", encoding="utf-8") as f:
        f.write(text + "\n")
    print(text)
    print(f"\nGemini calls used: {counter.used()}/{CALL_LIMIT}")


if __name__ == "__main__":
    main()
