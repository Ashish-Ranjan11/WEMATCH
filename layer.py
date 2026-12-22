"""Decision layer for job agents.

The agent sends its picks plus a candidate policy and gets back, per pick,
send / verify / excluded / suppress with reasons and a fit score, and a plan
for whatever is still unknown. Missing facts stay unknown (verify), they're
never filled in.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

import chat_brain as brain
from matcher import cosine
from store import Store
from temporal_engine import Facts, Floors, Salary, decision as policy_decision

Track = Literal["ai_research", "software_engineering", "applied_ai", "other"]
Signal = Literal["rejected", "applied", "saved", "skipped", "opened"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Pay(Strict):
    low: int | None = Field(default=None, ge=0)
    high: int | None = Field(default=None, ge=0)
    currency: str = Field(default="INR", pattern=r"^[A-Z]{3}$")
    period: Literal["month", "hour", "year", "total"] = "month"
    unpaid: bool = False


class Opportunity(Strict):
    """A pick from the agent. Only id and title are required."""
    id: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=20000)
    track: Track | None = None
    pay: Pay | None = None
    remote: bool | None = Field(default=None, description="Remote allowed from the candidate's country; null if the listing doesn't say")
    deadline: str | None = Field(default=None, description="ISO date")
    applications: Literal["open", "closed"] | None = None
    source: str | None = Field(default=None, max_length=1000)
    location: str | None = Field(default=None, max_length=200)
    internship: bool | None = None
    senior: bool | None = None
    abroad_only: bool | None = Field(default=None, description="Remote, but only for people outside India")
    fee_required: bool | None = Field(default=None, description="The listing asks the candidate to pay")
    filled: bool | None = Field(default=None, description="The text says the position is filled or closed")
    experience_years: int | None = Field(default=None, ge=0, le=40)
    internship_unclear: bool | None = None
    incentive_only: bool | None = Field(default=None, description="Only incentives or commission, no fixed pay")
    apply_risk: str | None = Field(default=None, max_length=200, description="Why the apply channel looks unofficial")
    host_rank: int | None = Field(default=None, ge=1)
    host_score: float | None = None


class CandidatePolicy(Strict):
    """What the candidate needs. Hard rules exclude, interests and skills rank."""
    candidate_id: str = Field(default="anonymous", min_length=1, max_length=120)
    floors: Floors = Field(default_factory=Floors)
    remote_only: bool = False
    internships_only: bool = False
    interests: list[str] = Field(default_factory=list, max_length=12)
    skills: list[str] = Field(default_factory=list, max_length=40)
    excluded_topics: list[str] = Field(default_factory=list, max_length=12)
    rejected_ids: list[str] = Field(default_factory=list, max_length=500)
    rejected_fingerprints: list[str] = Field(default_factory=list, max_length=500)
    rejected_signatures: list[str] = Field(default_factory=list, max_length=500,
                                           description="company|kind-of-work for rejected roles")
    applied_ids: list[str] = Field(default_factory=list, max_length=500)


class EvaluateRequest(Strict):
    picks: list[Opportunity] = Field(min_length=1, max_length=100)
    policy: CandidatePolicy | None = None
    candidate_id: str | None = None
    query: str = Field(default="", max_length=2000)
    as_of: str | None = None


class FeedbackRequest(Strict):
    candidate_id: str = Field(min_length=1, max_length=120)
    opportunity_id: str = Field(min_length=1, max_length=120)
    signal: Signal
    reason: str = Field(default="", max_length=500)
    title: str | None = Field(default=None, max_length=300,
                              description="Job title, so a repost under a new ID is still recognised")


# ------------------------------------------------------------------- storage

class PolicyStore:
    """Candidate policies and feedback, on top of store.Store (Postgres or SQLite)."""

    def __init__(self, path: str | None = None, store: Store | None = None):
        self.db = store or Store(url="" if path else None, path=path)

    def get(self, cid: str) -> CandidatePolicy:
        body = self.db.get_policy(cid)
        return CandidatePolicy.model_validate(body) if body else CandidatePolicy(candidate_id=cid)

    def put(self, policy: CandidatePolicy) -> CandidatePolicy:
        self.db.put_policy(policy.candidate_id, policy.model_dump())
        return policy

    def feedback(self, fb: FeedbackRequest) -> CandidatePolicy:
        policy = self.get(fb.candidate_id)
        if fb.signal == "rejected" and fb.opportunity_id not in policy.rejected_ids:
            policy.rejected_ids.append(fb.opportunity_id)
            if fb.title and fingerprint(fb.title) not in policy.rejected_fingerprints:
                policy.rejected_fingerprints.append(fingerprint(fb.title))
            for sig in signatures(fb.title or ""):
                if sig not in policy.rejected_signatures:
                    policy.rejected_signatures.append(sig)
        if fb.signal == "applied" and fb.opportunity_id not in policy.applied_ids:
            policy.applied_ids.append(fb.opportunity_id)
        self.db.add_feedback(fb.candidate_id, fb.opportunity_id, fb.signal, fb.reason)
        return self.put(policy)

    def history(self, cid: str) -> list[dict]:
        return self.db.history(cid)


ABBREV = {"sde": "software development engineer", "swe": "software engineer", "ml": "machine learning",
          "ai": "artificial intelligence", "ds": "data science", "fe": "frontend", "be": "backend",
          "internship": "intern", "engineering": "engineer", "developer": "engineer", "development": "engineer"}
FILLER = {"the", "a", "an", "of", "and", "for", "with", "to", "in", "at", "role", "position", "opening", "remote", "india"}


def dominant_topic(text: str) -> str | None:
    """The kind of work most of the duty text is about ("Data Platform Intern" that is all Terraform)."""
    text = re.sub(r"\bno\b[^;.]*", " ", text.lower())
    counts = {t: sum(len(re.findall(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", text)) for w in words)
              for t, words in brain.TOPICS.items() if t != "research"}
    best = max(counts, key=counts.get)
    ranked = sorted(counts.values(), reverse=True)
    return best if ranked[0] >= 3 and ranked[0] >= 2 * ranked[1] else None


def fingerprint(title: str) -> str:
    """Company + role words, with ids, years, seasons and common abbreviations normalised."""
    if " — " in title:
        company, _, role = title.partition(" — ")
        title = company_key(company) + " " + role
    t = title.lower()
    t = re.sub(r"\b(20\d\d|summer|winter|spring|fall|autumn|batch|req|id)\b|#?\d{3,}", " ", t)
    words = []
    for w in re.sub(r"[^a-z]+", " ", t).split():
        words.extend(ABBREV.get(w, w).split())
    return " ".join(sorted({ABBREV.get(w, w) for w in words} - FILLER))


def work_topics(title: str, description: str = "") -> set[str]:
    """What kind of work a role is, mostly from its title. A generic title
    ("Research Intern – Visual Perception") falls back to the description."""
    role = role_of(title)
    topics = set(brain.topics_in(role)) - {"research"}
    if not topics and description:
        row = {"duties": description, "title": ""}
        topics = brain.job_topics(row) - {"research"}
    return topics


LEGAL = {"pvt", "private", "ltd", "limited", "llp", "inc", "llc", "gmbh", "corp", "corporation", "co",
         "technologies", "technology", "tech", "labs", "solutions", "software", "india", "systems"}


def company_key(name: str) -> str:
    words = [w for w in re.sub(r"[^a-z0-9 ]+", " ", name.lower()).split() if w not in LEGAL]
    return " ".join(words) or name.lower().strip()


def signatures(title: str, description: str = "") -> set[str]:
    company = company_key(title.split(" — ")[0]) if " — " in title else ""
    if not company:
        return set()
    return {f"{company}|{t}" for t in work_topics(title, description)}


def same_role(a: str, b: str) -> bool:
    x, y = set(a.split()), set(b.split())
    return bool(x and y) and len(x & y) / len(x | y) >= 0.8


# -------------------------------------------------------------------- ranking

SWE_TITLE = re.compile(r"\b(software (?:engineer|engineering|development|developer)|sde|swe|backend|back-end|frontend|front-end|full[- ]?stack|web develop(?:er|ment)|app develop(?:er|ment)|mobile develop(?:er|ment)|android|ios developer|devops|platform engineer)", re.I)
RESEARCH_TITLE = re.compile(r"\bresearch\b", re.I)


def role_of(title: str) -> str:
    """'Company — Role — Remote (APAC)' -> 'Role — Remote (APAC)'. Only the first dash separates the company."""
    company, sep, role = title.partition(" — ")
    return role if sep else title


def infer_track(o: Opportunity) -> Track:
    if o.track:
        return o.track
    role = role_of(o.title)
    # the main role is what comes before a dash or bracket:
    # "Software Engineering Intern – ML Platform" is SWE, "Applied AI Intern – Backend" is AI
    primary = re.split(r"\s[–—-]\s|\(|,|\|", role)[0]
    if RESEARCH_TITLE.search(primary):
        return "ai_research"
    if SWE_TITLE.search(primary):
        return "software_engineering"
    if set(brain.topics_in(primary)) & {"ml", "agents"}:
        return "applied_ai"
    if RESEARCH_TITLE.search(role):
        return "ai_research"
    topics = brain.job_topics({"duties": o.description, "title": o.title})
    if "research" in topics:
        return "ai_research"
    if "ml" in topics or "agents" in topics:
        return "applied_ai"
    return "software_engineering"


def to_facts(o: Opportunity) -> Facts:
    if o.pay is None:
        salary = Salary(state="unknown")
    elif o.pay.unpaid:
        salary = Salary(state="unpaid")
    elif o.pay.low is None and o.pay.high is None:
        salary = Salary(state="unspecified")
    else:
        low = o.pay.low if o.pay.low is not None else o.pay.high
        high = o.pay.high if o.pay.high is not None else o.pay.low
        salary = Salary(state="amount", currency=o.pay.currency, period=o.pay.period,
                        low=min(low, high), high=max(low, high))
    return Facts(role=infer_track(o), salary=salary, remote_india=o.remote,
                 deadline=o.deadline, applications=o.applications)


class _Profile:
    """Lets chat_brain.fit() read a CandidatePolicy."""

    def __init__(self, p: CandidatePolicy):
        self.interests = [t for t in p.interests if t in brain.TOPICS]
        self.skills = [s.lower() for s in p.skills]
        self.excluded_topics = [t for t in p.excluded_topics if t in brain.TOPICS]


_ENCODER = None


def semantic(query: str, text: str) -> float:
    """MiniLM similarity, only with WEMATCH_EMBEDDINGS=1 (too heavy for the free instance)."""
    global _ENCODER
    if not (query and text and os.environ.get("WEMATCH_EMBEDDINGS") == "1"):
        return 0.0
    try:
        if _ENCODER is None:
            from sentence_transformers import SentenceTransformer
            _ENCODER = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
        a, b = _ENCODER.encode([query, text], normalize_embeddings=True)
        return float((a * b).sum())
    except Exception:
        return 0.0


def fit(o: Opportunity, p: CandidatePolicy, query: str) -> tuple[float, list[str], set[str]]:
    row = {"duties": o.description, "title": o.title}
    topics = brain.job_topics(row)
    score, reasons = brain.fit(row, _Profile(p), query)
    if query and not p.interests:
        # no saved interests, fall back to topics in the query
        q_topics = set(brain.topics_in(query))
        overlap = q_topics & topics
        score += len(overlap)
        if overlap:
            reasons.insert(0, "Matches " + ", ".join(brain.TOPIC_LABELS[t] for t in overlap))
    score += 0.5 * semantic(query, o.description)
    return round(score, 4), reasons, topics


# ------------------------------------------------------------- verification

QUESTIONS = {
    "pay": "What is the monthly stipend for this role?",
    "remote": "Can this role be done fully remotely from India?",
    "currency": "Is the stated pay per month, and in which currency?",
}


def unknown_field(text: str) -> str:
    t = text.lower()
    if "remote" in t:
        return "remote"
    if "application" in t or "job board" in t:
        return "applications"
    if "floor not configured" in t or "no minimum stipend set" in t:
        return "floor"
    if "conversion" in t:
        return "currency"
    return "pay"


def plan_actions(results: list[dict]) -> list[dict]:
    """Group each verify pick's unknowns into steps.

    One employer message per pick (with a draft) for pay/remote/currency, a
    listing re-check for open status, and candidate questions merged by track.
    Best-fitting picks first.
    """
    plans, candidate_q = [], {}
    for r in results:
        if r["decision"] != "verify":
            continue
        fields = sorted({unknown_field(u) for u in r["unknowns"]})
        steps = []
        employer = [f for f in fields if f in QUESTIONS]
        if employer:
            company, _, role = r["title"].partition(" — ")
            greeting = f"Hi {company} team, I'm interested in the {role} role." if role \
                else f"Hi, I'm interested in the {r['title']} role."
            draft = greeting + " " + " ".join(QUESTIONS[f] for f in employer) + " Thanks!"
            steps.append({"type": "ask_employer", "fields": employer,
                          "automatable": False, "draft": draft})
        if "applications" in fields:
            steps.append({"type": "check_source", "fields": ["applications"],
                          "automatable": bool(r.get("source")),
                          "detail": "Re-fetch the listing and confirm it still accepts applications"})
        if "floor" in fields:
            candidate_q.setdefault(r["track"], []).append(r["id"])
        if steps:
            plans.append({"opportunity_id": r["id"], "title": r["title"],
                          "fit_score": r["fit_score"], "steps": steps,
                          "manual_steps": sum(not s["automatable"] for s in steps)})
    plans.sort(key=lambda a: (-a["fit_score"], a["manual_steps"], len(a["steps"])))
    out = []
    for track, ids in candidate_q.items():
        out.append({"type": "ask_candidate", "opportunity_ids": ids,
                    "question": f"What's your minimum monthly stipend for {track.replace('_', ' ')} roles?",
                    "impact": f"Settles the pay rule for {len(ids)} pick(s) at once"})
    for a in plans:
        auto = [s for s in a["steps"] if s["automatable"]]
        a["impact"] = (f"{len(a['steps'])} step(s) to make {a['title']} sendable"
                       + (f"; {len(auto)} can run automatically" if auto else ""))
        out.append(a)
    for i, a in enumerate(out, 1):
        a["priority"] = i
    return out


# ------------------------------------------------------------------- evaluate

ORDER = {"send": 0, "verify": 1, "excluded": 2, "suppress": 3}


def plain(items: list[str], facts: Facts, policy: CandidatePolicy) -> list[str]:
    """The engine's labels, said the way a student would want to read them."""
    floor = getattr(policy.floors, facts.role, None)
    s = facts.salary
    pay = (f"₹{s.low:,}" if s.low == s.high else f"₹{s.low:,}–{s.high:,}") if s.state == "amount" else ""
    out = []
    for x in items:
        if x == "India remote not allowed":
            x = "Not remote: needs an office" if facts.remote_india is False else x
        elif x == "India remote permission unknown":
            x = "Doesn't say if remote work from India is allowed"
        elif x == "Monthly pay not quantified":
            x = "No clear monthly stipend in the posting"
        elif x == "Entire stated range below role floor" and floor:
            x = f"Pays {pay} a month, below the ₹{floor:,} minimum"
        elif x.startswith("Range crosses role floor") and floor:
            x = f"Pays {pay} a month; only part of that range meets ₹{floor:,}"
        elif x == "Current application acceptance unconfirmed":
            x = "Not seen on the company's own job board recently"
        elif x.startswith("Role-specific floor not configured"):
            x = "No minimum stipend set for this kind of role"
        out.append(x)
    return out


def read_listing(o: Opportunity) -> tuple[Opportunity, list[str], list[str]]:
    """Fill in what the agent didn't send from the listing text, and flag disagreements.

    The agent's structured fields are claims too. Where the text states
    something the fields don't, the text is used; where they contradict,
    the pick goes to verify instead of trusting either side.
    """
    if not o.description:
        return o, [], []
    from listing_facts import extract
    role = role_of(o.title)
    hint = "remote" if o.remote else None
    f = extract({"title": role, "description": o.description, "workplace": hint, "url": o.source,
                 "location": o.location})
    up, notes, info = {}, [], []
    tp = f.get("pay") or {}
    agent_pay = o.pay.low if o.pay and o.pay.low is not None and not o.pay.unpaid else None
    if tp.get("incentive_only"):
        up["incentive_only"] = True
        up["pay"] = None
    elif tp.get("unpaid"):
        up["pay"] = Pay(unpaid=True)
    elif tp.get("period") == "month" and tp.get("low") is not None:
        # the listing is the primary source; an aggregator's number that disagrees is noted, not used
        if agent_pay is not None and abs(agent_pay - tp["low"]) > 0.1 * max(tp["low"], 1) \
                and abs((o.pay.high or agent_pay) - tp["high"]) > 0.1 * max(tp["high"], 1):
            info.append(f"Agent's pay ₹{agent_pay:,} disagrees with the listing (₹{tp['low']:,}/month); using the listing")
        up["pay"] = Pay(low=tp["low"], high=tp["high"])
    elif tp.get("unclear"):
        up["pay"] = None
        notes.append("Pay unclear: " + tp["unclear"])
    elif agent_pay is not None:
        # The text discusses pay or money but never confirms the agent's figure
        # ("competitive stipend", loan sizes, funding). If the text says nothing
        # about pay at all, the agent's structured field stands.
        from listing_facts import MONEY, PAY_WORDS
        if PAY_WORDS.search(o.description) or MONEY.search(o.description):
            up["pay"] = None
            notes.append(f"Pay of ₹{agent_pay:,} isn't stated in the listing")
    if f.get("abroad_only"):
        up["abroad_only"] = True
    text_says = f.get("remote_india")
    stated_in_text = f.get("source") not in (None, "ATS workplace field")
    if f.get("state_only"):
        up["remote"] = None
        notes.append("Remote, but only for one state: " + f["state_only"][:120])
    elif text_says is False and f.get("workplace") in ("onsite", "hybrid") and stated_in_text:
        up["remote"] = False   # "report to our Pune office" beats a remote tag
    elif text_says is None and f.get("workplace") == "hybrid" and stated_in_text:
        up["remote"] = None    # "hybrid optional"
    elif o.remote is False and text_says is True and stated_in_text:
        up["remote"] = None    # tagged onsite, text says remote within India
        notes.append("Work mode conflicts: tagged onsite, listing says remote")
    elif o.remote is True and text_says is not True and not f.get("abroad_only"):
        up["remote"] = None    # a remote tag alone doesn't say India is allowed
    elif o.remote is None and text_says is not None:
        up["remote"] = text_says
    for key in ("fee_required", "filled"):
        if f.get(key) and not getattr(o, key):
            up[key] = True
    for key in ("experience_years", "apply_risk", "internship_unclear"):
        if f.get(key) and not getattr(o, key):
            up[key] = f[key]
    if o.internship is None:
        up["internship"] = f.get("internship")
    if o.senior is None:
        up["senior"] = f.get("senior")
    return o.model_copy(update=up), notes, info


def evaluate(req: EvaluateRequest, store: PolicyStore | None = None) -> dict:
    policy = req.policy
    if policy is None:
        if not (req.candidate_id and store):
            policy = CandidatePolicy()
        else:
            policy = store.get(req.candidate_id)
    as_of = req.as_of or date.today().isoformat()
    results = []
    for i, o in enumerate(req.picks, 1):
        o, notes, info = read_listing(o)
        facts = to_facts(o)
        d = policy_decision(facts, policy.floors, as_of)
        conflicts, unknowns = list(d["conflicts"]), list(d["unknowns"]) + notes
        if o.experience_years and o.experience_years >= 2 and policy.internships_only:
            conflicts.append(f"Needs {o.experience_years}+ years of experience")
        if o.internship_unclear and policy.internships_only:
            unknowns.append("Not clearly an internship (fellowship, assistantship or apprenticeship)")
        if o.filled:
            conflicts.append("Listing says the position has been filled")
        if o.incentive_only:
            conflicts.append("Pay is incentives only, no fixed stipend")
        if o.fee_required:
            conflicts.append("Asks the candidate to pay a fee")
        if o.apply_risk:
            unknowns.append("Apply channel not verified: " + o.apply_risk)
        if o.abroad_only:
            conflicts.append("Remote only for people outside India")
        if policy.internships_only and not o.internship_unclear and (o.internship is False or o.senior):
            conflicts.append("Senior role, not an internship" if o.senior else "Not an internship")
        if policy.remote_only and o.remote is False and "India remote not allowed" not in conflicts:
            conflicts.append("Onsite only; candidate requires remote")
        if not policy.remote_only:
            # remote permission is irrelevant unless the candidate needs remote
            conflicts = [c for c in conflicts if "remote not allowed" not in c]
            unknowns = [u for u in unknowns if "remote" not in u.lower()]
        score, reasons, topics = fit(o, policy, req.query)
        blocked = [t for t in policy.excluded_topics if t in topics]
        title_topics = set(brain.topics_in(role_of(o.title).split("(")[0]))
        dominant = blocked and dominant_topic(o.description) in blocked
        if blocked and (set(blocked) & title_topics or dominant
                        or not (set(policy.interests) & (topics - set(blocked)))):
            conflicts.append(f"Candidate ruled out {brain.TOPIC_LABELS.get(blocked[0], blocked[0])}")
        conflicts, unknowns = plain(conflicts, facts, policy), plain(unknowns, facts, policy)
        state = "excluded" if conflicts else "verify" if unknowns else "send"
        suppressed = None
        if o.id in policy.rejected_ids:
            suppressed = "Candidate already rejected this opportunity"
        elif any(same_role(fingerprint(o.title), fp) for fp in policy.rejected_fingerprints):
            suppressed = "Same role as one the candidate rejected (reposted)"
        elif signatures(o.title, o.description) & set(policy.rejected_signatures):
            suppressed = "Looks like a repost of a role the candidate rejected (same company, same work)"
        elif o.id in policy.applied_ids:
            suppressed = "Candidate already applied"
        if suppressed:
            state = "suppress"
        results.append({
            "id": o.id, "title": o.title, "track": facts.role,
            "decision": state, "host_rank": o.host_rank or i,
            "fit_score": score, "fit": reasons, "topics": sorted(topics),
            "reasons": d["reasons"] + info + ([suppressed] if suppressed else []),
            "conflicts": conflicts, "unknowns": unknowns,
            "source": o.source,
        })
    ranked = sorted(results, key=lambda r: (ORDER[r["decision"]], -r["fit_score"], r["host_rank"]))
    for i, r in enumerate(ranked, 1):
        r["layer_rank"] = i
    counts = {k: sum(r["decision"] == k for r in results) for k in ORDER}
    return {
        "candidate_id": policy.candidate_id,
        "as_of": as_of,
        "summary": counts,
        "deliver": [r["id"] for r in ranked if r["decision"] == "send"],
        "decisions": ranked,
        "next_actions": plan_actions(results),
    }


# ------------------------------------------------------------- real listings

OPEN_WINDOW = timedelta(hours=36)


def listing_to_pick(row: dict, now: datetime | None = None) -> dict:
    """A stored listing as an Opportunity. Only stated facts are passed on."""
    f = row["facts"]
    pay = f.get("pay") or None
    pick_pay = None
    notes = []
    if pay and pay.get("unpaid") and not pay.get("incentive_only"):
        pick_pay = {"unpaid": True}
    elif pay and pay.get("period") == "month" and pay.get("currency") in ("INR", None) \
            and pay.get("low") is not None:
        pick_pay = {"low": pay["low"], "high": pay["high"]}
    elif pay:
        notes.append(pay.get("unclear", "pay unclear"))
    now = now or datetime.now(timezone.utc)
    last_seen = datetime.fromisoformat(row["last_seen"])
    fresh = now - last_seen <= OPEN_WINDOW
    return {
        "id": row["id"],
        "title": f"{row['company']} — {row['title']}",
        "description": row.get("description") or "",
        "location": row.get("location"),
        "pay": pick_pay,
        "remote": f.get("remote_india"),
        # listed on the employer's own job board in the last collection run
        "applications": "open" if fresh else None,
        "source": row.get("url"),
        "internship": f.get("internship"),
        "senior": f.get("senior"),
        "abroad_only": f.get("abroad_only"),
        "fee_required": bool(f.get("fee_required")),
        "apply_risk": f.get("apply_risk"),
        "filled": bool(f.get("filled")),
        "experience_years": f.get("experience_years"),
        "internship_unclear": f.get("internship_unclear"),
        "incentive_only": bool((f.get("pay") or {}).get("incentive_only")),
    }


def search(store: Store, policy: CandidatePolicy, query: str = "", limit: int = 20,
           now: datetime | None = None) -> dict:
    rows = store.open_listings()
    if policy.internships_only:
        rows = [r for r in rows if r["facts"].get("internship") and not r["facts"].get("senior")]
    picks = [listing_to_pick(r, now) for r in rows]
    # cheap pre-ranking so evaluate() sees the most relevant 100
    prof = _Profile(policy)
    q_topics = set(brain.topics_in(query))
    def pre(p):
        row = {"duties": p["description"], "title": p["title"]}
        topics = brain.job_topics(row)
        if any(t in topics for t in prof.excluded_topics):
            return -1
        score, _ = brain.fit(row, prof, query)
        return score + len(q_topics & topics) + 0.2 * cosine(query, p["title"] + " " + p["description"][:500])
    picks.sort(key=pre, reverse=True)
    picks = picks[:100]
    for i, p in enumerate(picks, 1):
        p["host_rank"] = i
    if not picks:
        return {"summary": {k: 0 for k in ORDER}, "deliver": [], "decisions": [], "next_actions": [],
                "searched": len(rows)}
    result = evaluate(EvaluateRequest(policy=policy, picks=picks, query=query))
    result["decisions"] = result["decisions"][:limit]
    result["searched"] = len(rows)
    return result


def explain(result: dict, opportunity_id: str) -> str:
    r = next((x for x in result["decisions"] if x["id"] == opportunity_id), None)
    if r is None:
        return f"No decision for {opportunity_id} in this batch."
    parts = [f"{r['title']}: {r['decision'].upper()}."]
    if r["fit"]:
        parts.append("Fit: " + "; ".join(r["fit"]) + ".")
    if r["conflicts"]:
        parts.append("Blocked by: " + "; ".join(r["conflicts"]) + ".")
    if r["unknowns"]:
        parts.append("Unknown (not guessed): " + "; ".join(r["unknowns"]) + ".")
    for a in result["next_actions"]:
        if a.get("opportunity_id") == opportunity_id:
            parts.append("Next: " + "; ".join(
                ("ask the employer about " + ", ".join(st["fields"])) if st["type"] == "ask_employer"
                else st.get("detail", st["type"]) for st in a["steps"]) + ".")
        elif opportunity_id in a.get("opportunity_ids", []):
            parts.append("Next: ask the candidate: " + a["question"])
    return " ".join(parts)


def sample_request() -> dict:
    """Demo request built from the five case-study listings."""
    from case_study import JOBS
    picks = []
    for i, j in enumerate(JOBS, 1):
        picks.append({"id": j["id"], "title": j["title"], "description": j["duties"],
                      "track": j["track"],
                      "pay": {"low": j["pay"][0], "high": j["pay"][1]} if j["pay"] else None,
                      "remote": j["remote"], "deadline": j["deadline"], "host_rank": i,
                      "source": j["refs"][0][1] if j.get("refs") else None})
    return {"policy": {"candidate_id": "demo", "remote_only": True,
                       "floors": {"ai_research": 15000, "software_engineering": 15000},
                       "interests": ["ml"], "skills": ["python", "pytorch"],
                       "excluded_topics": ["devops"]},
            "query": "remote ML internship", "picks": picks}


if __name__ == "__main__":
    print(json.dumps(evaluate(EvaluateRequest.model_validate(sample_request())), indent=2))
