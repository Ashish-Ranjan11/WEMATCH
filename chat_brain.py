"""Message parsing, session profile and ranking for the site chat.

Pulls pay, remote, skills, interests and exclusions out of each message,
merges them into the session, and ranks the demo listings against it.
No model involved.
"""
import re

from matcher import cosine

# ---------------------------------------------------------------- taxonomy

TOPICS = {
    "ml": ("ml", "machine learning", "deep learning", "model training",
           "pytorch", "tensorflow", "inference", "quantization", "neural",
           "computer vision", "nlp", "llm", "llms", "genai", "gen ai",
           "model evaluation", "ai engineer", "ai/ml", "ai"),
    "research": ("research", "researcher", "research intern"),
    "data": ("data", "etl", "sql", "pipeline", "pipelines", "database",
             "analytics", "data engineer", "data engineering"),
    "agents": ("agent", "agents", "voice-agent", "voice agent", "agentic"),
    "web": ("web", "frontend", "front-end", "react", "mern", "full stack",
            "fullstack", "full-stack", "javascript", "node", "nextjs"),
    "backend": ("backend", "back-end", "api", "apis", "server",
                "fastapi", "django", "flask"),
    "devops": ("devops", "dev ops", "aws", "cloud", "infrastructure",
               "infra", "ec2", "kubernetes", "k8s", "sre", "iam", "vpc",
               "site reliability", "terraform", "on-call", "eks", "jenkins", "prometheus",
               "ci/cd", "helm"),
}

TOPIC_LABELS = {
    "ml": "ML / AI", "research": "research", "data": "data engineering",
    "agents": "AI agents", "web": "web development", "backend": "backend",
    "devops": "DevOps / cloud",
}

# Chat-only interests that cover more than one topic. They stay out of
# TOPICS so the engine's topic tagging (and every benchmark) is untouched.
BLENDS = {
    "data_science": (("data science", "data scientist", "data sci"), ("data", "ml")),
}
LABELS = {**TOPIC_LABELS, "data_science": "data science"}


def label(t):
    return LABELS.get(t, t)


def expand(interests):
    """Interest keys as engine topics: data_science counts as data and ML."""
    out = set()
    for t in interests:
        out |= set(BLENDS[t][1]) if t in BLENDS else {t}
    return out


SKILLS = {
    "python": "ml", "pytorch": "ml", "tensorflow": "ml", "keras": "ml",
    "scikit-learn": "ml", "sklearn": "ml", "numpy": "ml", "pandas": "data",
    "sql": "data", "postgres": "data", "mysql": "data", "mongodb": "web",
    "react": "web", "node": "web", "javascript": "web",
    "typescript": "web", "next.js": "web", "java": "backend",
    "c++": "backend", "go": "backend", "fastapi": "backend",
    "django": "backend", "flask": "backend", "aws": "devops",
    "docker": "devops", "kubernetes": "devops", "linux": "devops",
    "langchain": "agents",
}
SKILL_LABELS = {"pytorch": "PyTorch", "tensorflow": "TensorFlow",
                "sql": "SQL", "aws": "AWS", "c++": "C++",
                "fastapi": "FastAPI", "javascript": "JavaScript",
                "typescript": "TypeScript", "mongodb": "MongoDB",
                "next.js": "Next.js", "scikit-learn": "scikit-learn",
                "langchain": "LangChain"}

# Reviewed corpus aliases. Employer names map to every role at that employer.
EMPLOYERS = {
    "vaiu": ["vaiu-research", "vaiu-software"],
    "flatuiux": ["flat"], "flat ui": ["flat"], "flat": ["flat"],
    "warrous": ["warrous"],
    "knowledgesprint": ["knowledge"], "knowledge sprint": ["knowledge"],
}
ROLE_WORDS = {
    "ai engineer": "vaiu-research", "software engineer": "vaiu-software",
    "data engineer": "flat", "devops": "knowledge",
    "ai and data": "warrous",
}
ORDINALS = {"first": 0, "1st": 0, "top": 0, "#1": 0, "second": 1,
            "2nd": 1, "#2": 1, "third": 2, "3rd": 2, "#3": 2,
            "last": -1}

NEGATORS = (r"no|not|without|avoid|skip|exclude|excluding|except|hide|"
            r"remove|drop|hate|don'?t want|do not want|dont want|"
            r"not interested in|nothing in|anything but|no more")


def _has(text, phrase):
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase) +
                     r"(?![a-z0-9])", text) is not None


def topics_in(text):
    text = text.lower()
    return [t for t, words in TOPICS.items() if any(_has(text, w) for w in words)]


def job_topics(row):
    # "no demonstrated ML-specific duties" shouldn't count as ML
    duties = re.sub(r"\bno\b[^;.]*", " ", row.get("duties", "").lower())
    company, sep, role = row["title"].partition(" — ")
    role = (role if sep else row["title"]).lower()  # skip company name, "vaiu.ai" matched "ai"
    text = duties + " " + role
    found = set(topics_in(text))
    if row.get("track") == "ai_research":
        found |= {"ml", "research"}
    if row.get("track") == "applied_ai":
        found.add("ml")
    return found


# ------------------------------------------------------------------ parsing

MONEY = re.compile(
    r"(?:₹|rs\.?|inr)?\s*(\d+(?:[.,]\d+)*)\s*(k\b|thousand|lakh|lac|l\b)?",
    re.I)


def parse_amounts(text):
    out = []
    for m in MONEY.finditer(text):
        raw, unit = m.group(1).replace(",", ""), (m.group(2) or "").lower()
        try:
            value = float(raw)
        except ValueError:
            continue
        if unit in ("k", "thousand"):
            value *= 1000
        elif unit in ("lakh", "lac", "l"):
            value *= 100000
        has_currency = bool(re.match(r"\s*(₹|rs|inr)", m.group(0), re.I))
        if value >= 1000 or (unit and value) or (has_currency and value >= 100):
            out.append(int(min(value, 1000000)))
    return out


def track_of(text):
    text = text.lower()
    r = any(_has(text, w) for w in ("research", "ml", "ai", "machine learning",
                                    "deep learning"))
    e = any(_has(text, w) for w in ("engineering", "swe", "software",
                                    "developer", "dev"))
    if "research" in text and not e:
        return "research"
    if e and not r:
        return "engineering"
    if "research" in text and e:
        return "all"
    return "all"


def resolve_refs(text, last_shown):
    text = text.lower()
    ids = []
    for word, idx in ORDINALS.items():
        if _has(text, word) and last_shown:
            if -len(last_shown) <= idx < len(last_shown):
                ids.append(last_shown[idx])
    for role, rid in ROLE_WORDS.items():
        if _has(text, role):
            ids.append(rid)
    if not ids:
        for name, rids in EMPLOYERS.items():
            if _has(text, name):
                ids.extend(rids)
                break
    if not ids and last_shown and re.search(
            r"\b(that one|this one|that role|this role|it|that)\b", text):
        ids.append(last_shown[0])
    seen = []
    for i in ids:
        if i not in seen:
            seen.append(i)
    return seen


def parse_turn(message, state):
    q = " " + message.lower().strip() + " "
    d = {"floors": {}, "remote": None, "skills": [], "interests": [],
         "exclude_topics": [], "include_topics": [], "refs": [],
         "hide_refs": [], "act": None}

    if re.fullmatch(r"\s*(hi|hello|hey|yo|hii+|namaste|sup)[!. ]*\s*", q):
        d["act"] = "greet"
        return d
    if re.search(r"\b(thanks|thank you|thx|ty)\b", q) and len(q) < 30:
        d["act"] = "thanks"
        return d
    if re.search(r"\b(start over|reset|clear (my )?(preferences|everything))\b", q):
        d["act"] = "reset"
        return d
    if re.search(r"\b(show (me )?(everything|all( of them| roles| jobs)?)|"
                 r"clear (the )?filters|everything again|all roles)\b", q):
        d["act"] = "all"
        return d
    if re.search(r"\b(help|what can you do|how do(es)? (this|you) work)\b", q) \
            and len(q) < 60:
        d["act"] = "help"
        return d

    # Topic exclusions and re-inclusions.
    for m in re.finditer(r"\b(?:" + NEGATORS + r")\s+(?:any\s+|the\s+|more\s+)?"
                         r"([a-z0-9+#./\- ]{2,40})", q):
        phrase = m.group(1)
        if re.match(r"(experience|idea|clue|sure|problem|issue|worries|"
                    r"preference|limit|need)", phrase.strip()):
            continue
        found = topics_in(phrase.split(" and ")[0][:24])
        if found:
            d["exclude_topics"].extend(found[:1])
        else:
            refs = resolve_refs(phrase, state.last_shown)
            if refs and not re.search(r"\b(remote|pay|stipend)\b", phrase):
                d["hide_refs"].extend(refs)
    for m in re.finditer(r"([a-z/ ]{2,30}?)\s+(?:is|are)\s+(?:fine|ok|okay|good)"
                         r"|(?:include|show|bring back|allow)\s+([a-z/ ]{2,30})", q):
        found = topics_in(m.group(1) or m.group(2) or "")
        d["include_topics"].extend(t for t in found if t in state.excluded_topics)

    negated = set(d["exclude_topics"])
    topical = re.sub(r"\b(?:" + NEGATORS + r")\s+\S+(\s+\S+)?", " ", q)
    for key, (phrases, _) in BLENDS.items():
        for phrase in phrases:
            if _has(topical, phrase):
                # "data science" is its own interest, not data engineering
                if key not in d["interests"]:
                    d["interests"].append(key)
                topical = re.sub(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", " ", topical)
    topical = re.sub(r"\b(for|on) (research|engineering)\b|"
                     r"\b(research|engineering) (stipend|floor|minimum)\b",
                     " ", topical)
    for t in topics_in(topical):
        if t not in negated:
            d["interests"].append(t)

    for skill in SKILLS:
        if _has(q, skill) and skill not in ("go",):
            d["skills"].append(skill)
    if re.search(r"\b(know|using|use|skills?|experience (in|with)|familiar with)"
                 r"\b[^.]*\bgo\b", q):
        d["skills"].append("go")

    if re.search(r"\b(remote|wfh|work from home|from home)\b", q):
        d["remote"] = not re.search(
            r"\b(not remote|don'?t need remote|remote or onsite|"
            r"onsite (is )?(fine|ok)|hybrid (is )?(fine|ok))\b", q)
    elif re.search(r"\b(onsite|on-site|in office|in-office|relocate)\b"
                   r"[^.]*\b(fine|ok|okay|good)\b", q):
        d["remote"] = False

    money_context = re.search(
        r"(stipend|salary|pay|paying|minimum|min\b|floor|at least|atleast|"
        r"\bk\b|\d\s*k\b|₹|rs\b|inr|per month|/month|a month|lakh)", q)
    amounts = parse_amounts(q) if money_context else []
    if amounts and not re.search(r"\b(what if|reduce|relax|lower|suppose|"
                                 r"hypothetical)\b", q):
        amount = amounts[0]
        track = track_of(q) if re.search(
            r"\b(for|on) (research|engineering|swe|software)|"
            r"(research|engineering) (stipend|floor|minimum|roles?)", q) else "all"
        if track in ("research", "all"):
            d["floors"]["research"] = amount
        if track in ("engineering", "all"):
            d["floors"]["engineering"] = amount

    d["refs"] = resolve_refs(q, state.last_shown)
    if d["refs"] and re.search(
            r"\b(why|tell me (more )?about|more about|details?|what about|"
            r"explain|elaborate|open)\b", q):
        d["act"] = "detail"
    return d


def merge(state, delta):
    """Apply a parsed turn to the session. Returns short notes for the reply."""
    notes = []
    for track, amount in delta["floors"].items():
        attr = f"{track}_floor"
        if getattr(state, attr) != amount:
            setattr(state, attr, amount)
    if delta["floors"]:
        values = set(delta["floors"].values())
        if len(delta["floors"]) == 2 and len(values) == 1:
            notes.append(f"₹{values.pop():,}+/month")
        else:
            for track, amount in delta["floors"].items():
                notes.append(f"₹{amount:,}+/month for {track}")
    if delta["remote"] is not None and delta["remote"] != state.remote_only:
        state.remote_only = delta["remote"]
        notes.append("remote only" if delta["remote"] else "onsite is fine")
    new_interests = [t for t in delta["interests"] if t not in state.interests]
    if new_interests:
        state.interests = (state.interests + new_interests)[-6:]
        notes.append(" + ".join(label(t) for t in new_interests))
    new_skills = [s for s in delta["skills"] if s not in state.skills]
    if new_skills:
        state.skills = (state.skills + new_skills)[-12:]
        notes.append("skills: " + ", ".join(
            SKILL_LABELS.get(s, s.capitalize()) for s in new_skills))
    for t in delta["exclude_topics"]:
        if t not in state.excluded_topics:
            state.excluded_topics.append(t)
            state.interests = [i for i in state.interests if i != t]
            notes.append(f"no {label(t)}")
    for t in delta["include_topics"]:
        if t in state.excluded_topics:
            state.excluded_topics.remove(t)
            notes.append(f"{TOPIC_LABELS[t]} allowed again")
    for rid in delta["hide_refs"]:
        if rid not in state.excluded_ids:
            state.excluded_ids.append(rid)
    return notes


def profile_chips(state):
    chips = []
    if state.interests:
        chips.append(" · ".join(label(t) for t in state.interests))
    if state.remote_only:
        chips.append("Remote only")
    if state.research_floor == state.engineering_floor:
        chips.append(f"₹{state.research_floor:,}+/month")
    else:
        chips.append(f"Research and AI ₹{state.research_floor:,}+ · "
                     f"Engineering ₹{state.engineering_floor:,}+")
    if state.skills:
        chips.append(", ".join(SKILL_LABELS.get(s, s.capitalize())
                               for s in state.skills))
    for t in state.excluded_topics:
        chips.append(f"No {TOPIC_LABELS[t]}")
    if state.excluded_ids:
        chips.append(f"{len(state.excluded_ids)} hidden")
    return chips


# ---------------------------------------------------------------- ranking

def short(row):
    employer = row["title"].split(" — ")[0]
    siblings = [ids for ids in EMPLOYERS.values() if row["id"] in ids]
    return row["title"] if siblings and len(siblings[0]) > 1 else employer


def apply_profile(row, state):
    """Remote preference is session-only, so apply it on top of the engine result."""
    row = dict(row)
    row["unknowns"] = list(row.get("unknowns", []))
    row["conflicts"] = list(row.get("conflicts", []))
    if state.remote_only:
        if row.get("remote") is False:
            row["conflicts"].append("Not remote: needs an office")
            row["decision"] = "excluded"
        elif row.get("remote") is None:
            hint = "Doesn't say if remote work from India is allowed"
            row["unknowns"] = [hint] + [u for u in row["unknowns"]
                                        if "remote" not in u.lower()]
            if row["decision"] == "send":
                row["decision"] = "verify"
    for key in ("conflicts", "unknowns", "reasons"):
        row[key] = plain(row.get(key, []), row, state)
    return row


def fit(row, state, query=""):
    jt = job_topics(row)
    matched_topics = [t for t in state.interests if expand([t]) & jt]
    duties = re.sub(r"\bno\b[^;.]*", " ", row.get("duties", "").lower())
    matched_skills = [s for s in state.skills
                      if SKILLS.get(s) not in state.excluded_topics
                      and (_has(duties, s) or SKILLS.get(s) in jt)]
    # later interests count a bit more
    score = sum(1.0 + 0.3 * state.interests.index(t) for t in matched_topics)
    score += 0.35 * len(matched_skills)
    if query:
        score += 0.3 * cosine(query, duties)
    if state.interests and not matched_topics:
        score = min(score, 0.04)  # skills alone shouldn't make an off-topic role relevant
    reasons = []
    if matched_topics:
        reasons.append("Matches " + ", ".join(label(t) for t in matched_topics))
    if matched_skills:
        reasons.append("Uses " + ", ".join(SKILL_LABELS.get(s, s.capitalize())
                                           for s in matched_skills))
    return score, reasons


ORDER = {"send": 0, "verify": 1, "excluded": 2, "suppress": 3}


def rank(rows, state, query=""):
    shown, hidden = [], []
    for row in rows:
        row = apply_profile(row, state)
        jt = job_topics(row)
        blocked = [t for t in state.excluded_topics if t in jt]
        if row["id"] in state.excluded_ids:
            hidden.append((row, "you hid it"))
            continue
        if blocked and not (expand(state.interests) & (jt - set(blocked))):
            hidden.append((row, f"you ruled out {TOPIC_LABELS[blocked[0]]}"))
            continue
        score, reasons = fit(row, state, query)
        row["fit"] = reasons
        row["_score"] = score
        shown.append(row)
    shown.sort(key=lambda r: (-r["_score"], ORDER.get(r["decision"], 9), r["id"]))
    return shown, hidden


def blocked(rows, state):
    """Every listing the session's rules keep out, in listing order, with one
    reason each. The first search reply and "why was X blocked?" both read
    this, so they always count and name the same listings.

    A listing hidden by a ruled-out topic or by "not interested" comes back
    as excluded, with that reason first, so its card says blocked too."""
    out = []
    for row in rows:
        row = apply_profile(row, state)
        jt = job_topics(row)
        ruled_out = [t for t in state.excluded_topics if t in jt]
        why = ""
        if row["id"] in state.excluded_ids:
            why = "you hid it"
        elif ruled_out and not (expand(state.interests) & (jt - set(ruled_out))):
            why = f"you ruled out {TOPIC_LABELS[ruled_out[0]]}"
        if why:
            row["decision"] = "excluded"
            row["conflicts"] = [why[:1].upper() + why[1:]] + row["conflicts"]
        elif row["decision"] == "excluded":
            first = row["conflicts"][0] if row["conflicts"] else "it fails one of your requirements"
            why = first[:1].lower() + first[1:]
        else:
            continue
        out.append((row, why))
    return out


# The engine's labels in the words the home page demo uses, so the chat and
# the demo say the same thing about the same outcome.
def floor_of(row, state):
    # the chat has one floor for AI roles (research and applied) and one for
    # engineering, the same split case_study.policies uses
    research = row.get("track") in ("ai_research", "applied_ai")
    return state.research_floor if research else state.engineering_floor


def plain(items, row, state):
    pay = row.get("pay")
    stated = ""
    if pay:
        stated = f"₹{pay[0]:,}" if pay[0] == pay[1] else f"₹{pay[0]:,}–{pay[1]:,}"
    floor = floor_of(row, state)
    out = []
    for x in items:
        if x == "India remote not allowed":
            x = "Not remote: needs an office"
        elif x == "India remote permission unknown":
            x = "Doesn't say if remote work from India is allowed"
        elif x == "Monthly pay not quantified":
            x = "No clear monthly stipend in the posting"
        elif x == "Entire stated range below role floor" and stated:
            x = f"Pays {stated} a month, below the ₹{floor:,} minimum"
        elif x.startswith("Range crosses role floor") and stated:
            x = f"Pays {stated} a month; only part of that range meets ₹{floor:,}"
        elif x == "Entire stated range meets role floor" and stated:
            x = f"Pays {stated} a month, at or above the ₹{floor:,} minimum"
        elif x == "Current application acceptance unconfirmed":
            x = "Not seen on the company's own job board recently"
        elif x.startswith("Role-specific floor not configured"):
            x = "No minimum stipend set for this kind of role"
        if x not in out:
            out.append(x)
    return out


# Same outcome names as the home page demo
OUTCOME = {"send": "pass", "verify": "check first", "excluded": "blocked",
           "suppress": "blocked"}


def decision_phrase(row):
    if row["decision"] == "send":
        return "it passes every check you've set"
    if row["decision"] == "excluded":
        c = row["conflicts"][0] if row["conflicts"] else "it fails one of your requirements"
        return "it's blocked: " + c[0].lower() + c[1:]
    unknowns = [u[0].lower() + u[1:] for u in row["unknowns"][:2]]
    return "it needs a check first: " + " and ".join(unknowns)


def card(row, salary_text, state=None):
    if state is not None:
        row = dict(row)
        for key in ("conflicts", "unknowns", "reasons"):
            row[key] = plain(row.get(key, []), row, state)
    return {
        "id": row["id"], "title": row["title"], "salary": salary_text(row),
        "decision": row["decision"], "outcome": OUTCOME.get(row["decision"], row["decision"]),
        "duties": row.get("duties", ""),
        "fit": row.get("fit", []), "reasons": row.get("reasons", []),
        "conflicts": row.get("conflicts", []),
        "unknowns": row.get("unknowns", []), "sources": row.get("refs", []),
        "note": row.get("note", ""),
    }
