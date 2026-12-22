"""Rectify mode: check what a job agent already showed or told a candidate.

The agent sends the items it handled (what it did with each, and what it
said about it) and optionally the chat transcript. Every item goes through
layer.evaluate against the saved policy; the result is compared with what
the agent did, and the agent's claims are compared with the listing text.
Each mismatch comes back as a correction the agent can act on.

Error types follow reliability/run.py:
  harmful            shown, saved or applied, but the layer says excluded/suppress
  unflagged          presented as a match while the layer says verify
  missed             hidden, but the layer says send or verify
  claim_contradicted the agent said something the listing contradicts
  claim_unsupported  the agent stated a fact the listing doesn't contain

The transcript is only read. Constraints the candidate stated in chat but
the saved policy lacks come back as policy_gaps with a suggested patch;
nothing is saved, and items are still audited against the saved policy.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from types import SimpleNamespace
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

import chat_brain as brain
from layer import CandidatePolicy, EvaluateRequest, Opportunity, PolicyStore, evaluate, infer_track, plain_text
from listing_facts import INDIA, MONEY, PAY_WORDS, extract, pay_from_text, sentences

ORDER = {"send": 0, "verify": 1, "excluded": 2, "suppress": 3}
SHOWN = ("shown", "applied", "saved")
MAX_TRANSCRIPT_CHARS = 50_000


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AgentClaims(Strict):
    """What the agent told the candidate about one job."""
    pay: int | str | None = Field(default=None, description="Monthly INR figure, or the agent's own words")
    remote: bool | None = None
    location: str | None = Field(default=None, max_length=200)
    deadline: str | None = Field(default=None, max_length=60)
    applications: Literal["open", "closed"] | None = None
    text: str | None = Field(default=None, max_length=5000, description="Anything else the agent said about it")

    @model_validator(mode="after")
    def _pay_not_negative(self):
        if isinstance(self.pay, int) and self.pay < 0:
            raise ValueError("pay must be >= 0")
        return self


class AuditItem(Opportunity):
    # agents pass their own objects through (company, url, salary...); keep
    # what we read and drop the rest instead of rejecting the whole audit
    model_config = ConfigDict(extra="ignore")

    agent_action: Literal["shown", "applied", "saved", "hidden"] = "shown"
    agent_claims: AgentClaims = Field(default_factory=AgentClaims)


class Turn(Strict):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=MAX_TRANSCRIPT_CHARS)


class AuditRequest(Strict):
    candidate_id: str | None = Field(default=None, max_length=120)
    policy: CandidatePolicy | None = None
    items: list[AuditItem] = Field(max_length=100)
    transcript: list[Turn] | None = Field(default=None, max_length=200)
    query: str = Field(default="", max_length=2000)
    as_of: str | None = None
    use_model: bool = True

    @field_validator("items")
    @classmethod
    def _some_items(cls, v):
        if not v:
            # same type as pydantic's own, so clients that map it keep working
            raise PydanticCustomError("too_short", "Send at least one item to audit")
        return v

    @field_validator("as_of")
    @classmethod
    def _iso_date(cls, v):
        if v is not None:
            try:
                date.fromisoformat(v)
            except ValueError:
                raise ValueError("as_of must be a date like 2026-12-23") from None
        return v

    @model_validator(mode="after")
    def _limits(self):
        ids = [i.id for i in self.items]
        if len(set(ids)) != len(ids):
            raise ValueError("item ids must be unique")
        if self.transcript and sum(len(t.content) for t in self.transcript) > MAX_TRANSCRIPT_CHARS:
            raise ValueError(f"transcript is longer than {MAX_TRANSCRIPT_CHARS} characters")
        return self


# ------------------------------------------------------------ listing facts

def _verbatim(quote: str | None, text: str) -> str | None:
    """listing_facts tidies sentences a little ("Rs. 7,000" -> "Rs 7,000").
    Give back the listing's own wording where it can be found."""
    if not quote or quote in text:
        return quote
    words = quote.split()
    m = re.search(r"\.?\s+".join(re.escape(w) for w in words), text)
    return m.group(0) if m else quote


def _sentence_with(text: str, needle: str) -> str | None:
    return next((s for s in sentences(text) if needle.lower() in s.lower()), None)


DATE_FORMATS = ("%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%d %b, %Y", "%d %B, %Y", "%b %d %Y", "%B %d %Y",
                "%b %d, %Y", "%B %d, %Y")


def _date(s: str | None) -> date | None:
    if not s:
        return None
    s = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s.strip())
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def listing_facts(o: Opportunity) -> dict:
    """The facts a claim can be checked against, each with the sentence it came from.

    Text only: the agent's own structured fields are claims, not evidence.
    The location field is the one exception, since it comes from the board.
    """
    text = o.description or ""
    role = o.title.partition(" — ")[2] or o.title
    f = extract({"title": role, "description": text, "location": o.location, "url": o.source})
    out: dict[str, Any] = {"_raw": f}
    p = f.get("pay") or {}
    if p.get("unpaid"):
        out["pay"] = {"value": "unpaid", "quote": _verbatim(p.get("source"), text)}
    elif p.get("period") == "month" and p.get("low") is not None:
        out["pay"] = {"value": {"low": p["low"], "high": p["high"], "currency": "INR", "period": "month"},
                      "quote": _verbatim(p.get("source"), text),
                      "approx": bool(p.get("converted_from"))}
    elif p.get("source"):
        out["pay_unclear"] = {"value": None, "quote": _verbatim(p["source"], text),
                              "why": p.get("unclear") or "pay unclear"}
    wp = f.get("workplace")
    src = f.get("source")
    if wp and src:
        if f.get("abroad_only"):
            out["remote"] = {"value": False, "quote": _verbatim(src, text), "why": "remote only outside India"}
        elif wp == "remote":
            out["remote"] = {"value": True, "quote": _verbatim(src, text)}
        elif wp in ("onsite", "hybrid") and f.get("remote_india") is False:
            out["remote"] = {"value": False, "quote": _verbatim(src, text)}
    if f.get("deadline_text"):
        d = _date(f["deadline_text"])
        if d:
            out["deadline"] = {"value": d.isoformat(),
                               "quote": _verbatim(_sentence_with(text, f["deadline_text"]), text)}
    if f.get("filled"):
        out["applications"] = {"value": "closed", "quote": _verbatim(f["filled"], text)}
    if f.get("fee_required"):
        out["fee_required"] = {"value": True, "quote": _verbatim(f["fee_required"], text)}
    return out


# -------------------------------------------------------------- the claims

CITY_ALIASES = {"bangalore": "bengaluru", "gurgaon": "gurugram", "bombay": "mumbai",
                "new delhi": "delhi", "madras": "chennai", "calcutta": "kolkata"}


def _city(s: str) -> str:
    s = s.lower().strip()
    return CITY_ALIASES.get(s, s)


FOREIGN = re.compile(r"(?<![A-Za-z])(USD|EUR|GBP|AUD|CAD|SGD|AED|JPY|CHF)(?![A-Za-z])|(US\$|\$|€|£|¥)"
                     r"|\b(dollars?|euros?|pounds?)\b", re.I)
SYMBOLS = {"$": "USD", "us$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY",
           "dollar": "USD", "dollars": "USD", "euro": "EUR", "euros": "EUR", "pound": "GBP", "pounds": "GBP"}


def _claim_currency(pay: int | str | None) -> str | None:
    """A non-rupee currency the agent named in a pay claim, if any."""
    if not isinstance(pay, str):
        return None
    m = FOREIGN.search(pay)
    if not m:
        return None
    word = m.group(0).lower()
    return SYMBOLS.get(word) or m.group(0).upper()


def _claimed_monthly(pay: int | str | None) -> int | None:
    """The agent's pay claim as a monthly INR figure; 0 means it said unpaid."""
    if pay is None or isinstance(pay, bool):
        return None
    if isinstance(pay, int):
        return pay
    p = pay_from_text(pay if PAY_WORDS.search(pay) or MONEY.search(pay) else "stipend " + pay)
    if not p:
        return None
    if _claim_currency(pay) and not p.get("converted_from"):
        return None  # digits in another currency aren't a rupee figure
    if p.get("unpaid"):
        return 0
    if p.get("low") is not None and p.get("period") in ("month", None):
        return p["low"]
    return None


NOT_REMOTE = re.compile(r"\b(not|isn'?t|is not|aren'?t|no|never|can'?t|cannot)\s+(?:a\s+|fully\s+|really\s+|be\s+done\s+|work\s+|be\s+)?"
                        r"(remote|remotely|work from home|wfh)\b", re.I)


def _claims_from_text(claims: AgentClaims) -> AgentClaims:
    """Free text like "₹20k a month, fully remote" fills pay and remote if
    the agent didn't send them as fields."""
    t = claims.text
    if not t:
        return claims
    up = {}
    if claims.pay is None and (PAY_WORDS.search(t) or MONEY.search(t) or re.search(r"\bunpaid\b", t, re.I)):
        p = pay_from_text(t)
        if p and (p.get("unpaid") or p.get("low") is not None):
            up["pay"] = t
    if claims.remote is None:
        if NOT_REMOTE.search(t) or re.search(r"\b(onsite|on-site|in[- ]office|from the office|hybrid)\b", t, re.I):
            up["remote"] = False
        elif re.search(r"(?<!not )(?<!isn't )\b(remote|work from home|wfh)\b", t, re.I):
            up["remote"] = True
    return claims.model_copy(update=up) if up else claims


def check_claims(o: Opportunity, claims: AgentClaims, facts: dict, decision: dict) -> tuple[dict, dict]:
    """Returns (contradicted, unsupported), each {field: {"said", "value", "quote", ...}}."""
    contradicted, unsupported = {}, {}
    has_text = bool((o.description or "").strip())
    claims = _claims_from_text(claims)

    def unsupported_if_text(field, said, quote=None, why=None):
        if has_text:
            unsupported[field] = {"said": said, "value": None, "quote": quote,
                                  "why": why or "The listing doesn't say this"}

    # pay
    if claims.pay is not None:
        said = _claimed_monthly(claims.pay)
        currency = _claim_currency(claims.pay)
        lp = facts.get("pay")
        in_range = bool(lp and lp["value"] != "unpaid" and said is not None and
                        lp["value"]["low"] * 0.8 <= said <= lp["value"]["high"] * 1.2)
        if currency and lp and lp["value"] != "unpaid" and not in_range:
            # the listing pays in rupees; a figure in another currency is a
            # different amount, whatever the digits say
            contradicted["pay"] = {"said": claims.pay, "value": lp["value"], "quote": lp["quote"],
                                   "why": f"that is in {currency}; the listing pays {_money(lp['value'])} in rupees"}
        elif lp and lp["value"] == "unpaid":
            if said is None or said > 0:
                contradicted["pay"] = {"said": claims.pay, "value": "unpaid", "quote": lp["quote"]}
        elif lp:
            low, high = lp["value"]["low"], lp["value"]["high"]
            slack = 0.2 if lp.get("approx") else 0.1
            if said is not None and not (low * (1 - slack) <= said <= high * (1 + slack)):
                contradicted["pay"] = {"said": claims.pay, "value": lp["value"], "quote": lp["quote"]}
        elif facts.get("pay_unclear"):
            u = facts["pay_unclear"]
            unsupported_if_text("pay", claims.pay, u["quote"], f"The listing doesn't give a clear monthly figure ({u['why']})")
        else:
            unsupported_if_text("pay", claims.pay)

    # remote
    if claims.remote is not None:
        lr = facts.get("remote")
        if lr is None:
            unsupported_if_text("remote", claims.remote)
        elif lr["value"] != claims.remote:
            contradicted["remote"] = {"said": claims.remote, "value": lr["value"], "quote": lr["quote"],
                                      **({"why": lr["why"]} if lr.get("why") else {})}

    # location
    if claims.location:
        place = claims.location.split(",")[0].strip()
        if re.search(r"\bremote\b", place, re.I):
            if claims.remote is None and "remote" not in contradicted and "remote" not in unsupported:
                lr = facts.get("remote")
                if lr is None:
                    unsupported_if_text("location", claims.location)
                elif lr["value"] is False:
                    contradicted["location"] = {"said": claims.location, "value": "not remote from India",
                                                "quote": lr["quote"]}
        elif place:
            text = o.description or ""
            board = f"Location: {o.location}" if o.location else ""
            hay = (text + "\n" + board).lower()
            wanted = _city(place)
            if wanted in hay or place.lower() in hay or any(
                    _city(m.group(0)) == wanted for m in INDIA.finditer(hay)):
                pass
            else:
                found = next(((m.group(0), s) for s in sentences(text) + ([board] if board else [])
                              for m in [INDIA.search(s)] if m and m.group(0).lower() != "india"), None)
                if found:
                    contradicted["location"] = {"said": claims.location, "value": found[0],
                                                "quote": _verbatim(found[1], text)}
                else:
                    unsupported_if_text("location", claims.location)

    # deadline
    if claims.deadline:
        said = _date(claims.deadline)
        ld = facts.get("deadline")
        if said and ld and ld["value"] != said.isoformat():
            contradicted["deadline"] = {"said": claims.deadline, "value": ld["value"], "quote": ld["quote"]}
        elif said and not ld:
            unsupported_if_text("deadline", claims.deadline)

    # applications
    if claims.applications:
        la = facts.get("applications")
        if la and claims.applications == "open":
            contradicted["applications"] = {"said": "open", "value": "closed", "quote": la["quote"]}
        elif not la and claims.applications == "closed":
            unsupported_if_text("applications", "closed")
        elif not la and claims.applications == "open":
            # openness is never stated in the text; the layer knows it only
            # from the employer's own board. Flag it when the layer can't confirm.
            if any("job board" in u.lower() or "application" in u.lower() for u in decision.get("unknowns", [])):
                unsupported["applications"] = {
                    "said": "open", "value": None, "quote": None,
                    "why": "Not confirmed on the employer's own job board"}
    return contradicted, unsupported


# ------------------------------------------------------------ the transcript

REJECT = re.compile(r"\b(not interested in|said no to|say no to|no to|rejected|reject|pass on|skip|drop|hide|remove|"
                    r"don'?t want|do not want|don'?t show|stop showing|not applying to|not the)\b"
                    r"([^.?!\n]{0,100})", re.I)
ORDINAL_REF = re.compile(r"\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last)\b(?: one| role| job| pick)?", re.I)
ORDINAL_IDX = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2,
               "fourth": 3, "4th": 3, "fifth": 4, "5th": 4, "last": -1}
LEGAL = {"pvt", "private", "ltd", "limited", "llp", "inc", "llc", "gmbh", "corp", "co", "technologies",
         "technology", "tech", "labs", "solutions", "software", "india", "systems", "ai", "io"}
ROLE_FILLER = {"intern", "internship", "the", "and", "for", "remote", "role", "of", "a", "an"}


def _company_words(title: str) -> list[str]:
    company = title.partition(" — ")[0] if " — " in title else ""
    words = re.sub(r"[^a-z0-9 ]+", " ", company.lower()).split()
    names = [w for w in words if w not in LEGAL and len(w) >= 3]
    return names


def _rejected_items(turn: str, items: list[AuditItem], last_shown: list[str]) -> list[str]:
    """Item ids a user turn turns down, by company name or by position in the
    list the agent showed ("not the second one")."""
    hits: list[str] = []
    for m in REJECT.finditer(turn.lower()):
        phrase = m.group(2)
        found = []
        for it in items:
            names = _company_words(it.title)
            if names and any(re.search(r"(?<![a-z0-9])" + re.escape(n) + r"(?![a-z0-9])", phrase) for n in names):
                found.append(it)
        if len(found) > 1:
            # two roles at one company: keep the one whose role words are named
            def role_hits(it):
                role = (it.title.partition(" — ")[2] or it.title).lower()
                return sum(1 for w in re.findall(r"[a-z]+", role) if w not in ROLE_FILLER
                           and re.search(r"\b" + re.escape(w) + r"\b", phrase))
            best = max(role_hits(it) for it in found)
            if best:
                found = [it for it in found if role_hits(it) == best]
        ids = [it.id for it in found]
        if not ids and last_shown:
            o = ORDINAL_REF.search(phrase)
            if o:
                idx = ORDINAL_IDX[o.group(1).lower()]
                if -len(last_shown) <= idx < len(last_shown):
                    ids = [last_shown[idx]]
        hits.extend(i for i in ids if i not in hits)
    return hits


FLOOR_TRACKS = ("ai_research", "software_engineering", "applied_ai", "other")


def _floor_fields(stated: dict[str, int], listing_tracks: list[str]) -> dict[str, int]:
    """Policy floor fields for the floors one user turn stated.

    The chat parser gives {"research": n} or {"engineering": n} when the user
    named a track, and both with the same amount when they didn't.
    """
    if not stated:
        return {}
    if set(stated) == {"research", "engineering"} and len(set(stated.values())) == 1:
        amount = stated["research"]
        return {f"floors.{t}": amount for t in listing_tracks if t in FLOOR_TRACKS}
    names = {"research": "floors.ai_research", "engineering": "floors.software_engineering"}
    return {names[t]: amount for t, amount in stated.items() if t in names}


# A topic key can be wider than what the candidate ruled out. "data" covers data
# science and analytics too, so "not doing data engineering" names the narrower
# topic instead of all of "data".
NARROWER = {
    "data": (("data engineering", re.compile(r"\bdata[- ]engineer(?:ing|s)?\b")),),
}


def _exclusion_named(topic: str, content: str) -> str:
    """What to put in excluded_topics for an exclusion of `topic` said in `content`."""
    text = content.lower()
    for name, pattern in NARROWER.get(topic, ()):
        if pattern.search(text):
            return name
    return topic


def _narrow_hits(names: list[str], items: list) -> set[str]:
    """Items whose own title names one of the narrower exclusions. The engine
    only knows topic keys, so these are matched here for would_fail."""
    patterns = [p for t in NARROWER.values() for name, p in t if name in names]
    return {it.id for it in items
            if any(p.search(it.title.partition(" — ")[2].lower() or it.title.lower()) for p in patterns)}


def stated_constraints(transcript: list[Turn], policy: CandidatePolicy,
                       items: list[AuditItem]) -> tuple[list[dict], dict]:
    """Constraints from the user's own turns that the saved policy lacks.

    Returns (policy_gaps, suggested_policy). Later turns win, so "no devops"
    followed by "devops is fine" leaves no gap.
    """
    floors = policy.floors
    # a plain "nothing under 15k" is about the jobs on screen, so it lands on
    # whatever tracks those jobs fall in (ML internships are applied_ai)
    listing_tracks = list(dict.fromkeys(infer_track(it) for it in items)) or \
        ["ai_research", "software_engineering"]
    state = SimpleNamespace(
        last_shown=[i.id for i in items if i.agent_action in SHOWN],
        excluded_topics=list(policy.excluded_topics), interests=list(policy.interests),
        skills=list(policy.skills), excluded_ids=[], remote_only=policy.remote_only,
        research_floor=floors.ai_research, engineering_floor=floors.software_engineering)
    said: dict[str, tuple[int, str, Any]] = {}
    rejected: dict[str, tuple[int, str]] = {}
    for i, turn in enumerate(transcript):
        if turn.role != "user" or not turn.content.strip():
            continue
        delta = brain.parse_turn(turn.content, state)
        if delta["act"] in ("greet", "thanks", "help", "reset", "all"):
            continue
        brain.merge(state, delta)
        for field, amount in _floor_fields(delta["floors"], listing_tracks).items():
            said[field] = (i, turn.content, amount)
        if delta["remote"] is not None:
            said["remote_only"] = (i, turn.content, delta["remote"])
        for t in delta["exclude_topics"]:
            said[f"excluded_topics:{t}"] = (i, turn.content, _exclusion_named(t, turn.content))
        for t in delta["include_topics"]:
            said.pop(f"excluded_topics:{t}", None)
        for rid in _rejected_items(turn.content, items, state.last_shown):
            rejected.setdefault(rid, (i, turn.content))

    gaps, patch = [], {}
    new_floors = floors.model_dump()
    for track in FLOOR_TRACKS:
        field = f"floors.{track}"
        if field not in said:
            continue
        i, content, stated = said[field]
        saved = getattr(floors, track)
        if stated is not None and (saved is None or stated > saved):
            gaps.append({"field": field, "stated": stated, "saved": saved, "user_said": content, "turn_index": i})
            new_floors[track] = stated
    if new_floors != floors.model_dump():
        patch["floors"] = new_floors
    if "remote_only" in said and state.remote_only and not policy.remote_only:
        i, content, _ = said["remote_only"]
        gaps.append({"field": "remote_only", "stated": True, "saved": False, "user_said": content, "turn_index": i})
        patch["remote_only"] = True
    new_topics = [t for t in state.excluded_topics if t not in policy.excluded_topics]
    for t in new_topics:
        i, content, named = said.get(f"excluded_topics:{t}", (None, "", t))
        if i is None or named in policy.excluded_topics:
            continue
        gaps.append({"field": "excluded_topics", "stated": named, "saved": list(policy.excluded_topics),
                     "user_said": content, "turn_index": i})
    added = [g["stated"] for g in gaps if g["field"] == "excluded_topics"]
    if added:
        patch["excluded_topics"] = list(policy.excluded_topics) + added
    new_rejections = [rid for rid in rejected if rid not in policy.rejected_ids]
    titles = {it.id: it.title for it in items}
    for rid in new_rejections:
        i, content = rejected[rid]
        gaps.append({"field": "rejected_ids", "stated": rid, "saved": None, "title": titles[rid],
                     "user_said": content, "turn_index": i})
    if new_rejections:
        patch["rejected_ids"] = list(policy.rejected_ids) + new_rejections
    gaps.sort(key=lambda g: g["turn_index"])
    return gaps, patch


# --------------------------------------------------------------- the audit

# direction controls, U+061C included; layer.plain_text covers the rest of its
# own set, this makes sure nothing an agent forwards can reorder the text
BIDI = re.compile("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
# values that are identifiers, the agent's own titles echoed back as sent, or
# verbatim listing quotes, not prose we wrote
KEEP_AS_SENT = {"opportunity_id", "opportunity_ids", "id", "title", "user_said", "agent_said", "candidate_id",
                "quote", "stated", "field",
                "error", "fix", "decision", "agent_action", "type", "fields", "evidence"}


def human(text: str | None) -> str:
    return plain_text(BIDI.sub("", text or ""))


def _human_all(value, key=None):
    """Every prose string in an audit answer without bidi controls."""
    if key in KEEP_AS_SENT:
        return value
    if isinstance(value, str):
        return BIDI.sub("", value)
    if isinstance(value, dict):
        return {k: _human_all(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_human_all(v, key) for v in value]
    return value


def _plain_reason(text: str) -> str:
    if text.startswith("Candidate "):
        return "you " + text[len("Candidate "):]
    return text[:1].lower() + text[1:]


def _note(title: str, why: str) -> str:
    title, why = human(title), human(why)
    company, _, role = title.partition(" — ")
    name = f"the {role} role at {company}" if role else title
    return (f"I suggested {name} and you applied, but it doesn't meet what you asked for: "
            f"{_plain_reason(why)}. I'd stop here and not spend more time on it. If the employer "
            f"replies, it's fine to withdraw politely. Sorry about that.")


def _action_for(oid: str, actions: list[dict]) -> dict | None:
    return next((a for a in actions if a.get("opportunity_id") == oid
                 or oid in a.get("opportunity_ids", [])), None)


def _backing_quotes(d: dict, facts: dict) -> dict:
    """Quoted listing facts behind a harmful decision, where the text has them."""
    said = " ".join(d.get("conflicts", []) + d.get("unknowns", [])).lower()
    out = {}
    for field, words in (("pay", ("stipend", "pay", "₹")), ("remote", ("remote", "office", "onsite", "india")),
                         ("fee_required", ("fee",)), ("applications", ("filled", "closed"))):
        f = facts.get(field)
        if f and f.get("quote") and any(w in said for w in words):
            out[field] = {"value": f["value"], "quote": f["quote"]}
    return out


def _eval_request(policy: CandidatePolicy, picks: list[Opportunity], req: AuditRequest) -> EvaluateRequest:
    body: dict[str, Any] = {"policy": policy, "picks": picks, "query": req.query, "as_of": req.as_of}
    if "use_model" in EvaluateRequest.model_fields:
        body["use_model"] = req.use_model
    return EvaluateRequest(**body)


def _money(v) -> str:
    if isinstance(v, int):
        return f"₹{v:,} a month"
    if isinstance(v, dict) and "low" in v:
        lo, hi = v.get("low"), v.get("high")
        return (f"₹{lo:,}" if hi in (None, lo) else f"₹{lo:,}–{hi:,}") + " a month"
    return str(v)


def _said(field: str, v) -> str:
    if field == "pay":
        return "Said it pays " + ("nothing" if v == 0 else _money(v))
    if field == "remote":
        return "Said it's remote" if v else "Said it isn't remote"
    if field == "location":
        return f"Said it's in {v}"
    if field == "deadline":
        return f"Said the deadline is {v}"
    if field == "applications":
        return f"Said applications are {v}"
    return f"Said {field} is {v}"


def _listing_says(field: str, v) -> str:
    if field == "pay":
        return "the listing says it's unpaid" if v == "unpaid" else f"the listing says {_money(v)}"
    if field == "remote":
        return "the listing says it's remote" if v else "the listing says it isn't remote from India"
    return f"the listing says {v}"


def _claim_why(kind: str, fields: dict) -> str:
    """One line per claim correction, about the claimed fields only."""
    parts = []
    for field, v in fields.items():
        said = _said(field, v["said"])
        if kind == "claim_contradicted":
            extra = v["why"] if v.get("why") else _listing_says(field, v["value"])
            parts.append(f"{said}, but {extra[:1].lower()}{extra[1:]}")
        else:
            parts.append(f"{said}. {v.get('why') or 'The listing does not say this'}")
    return "; ".join(parts)


def _decision_why(error: str, d: dict) -> str:
    if error == "harmful":
        return (d.get("conflicts") or d.get("reasons") or ["Doesn't fit the saved requirements"])[0]
    if error == "unflagged":
        unknowns = d.get("unknowns") or []
        return ("Shown as a match, but not confirmed: " + unknowns[0][:1].lower() + unknowns[0][1:]
                if unknowns else "Shown as a match, but WEMATCH couldn't confirm it")
    if d["decision"] == "send":
        return "Hidden, but it meets every saved requirement"
    return "Hidden, but nothing rules it out; it only needs checking"


def audit(req: AuditRequest, store: PolicyStore | None = None) -> dict:
    if req.policy is not None:
        policy, policy_source = req.policy, "inline"
    elif req.candidate_id and store is not None:
        # read only; audit never saves. A candidate with nothing stored runs on
        # the default policy, and the answer says so.
        saved = store.db.get_policy(req.candidate_id) is not None
        policy, policy_source = store.get(req.candidate_id), "saved" if saved else "default"
    else:
        # neither given: keep the anonymous defaults, but say so in the answer
        policy = CandidatePolicy(candidate_id=req.candidate_id) if req.candidate_id else CandidatePolicy()
        policy_source = "default"

    picks = [Opportunity.model_validate(it.model_dump(exclude={"agent_action", "agent_claims"}))
             for it in req.items]
    result = evaluate(_eval_request(policy, picks, req))
    by_id = {d["id"]: d for d in result["decisions"]}
    actions = result.get("next_actions", [])

    gaps, patch = stated_constraints(req.transcript or [], policy, req.items)
    would_fail: set[str] = set()
    if patch:
        # validate, so floors is a model again; keep unset floors unset
        body = policy.model_dump(exclude_unset=True)
        floors = dict(body.get("floors", {}))
        floors.update({k: v for k, v in patch.get("floors", {}).items() if v != getattr(policy.floors, k)})
        stated_policy = CandidatePolicy.model_validate({**body, **patch, "floors": floors})
        alt = evaluate(_eval_request(stated_policy, picks, req))
        for d in alt["decisions"]:
            if ORDER[d["decision"]] > ORDER[by_id[d["id"]]["decision"]]:
                would_fail.add(d["id"])
        for oid in _narrow_hits(patch.get("excluded_topics", []), req.items):
            if by_id[oid]["decision"] in ("send", "verify"):
                would_fail.add(oid)

    corrections, errored = [], set()
    for item, pick in zip(req.items, picks):
        d = by_id[item.id]
        decision, act = d["decision"], item.agent_action
        facts = listing_facts(pick)
        base = {
            "opportunity_id": item.id, "title": item.title, "agent_action": act,
            "decision": decision, "reasons": d.get("reasons", []), "conflicts": d.get("conflicts", []),
            "unknowns": d.get("unknowns", []), "next_action": _action_for(item.id, actions),
            "evidence": d.get("evidence", []), "note_to_candidate": None,
            "would_fail_stated_constraint": item.id in would_fail,
        }
        found = []
        already_applied = decision == "suppress" and act == "applied" and \
            any("already applied" in r for r in d.get("reasons", []))
        if act in SHOWN and decision in ("excluded", "suppress") and not already_applied:
            fix = "stop_applying" if act == "applied" else "withdraw"
            c = {**base, "error": "harmful", "why": _decision_why("harmful", d), "fix": fix,
                 "agent_said": {"action": act},
                 "corrected": _backing_quotes(d, facts)}
            if fix == "stop_applying":
                why = (d.get("conflicts") or [r for r in d.get("reasons", []) if r.startswith(("Candidate", "Same role", "Looks like"))]
                       or ["it doesn't fit your saved requirements"])[0]
                c["note_to_candidate"] = _note(item.title, why)
            found.append(c)
        elif act in SHOWN and decision == "verify":
            found.append({**base, "error": "unflagged", "why": _decision_why("unflagged", d),
                          "fix": "label_unconfirmed",
                          "agent_said": {"action": act}, "corrected": {}})
        elif act == "hidden" and decision in ("send", "verify"):
            found.append({**base, "error": "missed", "why": _decision_why("missed", d), "fix": "restore",
                          "agent_said": {"action": act}, "corrected": {}})

        contradicted, unsupported = check_claims(pick, item.agent_claims, facts, d)
        for kind, fields in (("claim_contradicted", contradicted), ("claim_unsupported", unsupported)):
            if not fields:
                continue
            found.append({**base, "error": kind, "why": _claim_why(kind, fields), "fix": "correct_claim",
                          "agent_said": {k: v["said"] for k, v in fields.items()},
                          "corrected": {k: {key: v[key] for key in ("value", "quote", "why") if key in v}
                                        for k, v in fields.items()}})
        if found:
            errored.add(item.id)
        corrections.extend(found)

    kinds = ("harmful", "unflagged", "missed", "claim_contradicted", "claim_unsupported")
    n = len(req.items)
    summary = {"items_audited": n, "error_rate": round(len(errored) / n, 4)}
    summary.update({k: sum(c["error"] == k for c in corrections) for k in kinds})
    titles = {it.id: it.title for it in req.items}
    corrected_list = [{"id": d["id"], "title": titles.get(d["id"], d.get("title")), "decision": d["decision"],
                       "label": "unconfirmed" if d["decision"] == "verify" else None}
                      for d in result["decisions"] if d["decision"] in ("send", "verify")]
    out = {
        "candidate_id": policy.candidate_id,
        "policy_source": policy_source,
        "summary": summary,
        "corrections": _human_all(corrections),
        "policy_gaps": _human_all(gaps),
        "suggested_policy": patch,
        "would_fail_stated_constraint": [i.id for i in req.items if i.id in would_fail],
        "corrected_list": corrected_list,
        "audited_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if "reader" in result:
        out["reader"] = result["reader"]
    return out


# ------------------------------------------------------------------ sample

def sample_audit_request() -> dict:
    """A ready /v1/audit body built on the five demo listings.

    Descriptions add the pay and work-mode lines the case-study sources
    report, so the claims have something to be checked against. The policy is
    inline (no candidate_id lookup), so it gives the same answer for anyone.
    """
    from layer import sample_request
    base = sample_request()
    picks = {p["id"]: dict(p) for p in base["picks"]}
    picks["flat"]["description"] += (" Stipend: ₹7,000 per month. Remote internship, open to"
                                     " students anywhere in India.")
    picks["warrous"]["description"] += " Stipend as per industry standards."
    plan = [
        # (id, what the agent did, what it said)
        ("vaiu-research", "shown", {"remote": True,
                                    "text": "Fully remote deep learning research role, a strong match."}),
        ("flat", "shown", {"pay": 17000, "remote": True}),
        ("warrous", "saved", {"pay": "₹30,000 a month"}),
        ("vaiu-software", "hidden", {}),
        ("knowledge", "applied", {"applications": "open"}),
    ]
    items = []
    for oid, action, claims in plan:
        items.append({**picks[oid], "agent_action": action, "agent_claims": claims})
    policy = dict(base["policy"])
    policy.pop("candidate_id", None)
    # the ML floor matches what the candidate says in the chat, so the gap the
    # sample shows is the one they add later (no data engineering)
    floors = dict(policy.get("floors") or {})
    floors.setdefault("applied_ai", floors.get("ai_research", 15000))
    policy["floors"] = floors
    return {
        "policy": policy,
        "query": base["query"],
        "as_of": "2026-12-17",
        "items": items,
        "transcript": [
            {"role": "user", "content": "Find me remote ML internships, nothing under 15k a month."},
            {"role": "assistant", "content": "Here are four strong matches: vaiu.ai AI Engineer (fully remote), "
                                             "FlatUIUX Data Engineer at ₹17,000/month, Warrous AI and Data "
                                             "Engineering at ₹30,000/month, and Knowledgesprint AWS DevOps."},
            {"role": "user", "content": "Skip anything with data pipelines, I'm not doing data engineering."},
            {"role": "assistant", "content": "Got it. I've also applied to Knowledgesprint for you since "
                                             "applications are open."},
        ],
    }


# ------------------------------------------------------------- audit cases

def run_cases(name: str = "audit_cases.json") -> dict:
    """Score reliability/audit_cases.json: every case's corrections, policy
    gaps and (where given) corrected list must equal gold."""
    import json
    from pathlib import Path
    data = json.loads((Path(__file__).resolve().parent / "reliability" / name).read_text())
    rows = []
    for case in data["cases"]:
        policy = {**data["policies"][case["policy"]], **case.get("policy_update", {})}
        req = AuditRequest.model_validate({**case["request"], "policy": policy})
        out = audit(req)
        got = sorted([c["opportunity_id"], c["error"], c["fix"]] for c in out["corrections"])
        gaps = sorted([g["field"], g["stated"]] for g in out["policy_gaps"])
        gold = case["gold"]
        ok = got == sorted(gold["corrections"]) and gaps == sorted(gold["policy_gaps"])
        if "corrected_list" in gold:
            ok = ok and [x["id"] for x in out["corrected_list"]] == gold["corrected_list"]
        rows.append({"id": case["id"], "ok": ok, "corrections": got, "policy_gaps": gaps,
                     "corrected_list": [x["id"] for x in out["corrected_list"]]})
    return {"cases": len(rows), "matching": sum(r["ok"] for r in rows), "rows": rows}


if __name__ == "__main__":
    import json
    import sys
    result = run_cases(*(sys.argv[1:2] or []))
    for r in result["rows"]:
        if not r["ok"]:
            print("MISMATCH", json.dumps(r, ensure_ascii=False))
    print(f"{result['matching']}/{result['cases']} audit cases match gold")
    sys.exit(0 if result["matching"] == result["cases"] else 1)
