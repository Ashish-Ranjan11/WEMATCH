"""Adapters from open job sources to layer picks, and the guard around them.

An agent that pulls jobs from JobSpy or unemployment.center can pass the raw
rows here instead of mapping them itself. The source's own labels (remote
flag, salary fields, job type) go into the pick's agent fields, so
layer.evaluate compares them with the listing text exactly as it does for
any other agent.

Nothing here searches on anyone's behalf except fetch_unemployment_center,
which only runs when an agent asks for it through /v1/guard/search.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from pydantic import ValidationError

from layer import CandidatePolicy, EvaluateRequest, Opportunity, PolicyStore, evaluate
from model_reader import off_summary

# Fixed on purpose: callers pick a source by name, never by URL.
# The live response shape hasn't been checked from here (the sandbox has no
# network). The adapter below accepts the field names such APIs commonly use;
# confirm with one real call before deploying.
UNEMPLOYMENT_CENTER_URL = "https://unemployment.center/api/jobs"
FETCH_TIMEOUT = 8
USER_AGENT = "wematch-guard/1.0"

MAX_ROWS = 100
HOURS_PER_MONTH = 160
# above this a "salary" is a parsing accident (cents, a phone number), not pay
MAX_AMOUNT = 1_000_000_000

# JobSpy interval -> layer Pay.period. Weekly and daily have no period in
# the layer; weekly converts exactly, daily depends on days worked so it's
# left out rather than guessed.
INTERVALS = {"yearly": "year", "annual": "year", "year": "year",
             "monthly": "month", "month": "month",
             "hourly": "hour", "hour": "hour"}


class UpstreamError(Exception):
    """The source couldn't be reached or sent something unreadable."""


# ------------------------------------------------------------------ helpers

def _blank(v) -> bool:
    # pandas gives NaN for empty cells when rows come from a DataFrame
    return v is None or (isinstance(v, float) and math.isnan(v)) or (isinstance(v, str) and not v.strip())


def _text(v, limit: int | None = None) -> str | None:
    if _blank(v):
        return None
    if isinstance(v, dict):
        v = v.get("name") or v.get("display_name") or v.get("label") or ", ".join(
            str(x) for x in (v.get("city"), v.get("state"), v.get("country")) if not _blank(x))
    elif isinstance(v, (list, tuple)):
        v = ", ".join(t for t in (_text(x) for x in v) if t)
    s = re.sub(r"\s+", " ", str(v)).strip() if limit else str(v).strip()
    return (s[:limit] if limit else s) or None


def _num(v) -> float | None:
    if _blank(v) or isinstance(v, bool):
        return None
    if isinstance(v, str):
        v = v.replace(",", "").strip()
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    # inf and 1e400 parse as floats too; neither is a salary
    return n if math.isfinite(n) and 0 <= n <= MAX_AMOUNT else None


def _bool(v) -> bool | None:
    if isinstance(v, bool):
        return v
    if _blank(v):
        return None
    s = str(v).strip().lower()
    if s in ("true", "yes", "1", "remote"):
        return True
    if s in ("false", "no", "0", "onsite", "on-site", "office", "in-office", "hybrid"):
        return False
    return None


def _first(d: dict, *keys):
    for k in keys:
        if k in d and not _blank(d[k]):
            return d[k]
    return None


def _make_id(prefix: str, *parts) -> str:
    raw = "|".join(str(p) for p in parts if p)
    return f"{prefix}-{hashlib.sha1(raw.encode()).hexdigest()[:12]}"


def _title(company: str | None, title: str) -> str:
    # "Company — Role" is what the layer uses for company matching and repost checks
    return (f"{company} — {title}" if company else title)[:300]


def _pay(low, high, interval, currency) -> dict | None:
    low, high = _num(low), _num(high)
    # JobSpy fills missing amounts with 0, which would read as "unpaid"
    low = low or None
    high = high or None
    if low is None and high is None:
        return None
    if low is not None and high is not None and low > high:
        low, high = high, low
    cur = (_text(currency) or "").upper()
    if not re.fullmatch(r"[A-Z]{3}", cur):
        return None  # an amount with no currency could be anything
    iv = (_text(interval) or "").lower()
    if iv == "weekly":
        low = low * 52 / 12 if low is not None else None
        high = high * 52 / 12 if high is not None else None
        period = "month"
    else:
        period = INTERVALS.get(iv)
    if period is None:
        return None
    if period == "year" and cur == "INR":
        # a rupee salary per year is exact to turn into a month, so the floor
        # check can run on it; other currencies and hourly stay as the layer reads them
        low = low / 12 if low is not None else None
        high = high / 12 if high is not None else None
        period = "month"
    return {"low": int(round(low)) if low is not None else None,
            "high": int(round(high)) if high is not None else None,
            "currency": cur, "period": period}


def monthly(pay: dict | None) -> dict | None:
    """Upstream pay as a monthly figure in its own currency. Not converted to INR."""
    if not pay or (pay.get("low") is None and pay.get("high") is None):
        return None
    factor = {"month": 1, "year": 1 / 12, "hour": HOURS_PER_MONTH}.get(pay.get("period"))
    if factor is None:
        return None
    low = pay["low"] if pay.get("low") is not None else pay["high"]
    high = pay["high"] if pay.get("high") is not None else pay["low"]
    return {"low": int(round(low * factor)), "high": int(round(high * factor)),
            "currency": pay.get("currency")}


def _remote_label(v: bool | None) -> str | None:
    return None if v is None else "remote" if v else "onsite"


# ----------------------------------------------------------------- adapters

def from_jobspy_row(row: dict) -> Opportunity:
    """One row of JobSpy output (scrape_jobs(...).to_dict('records'))."""
    title = _text(row.get("title"), 300)
    if not title:
        raise ValueError("row has no title")
    company = _text(row.get("company"), 120)
    url = _text(row.get("job_url_direct")) or _text(row.get("job_url"))
    rid = _text(row.get("id"), 120) or _make_id("jobspy", url, company, title)
    job_type = (_text(row.get("job_type")) or "").lower()
    return Opportunity(
        id=rid,
        title=_title(company, title),
        description=(_text(row.get("description")) or "")[:20000],
        location=_text(row.get("location"), 200),
        pay=_pay(row.get("min_amount"), row.get("max_amount"), row.get("interval"), row.get("currency")),
        remote=_bool(row.get("is_remote")),
        source=(url or "")[:1000] or None,
        # only a positive label is useful; "fulltime" is often wrong for internships
        internship=True if "intern" in job_type else None,
    )


def from_unemployment_center(item: dict) -> Opportunity:
    """One job from unemployment.center's search API.

    Written against the field names such APIs commonly use, since the live
    shape couldn't be checked here. Unknown keys are ignored, and anything
    missing stays unknown for the layer.
    """
    title = _text(_first(item, "title", "job_title", "position", "name"), 300)
    if not title:
        raise ValueError("item has no title")
    company = _text(_first(item, "company", "company_name", "employer", "organization"), 120)
    url = _text(_first(item, "url", "apply_url", "job_url", "link", "redirect_url"))
    rid = _text(_first(item, "id", "job_id", "uuid", "slug"), 120) or _make_id("uc", url, company, title)

    salary = item.get("salary") if isinstance(item.get("salary"), dict) else {}
    low = _first(salary, "min", "low", "from") if salary else None
    high = _first(salary, "max", "high", "to") if salary else None
    low = low if low is not None else _first(item, "salary_min", "min_salary", "pay_min")
    high = high if high is not None else _first(item, "salary_max", "max_salary", "pay_max")
    interval = (_first(salary, "period", "interval", "unit") if salary else None) \
        or _first(item, "salary_period", "salary_interval", "pay_period", "interval")
    currency = (_first(salary, "currency") if salary else None) \
        or _first(item, "salary_currency", "currency")

    remote = _bool(_first(item, "remote", "is_remote"))
    if remote is None:
        mode = (_text(_first(item, "workplace_type", "remote_type", "work_mode", "workplace")) or "").lower()
        remote = True if "remote" in mode else False if mode in ("onsite", "on-site", "office", "hybrid") else None

    job_type = (_text(_first(item, "job_type", "employment_type", "type")) or "").lower()
    return Opportunity(
        id=rid,
        title=_title(company, title),
        description=(_text(_first(item, "description", "description_text", "summary", "snippet")) or "")[:20000],
        location=_text(_first(item, "location", "locations", "city"), 200),
        pay=_pay(low, high, interval, currency),
        remote=remote,
        source=(url or "")[:1000] or None,
        internship=True if "intern" in job_type else None,
    )


ADAPTERS = {"jobspy": from_jobspy_row, "unemployment_center": from_unemployment_center}


def fetch_unemployment_center(query: str, location: str | None = None, limit: int = 20,
                              http=urlopen) -> list[dict]:
    """Raw job dicts from unemployment.center. Raises UpstreamError on any failure."""
    limit = min(max(int(limit), 1), 50)
    params = {"q": query, "limit": limit}
    if location:
        params["location"] = location
    req = Request(UNEMPLOYMENT_CENTER_URL + "?" + urlencode(params),
                  headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    try:
        with http(req, timeout=FETCH_TIMEOUT) as resp:
            status = getattr(resp, "status", 200)
            if status and status >= 400:
                raise UpstreamError(f"HTTP {status}")
            body = json.loads(resp.read().decode("utf-8"))
    except UpstreamError:
        raise
    except Exception as e:  # timeouts, DNS, HTTP errors, bad JSON
        raise UpstreamError(f"{type(e).__name__}: {e}"[:300]) from e
    if isinstance(body, dict):
        body = _first(body, "jobs", "results", "data", "items")
        if isinstance(body, dict):  # {"data": {"jobs": [...]}}
            body = _first(body, "jobs", "results", "items")
    if not isinstance(body, list):
        raise UpstreamError("unexpected response shape")
    return [x for x in body if isinstance(x, dict)][:limit]


# -------------------------------------------------------------------- guard

def _empty(policy: CandidatePolicy) -> dict:
    return {"candidate_id": policy.candidate_id,
            "summary": {"send": 0, "verify": 0, "excluded": 0, "suppress": 0},
            "deliver": [], "decisions": [], "next_actions": [], "reader": off_summary()}


def resolve_policy(policy: CandidatePolicy | None, candidate_id: str | None,
                   store: PolicyStore | None) -> CandidatePolicy:
    if policy is not None:
        return policy
    if candidate_id and store is not None:
        return store.get(candidate_id)
    return CandidatePolicy(candidate_id=candidate_id) if candidate_id else CandidatePolicy()


def guard_rows(fmt: str, rows: list[dict], policy: CandidatePolicy, source: str | None = None,
               query: str = "", use_model: bool = True, error: str | None = None) -> dict:
    """Map upstream rows to picks and run them through the layer.

    Rows that can't be read (no title, bad types) are skipped and counted.
    """
    adapt = ADAPTERS[fmt]
    if not isinstance(rows, list):
        got = "nothing" if rows is None else type(rows).__name__
        out = _empty(policy)
        out["upstream"] = {"source": source or fmt, "fetched": 0, "ok": False,
                           "error": error or f"expected a list of rows, got {got}", "normalised": []}
        return out
    picks, skipped, seen = [], 0, set()
    for row in rows[:MAX_ROWS]:
        try:
            o = adapt(row)
        except (ValueError, ValidationError, TypeError, AttributeError):
            skipped += 1
            continue
        if o.id in seen:  # two rows with one id would collapse in the decisions
            o = o.model_copy(update={"id": f"{o.id[:110]}-{len(seen)}"})
        seen.add(o.id)
        picks.append(o)
    upstream = {"source": source or fmt, "fetched": len(rows), "ok": error is None}
    if error is not None:
        upstream["error"] = error
    if skipped:
        upstream["skipped"] = skipped
    upstream["normalised"] = [
        {"id": o.id, "pay_monthly": monthly(o.pay.model_dump() if o.pay else None),
         "remote_label": _remote_label(o.remote), "url": o.source} for o in picks]
    if not picks:
        return {**_empty(policy), "upstream": upstream}
    try:
        out = evaluate(_request(policy, picks, query, use_model))
    except Exception:
        # one bad row shouldn't cost the agent the whole batch: retry row by
        # row and drop the ones the layer can't take
        out = _one_by_one(policy, picks, query, use_model, upstream)
    out["upstream"] = upstream
    return out


def _request(policy, picks, query, use_model) -> EvaluateRequest:
    body = {"policy": policy, "picks": picks, "query": query}
    fields = EvaluateRequest.model_fields
    if "use_model" in fields:
        body["use_model"] = use_model
    if "require_board_seen" in fields:
        # nothing an upstream source sends can prove the employer's board still
        # lists the job, so freshness is shown as a reason instead of holding
        # every row at verify
        body["require_board_seen"] = False
    return EvaluateRequest(**body)


def _one_by_one(policy, picks, query, use_model, upstream) -> dict:
    results = []
    for o in picks:
        try:
            results.append(evaluate(_request(policy, [o], query, use_model)))
        except Exception:
            upstream["skipped"] = upstream.get("skipped", 0) + 1
    upstream["normalised"] = [n for n in upstream["normalised"]
                              if any(d["id"] == n["id"] for r in results for d in r["decisions"])]
    if not results:
        return _empty(policy)
    out = _empty(policy)
    for r in results:
        for k, v in r.items():
            if k == "summary":
                for name, n in v.items():
                    out["summary"][name] = out["summary"].get(name, 0) + n
            elif k in ("deliver", "decisions", "next_actions"):
                out[k].extend(v)
            elif k == "reader":
                continue
            else:
                out.setdefault(k, v)
    out["reader"] = results[-1].get("reader", off_summary())
    return out


def guard_search(query: str, policy: CandidatePolicy, location: str | None = None,
                 limit: int = 20, use_model: bool = True, fetch=None) -> dict:
    """Fetch from unemployment.center and guard the results. A failed fetch is
    a normal answer with upstream.ok false, never an exception."""
    fetch = fetch or fetch_unemployment_center
    try:
        rows = fetch(query, location=location, limit=limit)
        if not isinstance(rows, list):
            raise UpstreamError("source returned " + ("nothing" if rows is None else type(rows).__name__)
                                + " instead of a list of jobs")
    except Exception as e:
        out = _empty(policy)
        out["upstream"] = {"source": "unemployment_center", "fetched": 0, "ok": False,
                           "error": str(e)[:300] or type(e).__name__, "normalised": []}
        return out
    return guard_rows("unemployment_center", rows, policy, source="unemployment_center",
                      query=query, use_model=use_model)
