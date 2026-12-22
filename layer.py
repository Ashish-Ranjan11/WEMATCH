"""Decision layer for job agents.

The agent sends its picks plus a candidate policy and gets back, per pick,
send / verify / excluded / suppress with reasons and a fit score, and a plan
for whatever is still unknown. Missing facts stay unknown (verify), they're
never filled in.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

import chat_brain as brain
from matcher import cosine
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
    host_rank: int | None = Field(default=None, ge=1)
    host_score: float | None = None


class CandidatePolicy(Strict):
    """What the candidate needs. Hard rules exclude, interests and skills rank."""
    candidate_id: str = Field(default="anonymous", min_length=1, max_length=120)
    floors: Floors = Field(default_factory=Floors)
    remote_only: bool = False
    interests: list[str] = Field(default_factory=list, max_length=12)
    skills: list[str] = Field(default_factory=list, max_length=40)
    excluded_topics: list[str] = Field(default_factory=list, max_length=12)
    rejected_ids: list[str] = Field(default_factory=list, max_length=500)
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


# ------------------------------------------------------------------- storage

class PolicyStore:
    """Policies and feedback in SQLite. TODO: Postgres."""

    def __init__(self, path: str | None = None):
        self.path = path or os.environ.get("WEMATCH_DB", str(Path("/tmp") / "wematch_layer.db"))
        self.lock = threading.Lock()
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE IF NOT EXISTS policies (cid TEXT PRIMARY KEY, body TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS feedback (cid TEXT, oid TEXT, signal TEXT, reason TEXT, at TEXT)")

    def get(self, cid: str) -> CandidatePolicy:
        with sqlite3.connect(self.path) as db:
            row = db.execute("SELECT body FROM policies WHERE cid=?", (cid,)).fetchone()
        return CandidatePolicy.model_validate_json(row[0]) if row else CandidatePolicy(candidate_id=cid)

    def put(self, policy: CandidatePolicy) -> CandidatePolicy:
        with self.lock, sqlite3.connect(self.path) as db:
            db.execute("INSERT OR REPLACE INTO policies VALUES (?,?)",
                       (policy.candidate_id, policy.model_dump_json()))
        return policy

    def feedback(self, fb: FeedbackRequest) -> CandidatePolicy:
        policy = self.get(fb.candidate_id)
        if fb.signal == "rejected" and fb.opportunity_id not in policy.rejected_ids:
            policy.rejected_ids.append(fb.opportunity_id)
        if fb.signal == "applied" and fb.opportunity_id not in policy.applied_ids:
            policy.applied_ids.append(fb.opportunity_id)
        with self.lock, sqlite3.connect(self.path) as db:
            db.execute("INSERT INTO feedback VALUES (?,?,?,?,?)",
                       (fb.candidate_id, fb.opportunity_id, fb.signal, fb.reason,
                        date.today().isoformat()))
        return self.put(policy)

    def history(self, cid: str) -> list[dict]:
        with sqlite3.connect(self.path) as db:
            rows = db.execute("SELECT oid, signal, reason, at FROM feedback WHERE cid=? ORDER BY rowid",
                              (cid,)).fetchall()
        return [dict(zip(("opportunity_id", "signal", "reason", "at"), r)) for r in rows]


# -------------------------------------------------------------------- ranking

def infer_track(o: Opportunity) -> Track:
    if o.track:
        return o.track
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
    if "application" in t:
        return "applications"
    if "floor not configured" in t:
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
        facts = to_facts(o)
        d = policy_decision(facts, policy.floors, as_of)
        conflicts, unknowns = list(d["conflicts"]), list(d["unknowns"])
        if policy.remote_only and o.remote is False and "India remote not allowed" not in conflicts:
            conflicts.append("Onsite only; candidate requires remote")
        if not policy.remote_only:
            # remote permission is irrelevant unless the candidate needs remote
            conflicts = [c for c in conflicts if "remote not allowed" not in c]
            unknowns = [u for u in unknowns if "remote" not in u.lower()]
        score, reasons, topics = fit(o, policy, req.query)
        blocked = [t for t in policy.excluded_topics if t in topics]
        if blocked and not (set(policy.interests) & (topics - set(blocked))):
            conflicts.append(f"Candidate ruled out {brain.TOPIC_LABELS.get(blocked[0], blocked[0])}")
        state = "excluded" if conflicts else "verify" if unknowns else "send"
        suppressed = None
        if o.id in policy.rejected_ids:
            suppressed = "Candidate already rejected this opportunity"
        elif o.id in policy.applied_ids:
            suppressed = "Candidate already applied"
        if suppressed:
            state = "suppress"
        results.append({
            "id": o.id, "title": o.title, "track": facts.role,
            "decision": state, "host_rank": o.host_rank or i,
            "fit_score": score, "fit": reasons, "topics": sorted(topics),
            "reasons": d["reasons"] + ([suppressed] if suppressed else []),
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
