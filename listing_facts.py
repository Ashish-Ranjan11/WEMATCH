"""Pull decision facts out of a real listing, keeping the sentence each came from.

Structured ATS fields win over text. Anything not clearly stated stays None.
Pay is normalised to INR per month only when the period is explicit; a bare
number with no period is kept as-is and marked unclear rather than guessed.
"""
import re

# Rough rates for comparing foreign stipends with INR floors. Good enough to
# tell ₹55k from ₹15k; not good enough to quote back to a candidate.
FX_TO_INR = {"EUR": 92, "USD": 86, "GBP": 108, "SGD": 64, "AED": 23}
FX = re.compile(r"(€|eur\b|\$|usd\b|£|gbp\b|sgd\b|aed\b)\s*(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(k\b)?", re.I)
FX_SYMBOL = {"€": "EUR", "$": "USD", "£": "GBP"}

INTERN = re.compile(r"\b(intern|interns|internship|trainee)\b", re.I)
SENIOR = re.compile(r"\b(senior|sr\.?|staff|principal|lead|head|director|manager|vp)\b", re.I)


def sentences(text):
    text = re.sub(r"\b(Rs|rs|RS|Sr|sr|No|no)\.\s*", r"\1 ", text or "")  # "Rs. 20,000" is one sentence
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip(" -•\t") for p in parts if len(p.strip()) > 2]


# ----------------------------------------------------------------------- pay

NUM = r"(\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?)\s*(lakhs|lakh|lacs|lac|lpa|k|l)?\b"
MONEY = re.compile(r"(?:₹|rs\.?|inr)\s*" + NUM + r"(?:\s*(?:-|–|to)\s*(?:₹|rs\.?|inr)?\s*" + NUM + r")?", re.I)
MONTH = re.compile(r"(per\s*month|/\s*month|/\s*mo\b|/\s*m\b|a month|monthly|p\.?\s?m\.?\b|pm\b)", re.I)
YEAR = re.compile(r"(per\s*annum|/\s*year|/\s*yr|a year|annually|yearly|p\.?\s?a\.?\b|\blpa\b|ctc)", re.I)
INCENTIVE_ONLY = re.compile(r"(no fixed (?:component|stipend|pay)|incentives? only|commission[- ]only|only incentives|purely performance)", re.I)
UNPAID = re.compile(r"\b(unpaid|no stipend|without stipend|non-paid|voluntary internship)\b", re.I)
PAY_WORDS = re.compile(r"\b(stipend|salary|compensation|pay|ctc|remuneration)\b", re.I)
BARE = re.compile(r"(?<![\w.])" + NUM + r"(?:\s*(?:-|–|to)\s*" + NUM + r")?", re.I)


WORD_NUM = {"five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12,
            "fifteen": 15, "eighteen": 18, "twenty": 20, "twenty-five": 25, "twenty five": 25,
            "thirty": 30, "thirty-five": 35, "forty": 40, "fifty": 50}
WORDS_PAY = re.compile(r"\b(" + "|".join(sorted(WORD_NUM, key=len, reverse=True)) + r")\s+thousand\b", re.I)
WEEK = re.compile(r"(per\s*week|/\s*week|a week|weekly)", re.I)
DAY = re.compile(r"(per\s*day|/\s*day|a day|daily)", re.I)
PIECE = re.compile(r"\bper\s+(?:\d+\s+)?(?:task|sku|skus|entry|entries|article|record|lead|item|page)s?\b", re.I)
NO_CASH = re.compile(r"\bno (?:cash )?stipend\b|\bcertificate (?:only|and recommendation letter)\b|\binstead of (?:a )?stipend\b", re.I)


def _amount(num, unit):
    v = float(num.replace(",", ""))
    unit = (unit or "").lower()
    if unit == "k":
        v *= 1000
    elif unit in ("l", "lakh", "lakhs", "lac", "lacs", "lpa"):
        v *= 100000
    return v


def pay_from_text(text, title=""):
    title_words = [w for w in re.findall(r"[a-z]{4,}", title.lower()) if w not in ("intern", "internship")]
    for s in sentences(text):
        if re.search(r"first month|month 1|evaluation period|training period", s, re.I) \
                and re.search(r"no stipend|unpaid", s, re.I) and MONEY.search(s):
            return {"source": s, "unclear": "part of the internship is unpaid"}
        if UNPAID.search(s) or NO_CASH.search(s):
            return {"unpaid": True, "source": s}
        if PIECE.search(s) and (MONEY.search(s) or PAY_WORDS.search(s)):
            return {"unpaid": True, "incentive_only": True, "source": s, "note": "piece-rate, nothing guaranteed"}
        w = WORDS_PAY.search(s)
        if w and PAY_WORDS.search(s):
            amount = WORD_NUM[w.group(1).lower()] * 1000
            if MONTH.search(s):
                return {"low": amount, "high": amount, "currency": "INR", "period": "month", "source": s}
        if INCENTIVE_ONLY.search(s) or (re.search(r"performance[- ]based", s, re.I)
                                        and not re.search(r"fixed", s, re.I) and PAY_WORDS.search(s)):
            return {"unpaid": True, "incentive_only": True, "source": s}
        fx = FX.search(s)
        if fx and not MONEY.search(s):
            code = FX_SYMBOL.get(fx.group(1), fx.group(1).upper())
            amount = float(fx.group(2).replace(",", "")) * (1000 if fx.group(3) else 1)
            if re.search(r"/\s*h(ou)?r|per hour|an hour|hourly", s, re.I):
                return {"source": s, "currency": code, "unclear": "hourly pay"}
            if MONTH.search(s) or YEAR.search(s):
                monthly = amount / 12 if (YEAR.search(s) and not MONTH.search(s)) else amount
                inr = int(round(monthly * FX_TO_INR.get(code, 0)))
                if inr:
                    return {"low": inr, "high": inr, "currency": "INR", "period": "month", "source": s,
                            "converted_from": code}
            return {"source": s, "currency": code, "unclear": "foreign pay, period not stated"}
        if re.search(r"\ballowance|reimburse", s, re.I) and len(MONEY.findall(s)) > 1:
            return {"source": s, "unclear": "base pay plus an allowance"}
        found = list(MONEY.finditer(s))
        m = found[0] if found else None
        if len(found) > 1 and title_words:
            # "ML track — ₹40,000; Web track — ₹15,000": take the amount labelled with this role
            def near(match):
                before = s[max(0, match.start() - 50):match.start()].lower()
                return sum(w in before for w in title_words)
            best = max(found, key=near)
            if near(best) == 0:
                return {"source": s, "unclear": "several amounts, none tied to this role"}
            m = best
        if not m and PAY_WORDS.search(s):
            # no currency sign: only trust it next to a pay word, with a unit or a real-looking amount
            for cand in BARE.finditer(s):
                if cand.group(2) or cand.group(4) or float(cand.group(1).replace(",", "")) >= 1000:
                    m = cand
                    break
        if not m:
            continue
        if re.search(r"\bcrores?\b|\bcr\b", s[m.end():m.end() + 8], re.I):
            continue  # "₹2,500 crore in invoices" is company size, not pay
        unit = m.group(2) or m.group(4)  # "3-6 LPA": the unit belongs to both
        low = _amount(m.group(1), unit)
        high = _amount(m.group(3), m.group(4) or unit) if m.group(3) else low
        if high < low:
            low, high = high, low
        lpa = "lpa" in (m.group(2) or "").lower() or "lpa" in (m.group(4) or "").lower()
        if WEEK.search(s) and not MONTH.search(s[:m.start()][-15:]):
            low, high = low * 52 / 12, high * 52 / 12
            period = "month"
            return {"low": int(round(low)), "high": int(round(high)), "currency": "INR", "period": "month",
                    "source": s, "stated_period": "week"}
        if DAY.search(s) and not MONTH.search(s):
            return {"source": s, "unclear": "daily pay, days not guaranteed"}
        if MONTH.search(s) and not lpa:
            period = "month"
        elif YEAR.search(s) or lpa:
            period = "year"
        else:
            # A number next to "stipend" with no period: keep it, flag it.
            if not PAY_WORDS.search(s):
                continue
            return {"low": int(low), "high": int(high), "currency": "INR",
                    "period": None, "source": s, "unclear": "period not stated"}
        if period == "year":
            low, high = low / 12, high / 12
        return {"low": int(round(low)), "high": int(round(high)), "currency": "INR",
                "period": "month", "source": s, "stated_period": period}
    return None


def pay_from_hint(hint):
    """Lever salaryRange / Ashby compensation summary."""
    if not hint:
        return None
    if "min" in hint or "max" in hint:
        cur = (hint.get("currency") or "").upper() or None
        interval = (hint.get("interval") or "").lower()
        low, high = hint.get("min"), hint.get("max")
        if low is None and high is None:
            return None
        low = low if low is not None else high
        high = high if high is not None else low
        if "year" in interval or "annual" in interval:
            low, high, period = low / 12, high / 12, "month"
        elif "month" in interval:
            period = "month"
        else:
            return {"low": int(low), "high": int(high), "currency": cur, "period": None,
                    "source": "salaryRange field", "unclear": f"interval {interval or 'missing'}"}
        return {"low": int(round(low)), "high": int(round(high)), "currency": cur,
                "period": period, "source": "salaryRange field"}
    summary = hint.get("summary")
    if summary:
        found = pay_from_text(summary if "₹" in summary or "INR" in summary else "")
        if found:
            found["source"] = "compensation field: " + summary
            return found
        return {"unclear": "non-INR or unparsed compensation", "source": "compensation field: " + summary}
    return None


# ------------------------------------------------------------------ location

FLEX_TEXT = re.compile(r"\b(hybrid optional|remote optional|remote[- ]friendly|come in when (?:they|you) like|office optional)\b", re.I)
REMOTE_TEXT = re.compile(r"\b(fully remote|100% remote|remote[- ]first|work from home|wfh|remote (?:role|position|internship|opportunity)|this (?:role|position) is remote|work from anywhere|distributed team|distributed since|no office at all|works? remotely|remote across|remote within)\b", re.I)
INDIA_ANY = re.compile(r"\b(india|indian|ist|bharat)\b", re.I)
CHOICE = re.compile(r"\bremote\b[^.]{0,60}\bor\b[^.]{0,60}(your choice|either|whichever|choose)|(your choice|either)[^.]{0,60}\bremote", re.I)
NEGATED = re.compile(r"\b(not|no|never|isn'?t)\b[^.]{0,12}$", re.I)
ONSITE_TEXT = re.compile(r"\b(work from (?:our|the) .{0,30}office|in[- ]office|on[- ]?site|from our .{0,25} office|100% from the office|report to (?:our|the) .{0,30}office|\d days a week (?:in|from|at) (?:the |our )?office|office,? \d days a week|\(WFO\))", re.I)
HYBRID_TEXT = re.compile(r"\bhybrid\b", re.I)
WORK_AUTH_ABROAD = re.compile(
    r"(authori[sz]ed to work in|eligible to work (?:in|for)|right to work in|must (?:be )?(?:located|based|reside) in|reside in and)"
    r"[^.;]{0,40}?\b(?:the\s+)?(united states|us|usa|uk|united kingdom|canada|eu|europe|germany|australia)\b"
    r"|(?:cannot|can't|unable to)[^.]{0,60}(?:outside (?:the )?(?:us|united states|uk|eu|canada)|international contractors)"
    r"|\b(?:resident|residing|based) in (?:a country )?(?:within |in )?(?:the )?(?:emea|eu|european union|europe|eea|americas|latam)(?: region)?\b", re.I)
STATES = (r"andhra pradesh|assam|bihar|chhattisgarh|goa|gujarat|haryana|himachal|jharkhand|karnataka|kerala|madhya pradesh|"
          r"maharashtra|manipur|meghalaya|mizoram|nagaland|odisha|punjab|rajasthan|sikkim|tamil nadu|telangana|tripura|"
          r"uttar pradesh|uttarakhand|west bengal|delhi")
STATE_ONLY = re.compile(r"(?:domiciled in|residents? of|only (?:to|for) (?:students |candidates )?(?:from|in|who)|within|across|based in)[^.]{0,60}\b(" + STATES + r")\b(?! office)", re.I)
ABROAD_ONLY = re.compile(r"\bremote\b[^.\n]{0,40}\b(us|usa|united states|uk|canada|europe|eu|emea|americas|latam)\b(?: only| residents| based)?", re.I)
INDIA = re.compile(r"\b(india|bengaluru|bangalore|mumbai|delhi|gurugram|gurgaon|noida|pune|hyderabad|chennai|kolkata|jaipur|ahmedabad|kochi|indore|chandigarh)\b", re.I)


def workplace(item, text):
    wp = item.get("workplace")
    src = "ATS workplace field" if wp else None
    flex = next((s for s in sentences(text) if FLEX_TEXT.search(s)), None)
    if flex:  # "hybrid optional": genuinely unclear, not a no
        return {"workplace": "hybrid", "remote_india": None, "source": flex, "abroad_only": False,
                "in_india": bool(INDIA.search(item.get("location") or "")) or bool(INDIA.search(text[:400]))}
    def stated(rx, s):
        m = rx.search(s)
        return bool(m) and not NEGATED.search(s[:m.start()])
    choice = next((s for s in sentences(text) if CHOICE.search(s)), None)
    if choice and INDIA_ANY.search(choice + " " + (item.get("location") or "")):
        return {"workplace": "remote", "remote_india": True, "source": choice, "abroad_only": False, "in_india": True}
    office = next((s for s in sentences(text) if stated(ONSITE_TEXT, s)), None)
    if wp == "remote" and office:  # a stated office requirement beats a remote tag
        wp, src = "onsite", office
    if not wp:
        for s in sentences(text):
            if stated(HYBRID_TEXT, s):
                wp, src = "hybrid", s
                break
            if stated(ONSITE_TEXT, s):
                wp, src = "onsite", s
                break
            if REMOTE_TEXT.search(s):
                wp, src = "remote", s
                break
    remote_india = None
    loc = item.get("location") or ""
    state = next((s for s in sentences(text) if STATE_ONLY.search(s) and re.search(r"remote|only|domicil|resident", s, re.I)), None)
    if state and (wp == "remote" or REMOTE_TEXT.search(text) or re.search(r"\bremote\b", text, re.I)):
        return {"workplace": "remote", "remote_india": None, "source": state, "abroad_only": False,
                "in_india": True, "state_only": state}
    auth_abroad = next((s for s in sentences(text) if WORK_AUTH_ABROAD.search(s)), None)
    if auth_abroad:
        return {"workplace": wp or "remote", "remote_india": False, "source": auth_abroad,
                "abroad_only": True, "in_india": False}
    if wp == "remote":
        abroad = ABROAD_ONLY.search(loc) or next((s for s in sentences(text) if ABROAD_ONLY.search(s)), None)
        soft = abroad and re.search(r"preferred|considered|welcome|ideally", abroad if isinstance(abroad, str) else loc, re.I)
        if abroad and not soft:
            remote_india = False
            src = abroad if isinstance(abroad, str) else f"location: {loc}"
        elif INDIA.search(loc) or INDIA_ANY.search(loc) or re.search(r"remote[^.\n]{0,25}india", text, re.I) \
                or next((s for s in sentences(text) if (REMOTE_TEXT.search(s) or re.search(r"\bremote", s, re.I))
                         and INDIA_ANY.search(s)), None):
            remote_india = True
    elif wp in ("onsite", "hybrid"):
        remote_india = False
    return {"workplace": wp, "remote_india": remote_india, "source": src,
            "abroad_only": wp == "remote" and remote_india is False,
            "in_india": bool(INDIA.search(loc)) or (not loc and bool(INDIA.search(text[:400])))}


# ------------------------------------------------------------------- the rest

DEADLINE = re.compile(r"\b(?:apply by|last date(?: to apply)?|deadline|applications close(?:s)? on)\b[:\s]*([0-3]?\d(?:st|nd|rd|th)? [A-Za-z]{3,9},? 20\d\d|20\d\d-\d\d-\d\d)", re.I)
GRAD = re.compile(r"\b(?:batch(?:es)? of|graduating (?:in|by)|class of|20\d\d (?:batch|graduates?|pass[- ]?outs?))\s*(20\d\d)?", re.I)
DURATION = re.compile(r"\b(\d{1,2})\s*(?:-|–|to)?\s*(\d{1,2})?\s*months?\b", re.I)


EXPERIENCE = re.compile(r"\b(?:minimum|at least|min\.?)\s+(\d+)\+?\s*(?:years?|yrs?)\b[^.]{0,40}(?:experience|production)|(\d+)\+\s*(?:years?|yrs?) of (?:hands-on |professional |production |industry )?experience", re.I)
PROGRAMME = re.compile(r"\b(summer analyst|summer associate|internship program|\d+-week (?:internship|program))\b", re.I)
NOT_CLEARLY_INTERN = re.compile(r"\b(fellowship|fellow|research assistant|project assistant|apprentice(?:ship)?|working student)\b", re.I)
FULL_TIME = re.compile(r"\b(full[- ]time (?:position|role|job|employment)|permanent (?:role|position)|service agreement|service bond|\bbond of\b|graduate engineer trainee)", re.I)
GET = re.compile(r"\bGET\b")  # the abbreviation, not the word "get"
FEE = re.compile(r"\b(registration|kit|training|security|processing|onboarding|refundable|joining)\s+(?:and\s+\w+\s+)?(fee|deposit|charges?|cost)\b|\bpay (?:a|an|the)?\s*[^.]{0,30}\bfee\b|deducted from (?:your|the|their)?\s*(?:first )?(?:month'?s? )?stipend|\bcharge (?:of )?(?:₹|rs\.?|inr)\s*\d|\b(?:interns?|candidates?|you|students?)\s+(?:\w+\s+){0,2}pay\s+(?:a\s+|an\s+)?(?:one[- ]time\s+)?(?:₹|rs\.?|inr)\s*\d"
    r"|\b(?:exam|proctoring|certification|verification|background[- ]check|security|laptop|device)\b[^.]{0,40}(?:fee|amount|charges?|cost|deposit)\b"
    r"|\b(?:deposit|purchase[ds]?|buy)\b[^.]{0,60}(?:₹|rs\.?|inr)\s*\d"
    r"|(?:₹|rs\.?|inr)\s*[\d,]+[^.]{0,30}\b(?:emi|fee|deposit|security amount)\b", re.I)
# disclaimers and warnings mention fees and WhatsApp without asking for anything
WARNING = re.compile(r"\b(never|not|no|don'?t|do not|beware|fake|fraud|scam|waived|unlike)\b", re.I)
FILLED = re.compile(r"\b(position has been filled|role has been filled|no longer accepting|applications (?:are |have )?closed|hiring (?:is )?closed|this (?:role|position|posting) is closed)\b", re.I)
RISKY_LINK = [
    (re.compile(r"(forms\.gle|docs\.google\.com/forms)", re.I), "apply link is a Google Form, not the employer's own site"),
    (re.compile(r"(wa\.me|whatsapp|t\.me/|telegram)", re.I), "apply link is a WhatsApp/Telegram chat"),
    (re.compile(r"(bit\.ly|tinyurl|cutt\.ly|rb\.gy)", re.I), "apply link is a URL shortener"),
]


def extract(item):
    text = item.get("description") or ""
    title = item.get("title") or ""
    facts = {
        "internship": (bool(INTERN.search(title)) or bool(PROGRAMME.search(title + ". " + text))
                       or (item.get("employment_type") or "").lower() in ("intern", "internship"))
        and not FULL_TIME.search(title + ". " + text) and not GET.search(title),
        # fellowships, project assistants, apprenticeships: maybe fine for a student, worth a check
        "internship_unclear": bool(NOT_CLEARLY_INTERN.search(title)) and not INTERN.search(title.replace("Apprentice", "")),
        # "Member of Technical Staff Intern" is still an internship
        "senior": bool(SENIOR.search(title)) and not INTERN.search(title),
        "pay": pay_from_hint(item.get("pay_hint")) or pay_from_text(text, title),
        "location": item.get("location"),
    }
    facts.update(workplace(item, text))
    def asks(s, rx):
        # "We never charge a fee" is not a fee; "no deposit, but ₹999 for the kit" still is
        m = rx.search(s)
        if not m:
            return False
        return not WARNING.search(s[:m.start()][-60:]) or bool(re.search(r"\bbut\b|however", s[m.start() - 40:m.start()], re.I))
    facts["fee_required"] = next((s for s in sentences(text) if asks(s, FEE)), None)
    url = item.get("url") or item.get("apply_url") or ""
    facts["apply_risk"] = next((why for rx, why in RISKY_LINK
                                if rx.search(url) or any(asks(s, rx) for s in sentences(text))), None)
    facts["filled"] = next((s for s in sentences(text) if FILLED.search(s)), None)
    exp = EXPERIENCE.search(text)
    facts["experience_years"] = int(exp.group(1) or exp.group(2)) if exp else None
    m = DEADLINE.search(text)
    facts["deadline_text"] = m.group(1) if m else None
    g = next((s for s in sentences(text) if GRAD.search(s)), None)
    facts["eligibility"] = g
    d = next((s for s in sentences(text) if DURATION.search(s) and re.search(r"intern|duration", s, re.I)), None)
    facts["duration"] = d
    return facts
