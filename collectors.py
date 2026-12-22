"""Pull listings from public ATS job boards (Greenhouse, Lever, Ashby).

All three publish unauthenticated JSON for each company's board. Each fetcher
returns listings in one shape so the rest of the pipeline doesn't care where
a job came from.
"""
import hashlib
import html
import json
import re
from urllib.request import Request, urlopen

from security import scrub_surrogates

UA = "WEMATCH listing collector (+https://github.com/Ashish-Ranjan11/WEMATCH)"


def get_json(url, timeout=30):
    req = Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urlopen(req, timeout=timeout) as r:
        # a stray "\ud800" escape in a feed would break hashing and the db write
        return scrub_surrogates(json.loads(r.read().decode("utf-8")))


def text_of(markup):
    if not markup:
        return ""
    s = html.unescape(markup)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>|</div>", "\n", s)
    s = re.sub(r"(?i)<li[^>]*>", "\n- ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\xa0]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s.strip()


def _hash(*parts):
    return hashlib.sha256("\x1f".join(p or "" for p in parts).encode()).hexdigest()[:20]


def _listing(source, board, external_id, company, title, description, **extra):
    item = {
        "id": f"{source}:{board}:{external_id}",
        "source": source, "board": board, "external_id": str(external_id),
        "company": company, "title": title.strip(), "description": description,
        **extra,
    }
    item["content_hash"] = _hash(item["title"], description, extra.get("location"),
                                 extra.get("workplace"), json.dumps(extra.get("pay_hint")))
    return item


# ---------------------------------------------------------------- Greenhouse

def parse_greenhouse(board, company, data):
    out = []
    for job in data.get("jobs", []):
        location = (job.get("location") or {}).get("name") or ""
        desc = text_of(job.get("content"))
        workplace = "remote" if re.search(r"\bremote\b", location, re.I) else None
        out.append(_listing(
            "greenhouse", board, job["id"], company, job.get("title", ""), desc,
            location=location, workplace=workplace, employment_type=None,
            url=job.get("absolute_url"), apply_url=job.get("absolute_url"),
            posted_at=job.get("first_published") or job.get("updated_at")))
    return out


def fetch_greenhouse(board, company):
    data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true")
    return parse_greenhouse(board, company, data)


# --------------------------------------------------------------------- Lever

LEVER_WORKPLACE = {"remote": "remote", "hybrid": "hybrid", "onsite": "onsite", "on-site": "onsite"}


def parse_lever(board, company, data):
    out = []
    for job in data:
        cats = job.get("categories") or {}
        parts = [job.get("descriptionPlain") or text_of(job.get("description"))]
        for block in job.get("lists") or []:
            parts.append(block.get("text", ""))
            parts.append(text_of(block.get("content")))
        parts.append(job.get("additionalPlain") or "")
        pay = job.get("salaryRange")
        created = job.get("createdAt")
        out.append(_listing(
            "lever", board, job["id"], company, job.get("text", ""),
            "\n".join(p for p in parts if p).strip(),
            location=cats.get("location"),
            workplace=LEVER_WORKPLACE.get((job.get("workplaceType") or "").lower()),
            employment_type=cats.get("commitment"),
            url=job.get("hostedUrl"), apply_url=job.get("applyUrl"),
            posted_at=_ms_to_iso(created) if created else None,
            pay_hint=pay))
    return out


def _ms_to_iso(ms):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).replace(microsecond=0).isoformat()


def fetch_lever(board, company):
    data = get_json(f"https://api.lever.co/v0/postings/{board}?mode=json")
    return parse_lever(board, company, data)


# --------------------------------------------------------------------- Ashby

ASHBY_WORKPLACE = {"Remote": "remote", "Hybrid": "hybrid", "OnSite": "onsite"}


def parse_ashby(board, company, data):
    out = []
    for job in data.get("jobs", []):
        if job.get("isListed") is False:
            continue
        workplace = ASHBY_WORKPLACE.get(job.get("workplaceType") or "")
        if workplace is None and job.get("isRemote"):
            workplace = "remote"
        comp = job.get("compensation") or {}
        summary = comp.get("scrapeableCompensationSalarySummary") or comp.get("compensationTierSummary")
        out.append(_listing(
            "ashby", board, job["id"], company, job.get("title", ""),
            job.get("descriptionPlain") or text_of(job.get("descriptionHtml")),
            location=job.get("location"), workplace=workplace,
            employment_type=job.get("employmentType"),
            url=job.get("jobUrl"), apply_url=job.get("applyUrl"),
            posted_at=job.get("publishedAt"),
            pay_hint={"summary": summary} if summary else None))
    return out


def fetch_ashby(board, company):
    data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true")
    return parse_ashby(board, company, data)


FETCHERS = {"greenhouse": fetch_greenhouse, "lever": fetch_lever, "ashby": fetch_ashby}
