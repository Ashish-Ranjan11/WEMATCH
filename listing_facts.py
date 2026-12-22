"""Pull decision facts out of a real listing, keeping the sentence each came from.

Structured ATS fields win over text. Anything not clearly stated stays None.
Pay is normalised to INR per month only when the period is explicit; a bare
number with no period is kept as-is and marked unclear rather than guessed.
"""
import math
import re

# Regexes only ever see the first MAX_SCAN characters of a description. Real
# listings are a few thousand characters; the cap keeps a pasted 1 MB blob
# from turning into seconds of regex work per pick.
MAX_SCAN = 20000
# A monthly figure above this is junk ("₹" followed by 400 digits), not pay.
MAX_AMOUNT = 10 ** 8

# Rough rates for comparing foreign stipends with INR floors. Good enough to
# tell ₹55k from ₹15k; not good enough to quote back to a candidate.
FX_TO_INR = {"EUR": 92, "USD": 86, "GBP": 108, "SGD": 64, "AED": 23}
FX = re.compile(r"(€|eur\b|\$|usd\b|£|gbp\b|sgd\b|aed\b)\s*(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*(k\b)?", re.I)
FX_SYMBOL = {"€": "EUR", "$": "USD", "£": "GBP"}

INTERN = re.compile(r"\b(intern|interns|internship|trainee)\b", re.I)
SENIOR = re.compile(r"\b(senior|sr\.?|staff|principal|lead|head|director|manager|vp)\b", re.I)


def sentences(text):
    text = (text or "")[:MAX_SCAN]
    text = re.sub(r"\b(Rs|rs|RS|Sr|sr)\.\s*", r"\1 ", text or "")  # "Rs. 20,000" is one sentence
    text = re.sub(r"\b(No|no)\.\s*(?=[\d#])", r"\1 ", text)  # "No. 5", not "Unpaid? No."
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip(" -•\t") for p in parts if len(p.strip()) > 2]


# ----------------------------------------------------------------------- pay

NUM = r"(\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?)\s*(lakhs|lakh|lacs|lac|lpa|k|l)?\b"
MONEY = re.compile(r"(?:₹|rs\.?|inr)\s*" + NUM + r"(?:\s*(?:-|–|to)\s*(?:₹|rs\.?|inr)?\s*" + NUM + r")?", re.I)
MONTH = re.compile(r"(per\s*month|/\s*month|/\s*mo\b|/\s*m\b|a month|monthly|p\.?\s?m\.?\b|pm\b)", re.I)
YEAR = re.compile(r"(per\s*annum|/\s*year|/\s*yr|a year|annually|yearly|p\.?\s?a\.?\b|\blpa\b|ctc)", re.I)
INCENTIVE_ONLY = re.compile(r"(no fixed (?:component|stipend|pay)|incentives? only|commission[- ]only|only incentives|purely performance)", re.I)
UNPAID = re.compile(r"\b(unpaid|no stipend|without stipend|non-paid|voluntary internship)\b", re.I)
# "this internship is not unpaid"
NOT_BEFORE = re.compile(r"\b(?:not|never|isn'?t|aren'?t)\s+(?:\w+\s+)?$", re.I)
# "we do not offer ₹20,000": a figure that is explicitly not the pay
DENIED = re.compile(r"\b(?:not|never|cannot|can'?t|don'?t|doesn'?t|won'?t|isn'?t)\b[^,;:]{0,25}$", re.I)
# "up to ₹20,000" is a ceiling, not a stipend
UPTO = re.compile(r"\b(?:up\s*to|upto|maximum(?:\s+of)?|max\.?|as much as)\s*(?:of\s*)?$", re.I)
BASE = re.compile(r"\b(?:base|basic|fixed|guaranteed|minimum)\b[^.;,]{0,25}$", re.I)
REVISED = re.compile(r"\b(?:revised|increased|raised|updated|changed)\s+(?:up\s+)?to\s*$", re.I)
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
    if not math.isfinite(v):
        return None
    unit = (unit or "").lower()
    if unit == "k":
        v *= 1000
    elif unit in ("l", "lakh", "lakhs", "lac", "lacs", "lpa"):
        v *= 100000
    return v if v <= MAX_AMOUNT else None


# "Unpaid? No." answers the question; it doesn't say the role is unpaid
UNPAID_ANSWERED = re.compile(r"\b(?:unpaid|non-paid)\s*\?\s*(?:no|nope|not at all)\b[.!]?", re.I)
# a sentence about money the candidate pays, not the stipend
STIPEND_WORDS = re.compile(r"\b(stipend|salary|ctc|compensation|remuneration)\b", re.I)


def pay_from_text(text, title=""):
    """The stipend the text states, as the rules below find it. A
    figure that the very next sentence narrows to someone else ("That figure
    is for PPO holders.") is unclear, not the pay."""
    out = _pay_from_text(text, title)
    if out and out.get("low") is not None and not out.get("unclear"):
        sents = sentences(UNPAID_ANSWERED.sub("Paid.", (text or "")[:MAX_SCAN]))
        after = next_sentence(sents, out["source"])
        if after and NEXT_LIMIT.search(after):
            return {"source": out["source"], "unclear": "the next sentence limits the figure: " + after[:120]}
    return out


def _pay_from_text(text, title=""):
    text = UNPAID_ANSWERED.sub("Paid.", (text or "")[:MAX_SCAN])
    title_words = [w for w in re.findall(r"[a-z]{4,}", title.lower()) if w not in ("intern", "internship")]
    for s in sentences(text):
        if re.search(r"first month|month 1|evaluation period|training period", s, re.I) \
                and re.search(r"no stipend|unpaid", s, re.I) and MONEY.search(s):
            return {"source": s, "unclear": "part of the internship is unpaid"}
        unpaid = UNPAID.search(s)
        if unpaid and NOT_BEFORE.search(s[:unpaid.start()]):
            unpaid = None  # "not unpaid": paid, amount still to be found
        if unpaid or NO_CASH.search(s):
            return {"unpaid": True, "source": s}
        if not STIPEND_WORDS.search(s) and FEE_HINT.search(s) and FEE.search(s):
            continue  # "Applicants pay a registration fee of ₹1,500": not the stipend
        if PIECE.search(s) and (MONEY.search(s) or PAY_WORDS.search(s)):
            return {"unpaid": True, "incentive_only": True, "source": s, "note": "piece-rate, nothing guaranteed"}
        w = WORDS_PAY.search(s)
        if w and PAY_WORDS.search(s):
            amount = WORD_NUM[w.group(1).lower()] * 1000
            if DENIED.search(s[:w.start()]):
                return {"source": s, "unclear": "the amount is stated as not offered"}
            if UPTO.search(s[:w.start()]):
                out = {"source": s, "unclear": "only a maximum is stated (up to)"}
                if MONTH.search(s):
                    out["up_to"] = amount
                return out
            if MONTH.search(s):
                return {"low": amount, "high": amount, "currency": "INR", "period": "month", "source": s}
        if INCENTIVE_ONLY.search(s) or (re.search(r"performance[- ]based", s, re.I)
                                        and not re.search(r"fixed", s, re.I) and PAY_WORDS.search(s)):
            return {"unpaid": True, "incentive_only": True, "source": s}
        fx = FX.search(s)
        if fx and not MONEY.search(s):
            code = FX_SYMBOL.get(fx.group(1), fx.group(1).upper())
            amount = float(fx.group(2).replace(",", "")) * (1000 if fx.group(3) else 1)
            if not (math.isfinite(amount) and amount <= MAX_AMOUNT):
                return {"source": s, "currency": code, "unclear": "amount not readable"}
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
        up_to = None
        before = lambda match, n=30: s[max(0, match.start() - n):match.start()]
        if found and all(DENIED.search(before(f, 40)) for f in found):
            return {"source": s, "unclear": "the amount is stated as not offered"}
        ceilings = [f for f in found if UPTO.search(before(f))]
        revised = [f for f in found if REVISED.search(before(f))]
        if ceilings:
            # "up to ₹20,000 for top performers; base ₹5,000": the base is the pay
            base = next((f for f in found if f not in ceilings and BASE.search(before(f))), None)
            if base is None:
                out = {"source": s, "unclear": "only a maximum is stated (up to)"}
                top = _amount(ceilings[0].group(1), ceilings[0].group(2) or ceilings[0].group(4))
                if top is not None and (MONTH.search(s) or YEAR.search(s)):
                    out["up_to"] = int(round(top if MONTH.search(s) else top / 12))
                return out
            m, up_to = base, ceilings[0]
        elif revised:
            m = revised[-1]  # "₹5,000 per month, revised to ₹20,000 per month"
        elif len(found) > 1 and title_words:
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
        if low is None or high is None:
            continue  # absurd figure: company size or junk, not a stipend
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
        out = {"low": int(round(low)), "high": int(round(high)), "currency": "INR",
               "period": "month", "source": s, "stated_period": period}
        if up_to is not None:
            top = _amount(up_to.group(1), up_to.group(2) or up_to.group(4))
            if top is not None:
                out["up_to"] = int(round(top / 12 if period == "year" else top))
        return out
    return None


def _hint_number(v):
    """A salaryRange bound, or None for missing, zero, NaN, inf or non-numbers."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if not math.isfinite(v) or v <= 0 or v > MAX_AMOUNT * 12:
        return None
    return v


def pay_from_hint(hint):
    """Lever salaryRange / Ashby compensation summary."""
    if not hint:
        return None
    if "min" in hint or "max" in hint:
        cur = (hint.get("currency") or "").upper() or None
        interval = (hint.get("interval") or "").lower()
        low, high = _hint_number(hint.get("min")), _hint_number(hint.get("max"))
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
NEGATED = re.compile(r"\b(not|no|never|isn'?t|cannot|can'?t|unable to|won'?t)\b[^.]{0,12}$", re.I)
NOT_REMOTE = re.compile(r"\b(?:not|never|isn'?t|aren'?t)\s+(?:a\s+|an\s+)?(?:fully\s+|100% )?remote\b|\bno remote (?:work|option)"
                        r"|\bremote (?:work )?(?:is not|isn'?t) (?:possible|allowed|available)\b", re.I)
# "remote for the first week, after which you join us in person": the office is what lasts
REMOTE_AT_FIRST = re.compile(
    r"\bremote(?:ly)?\b[^.]{0,80}\b(?:for|during) the first\s+(?:\w+\s+)?(?:days?|weeks?|months?)\b"
    r"[^.]{0,60}\b(?:in person|in-person|office|on[- ]?site|relocate|join us)\b"
    r"|\bremote(?:ly)?\b[^.]{0,80}\b(?:after which|thereafter|after that)\b[^.]{0,40}"
    r"\b(?:in person|in-person|office|on[- ]?site|relocate)\b", re.I)
ONSITE_TEXT = re.compile(r"\b(work from (?:our|the) .{0,30}office|in[- ]office|on[- ]?site|from our .{0,25} office|100% from the office|report to (?:our|the) .{0,30}office|\d days a week (?:in|from|at) (?:the |our )?office|office,? \d days a week|\(WFO\)|(?:come|comes|go|report|be) (?:in)?to (?:the|our) .{0,30}office (?:once|twice|thrice|\w+ (?:times|days)) (?:a|per|every) (?:week|month)"
                         r"|\b(?:in )?(?:the |our )?office (?:once|twice|thrice|\w+ (?:times|days)) (?:a|per|every) (?:week|month))", re.I)
HYBRID_TEXT = re.compile(r"\bhybrid\b", re.I)
# The country, never the pronoun: "US" and "USA" only in capitals ("work with
# us", "join us" are not the United States), "U.S." and "United States" in any case.
US = r"(?:\b(?-i:US|USA)\b|\bU\.S\.(?:A\.)?|\bunited states\b)"
WORK_AUTH_ABROAD = re.compile(
    r"(authori[sz]ed to work in|eligible to work (?:in|for)|right to work in|must (?:be )?(?:located|based|reside) in|reside in and)"
    r"[^.;]{0,40}?(?:\bthe\s+)?(?:" + US + r"|\b(?:uk|united kingdom|canada|eu|europe|germany|australia)\b)"
    r"|(?:cannot|can't|unable to)[^.]{0,60}(?:outside (?:the )?(?:" + US + r"|\b(?:uk|eu|canada)\b)|international contractors)"
    r"|\b(?:resident|residing|based) in (?:a country )?(?:within |in )?(?:the )?(?:emea|eu|european union|europe|eea|americas|latam)(?: region)?\b", re.I)
STATES = (r"andhra pradesh|assam|bihar|chhattisgarh|goa|gujarat|haryana|himachal|jharkhand|karnataka|kerala|madhya pradesh|"
          r"maharashtra|manipur|meghalaya|mizoram|nagaland|odisha|punjab|rajasthan|sikkim|tamil nadu|telangana|tripura|"
          r"uttar pradesh|uttarakhand|west bengal|delhi")
STATE_ONLY = re.compile(r"(?:domiciled in|residents? of|only (?:to|for) (?:students |candidates )?(?:from|in|who)|within|across|based in"
                        r"|(?:live|living|reside|residing|stay|staying) in)[^.]{0,60}\b(" + STATES + r")\b(?! office)"
                        r"|\b(?:" + STATES + r")\s+(?:residents?|domiciles?|candidates|students)\s+only\b", re.I)
CITIES = (r"bengaluru|bangalore|mumbai|delhi|new delhi|gurugram|gurgaon|noida|pune|hyderabad|chennai|kolkata|jaipur|"
          r"ahmedabad|kochi|indore|chandigarh|ncr|delhi ncr|mysuru|mysore|coimbatore|lucknow|bhubaneswar|nagpur")
# "(Bengaluru residents only)", "provided you live in Pune": remote, but for one city
CITY_ONLY = re.compile(r"\b(?:" + CITIES + r")\s+(?:residents?|locals?|based|candidates|students)\s+only\b"
                       r"|\bonly (?:for |to |open to )?(?:candidates |students |people |applicants )?(?:from|in|living in|residing in|based in) (?:" + CITIES + r")\b"
                       r"|\b(?:must|should|need to|provided (?:that )?you|if you|as long as you)\s+(?:\w+\s+){0,2}"
                       r"(?:live|reside|be based|be located|stay|are based|are located) in (?:" + CITIES + r")\b", re.I)
# a sentence right after a stated fact that narrows it to someone else:
# "This applies only to full-time hires.", "That figure is for PPO holders."
NEXT_LIMIT = re.compile(r"\b(?:this|that|it|which)\s+(?:only\s+)?appl(?:y|ies)\b|\bapplicable (?:only )?(?:to|for)\b"
                        r"|\bappl(?:y|ies)\s+(?:only\s+)?to\s+(?:[\w-]+\s+){0,3}?(?:only|hires|staff|employees|full[- ]time|permanent)\b"
                        r"|^\W*only\b"
                        r"|^\W*(?:for|limited to|restricted to) (?:the |our )?(?:top|ppo|full[- ]time|permanent|selected|eligible|those"
                        r"|high|best|outstanding|exceptional|staff|employees)\b"
                        r"|\b(?:this|that|these|those|the above)\s+(?:figure|amount|stipend|pay|salary|number|rate|offer|perk|"
                        r"benefit|arrangement|policy|option|setup)s?\b[^.!?]{0,20}\b(?:is|are|was|were)\b[^.!?]{0,15}\bfor\b"
                        r"|\bfull[- ]time (?:hires|staff|employees|roles?|positions?|team members)\b"
                        r"|\b(?:staff|employees|full[- ]timers?|hires) only\b"
                        r"|\b(?:ppo|pre[- ]placement offer) (?:holders?|track)\b"
                        r"|\btop \d+ ?%|\btop performers\b|\boutdated\b|\bout of date\b|\bno longer\b", re.I)


def next_sentence(sents, s):
    """The sentence after s, or ''."""
    try:
        i = sents.index(s)
    except ValueError:
        return ""
    return sents[i + 1] if i + 1 < len(sents) else ""
ABROAD_PLACE = re.compile(US + r"|\b(?:uk|united kingdom|canada|europe|eu|emea|americas|north america|latam)\b", re.I)
ABROAD_ONLY = re.compile(r"\bremote\b[^.\n]{0,40}(?:" + ABROAD_PLACE.pattern + r")(?: only| residents| based)?", re.I)
# "Remote (US only)", "Remote - UK residents": only with an explicit only/residents/based
ABROAD_STRICT = re.compile(
    r"(?i:\bremote\b)[^.\n]{0,15}?\b(?:US|USA|U\.S\.|UK|EU|EMEA|LATAM|(?i:united states|united kingdom|canada|europe|americas))"
    r"\b\)?\s*(?i:only|residents?|based)\b")
# "Our sister team is remote US only", "For the US sales role, you must be
# authorised to work in the US": a restriction on some other role
OTHER_ROLE = re.compile(r"\b(?:sister|other|another|separate|partner|parent|affiliate)\s+(?:[\w-]+\s+)?"
                        r"(?:teams?|roles?|offices?|compan(?:y|ies)|positions?|openings?|entit(?:y|ies))\b"
                        r"|\bfor (?:the|our) (?:(?-i:US|USA)|u\.s\.|uk|u\.k\.|eu|europe|canada|american|european) [\w-]+ "
                        r"(?:role|position|team|job|opening)s?\b"
                        # "Our US entity hires separately", "the UK subsidiary"
                        r"|\b(?:our|the|its) (?:(?-i:US|USA)|u\.s\.|uk|u\.k\.|eu|european|american|canadian|global) "
                        r"(?:entity|entities|subsidiary|arm|branch|business|company|office)\b", re.I)
# "Remote (US only) for the sales team; this internship is open across India":
# a label on another team, as long as another clause is about this role
OTHER_TEAM = re.compile(r"\bfor (?:the|our) (?:[\w-]+ ){1,2}(?:team|department|division|org|function)\b", re.I)
THIS_ROLE = re.compile(r"\bthis (?:internship|role|position|job|opening)\b|\binterns?(?:hips?)?\b", re.I)


def about_other_role(s, m):
    """True if the clause holding match m is about a different role or team."""
    start = max([x.end() for x in re.finditer(r";", s[:m.start()])], default=0)
    stop = s.find(";", m.end())
    clause = s[start:stop if stop >= 0 else len(s)]
    if THIS_ROLE.search(clause):
        return False
    if OTHER_ROLE.search(clause):
        return True
    rest = s[:start] + " " + s[stop:] if stop >= 0 else s[:start]
    return bool(OTHER_TEAM.search(clause)) and bool(THIS_ROLE.search(rest))


def _abroad(rx, s):
    m = rx.search(s)
    return bool(m) and not about_other_role(s, m)


INDIA = re.compile(r"\b(india|bengaluru|bangalore|mumbai|delhi|gurugram|gurgaon|noida|pune|hyderabad|chennai|kolkata|jaipur|ahmedabad|kochi|indore|chandigarh)\b", re.I)


def location_abroad(loc):
    """A location like "Remote - US" or "United States (Remote)": remote, for
    people somewhere other than India."""
    loc = loc or ""
    return bool(re.search(r"\bremote\b", loc, re.I) and ABROAD_PLACE.search(loc)
                and not (INDIA.search(loc) or INDIA_ANY.search(loc)))


def workplace(item, text):
    sents = sentences(text)
    wp = item.get("workplace")
    src = "ATS workplace field" if wp else None
    loc = item.get("location") or ""
    if not wp and location_abroad(loc):
        wp, src = "remote", f"location: {loc}"
    flex = next((s for s in sents if FLEX_TEXT.search(s)), None)
    if flex:  # "hybrid optional": genuinely unclear, not a no
        return {"workplace": "hybrid", "remote_india": None, "source": flex, "abroad_only": False,
                "in_india": bool(INDIA.search(item.get("location") or "")) or bool(INDIA.search(text[:400]))}
    def stated(rx, s):
        m = rx.search(s)
        return bool(m) and not NEGATED.search(s[:m.start()])
    choice = next((s for s in sents if CHOICE.search(s)), None)
    if choice and INDIA_ANY.search(choice + " " + (item.get("location") or "")):
        return {"workplace": "remote", "remote_india": True, "source": choice, "abroad_only": False, "in_india": True}
    office = next((s for s in sents if stated(ONSITE_TEXT, s) or REMOTE_AT_FIRST.search(s)
                   or NOT_REMOTE.search(s)), None)
    if wp == "remote" and office:  # a stated office requirement beats a remote tag
        wp, src = "onsite", office
    if not wp:
        for s in sents:
            if REMOTE_AT_FIRST.search(s):
                wp, src = "onsite", s
                break
            if stated(HYBRID_TEXT, s):
                wp, src = "hybrid", s
                break
            if stated(ONSITE_TEXT, s):
                wp, src = "onsite", s
                break
            if NOT_REMOTE.search(s):
                wp, src = "onsite", s  # "we are not a remote team"
                break
            remote = REMOTE_TEXT.search(s)
            if remote and NEGATED.search(s[:remote.start()]):
                wp, src = "onsite", s  # "cannot work remotely from India"
                break
            if remote:
                wp, src = "remote", s
                if office and office != s:
                    wp, src = "onsite", office  # "Interns work from the Pune office." later on
                break
        if not wp:
            strict = next((s for s in sents if _abroad(ABROAD_STRICT, s)), None)
            if strict:
                return {"workplace": "remote", "remote_india": False, "source": strict,
                        "abroad_only": True, "in_india": False}
    remote_india = None
    state = next((s for s in sents if (STATE_ONLY.search(s) and re.search(r"remote|only|domicil|resident|live|reside", s, re.I))
                  or CITY_ONLY.search(s)), None)
    if state and (wp == "remote" or REMOTE_TEXT.search(text) or re.search(r"\bremote\b", text, re.I)):
        return {"workplace": "remote", "remote_india": None, "source": state, "abroad_only": False,
                "in_india": True, "state_only": state}
    auth_abroad = next((s for s in sents if _abroad(WORK_AUTH_ABROAD, s)), None)
    if auth_abroad:
        return {"workplace": wp or "remote", "remote_india": False, "source": auth_abroad,
                "abroad_only": True, "in_india": False}
    if wp == "remote":
        abroad = ABROAD_ONLY.search(loc) or next((s for s in sents if _abroad(ABROAD_ONLY, s)), None)
        soft = abroad and re.search(r"preferred|considered|welcome|ideally", abroad if isinstance(abroad, str) else loc, re.I)
        if abroad and not soft:
            remote_india = False
            src = abroad if isinstance(abroad, str) else f"location: {loc}"
        elif INDIA.search(loc) or INDIA_ANY.search(loc) or re.search(r"remote[^.\n]{0,25}india", text, re.I) \
                or next((s for s in sents if (REMOTE_TEXT.search(s) or re.search(r"\bremote", s, re.I))
                         and INDIA_ANY.search(s)), None):
            remote_india = True
            # "Work remotely from anywhere in India. This applies only to full-time staff."
            said = [x for x in sents if x == src or (re.search(r"\bremote", x, re.I) and INDIA_ANY.search(x))]
            limit = next((n for n in (next_sentence(sents, x) for x in said) if NEXT_LIMIT.search(n)), None)
            if limit:
                return {"workplace": "remote", "remote_india": None, "source": src, "abroad_only": False,
                        "in_india": True, "limited": limit}
    elif wp in ("onsite", "hybrid"):
        remote_india = False
    return {"workplace": wp, "remote_india": remote_india, "source": src,
            "abroad_only": wp == "remote" and remote_india is False,
            "in_india": bool(INDIA.search(loc)) or (not loc and bool(INDIA.search(text[:400])))}


# ------------------------------------------------------------------- the rest

DEADLINE = re.compile(r"\b(?:apply by|last date(?: to apply)?|deadline|applications close(?:s)? on)\b[:\s]*([0-3]?\d(?:st|nd|rd|th)? [A-Za-z]{3,9},? 20\d\d|20\d\d-\d\d-\d\d)", re.I)
GRAD = re.compile(r"\b(?:batch(?:es)? of|graduating (?:in|by)|class of|20\d\d (?:batch|graduates?|pass[- ]?outs?))\s*(20\d\d)?", re.I)
DURATION = re.compile(r"\b(\d{1,2})\s*(?:-|–|to)?\s*(\d{1,2})?\s*months?\b", re.I)


# \d{1,2} with a lookbehind, not \d+: a 20,000-digit run made the old pattern quadratic
EXPERIENCE = re.compile(r"\b(?:minimum|at least|min\.?)\s+(\d{1,2})(?!\d)\+?\s*(?:years?|yrs?)\b[^.]{0,40}(?:experience|production)|(?<!\d)(\d{1,2})\+\s*(?:years?|yrs?) of (?:hands-on |professional |production |industry )?experience", re.I)
PROGRAMME = re.compile(r"\b(summer analyst|summer associate|internship program|\d+-week (?:internship|program))\b", re.I)
NOT_CLEARLY_INTERN = re.compile(r"\b(fellowship|fellow|research assistant|project assistant|apprentice(?:ship)?|working student)\b", re.I)
FULL_TIME = re.compile(r"\b(full[- ]time (?:position|role|job|employment)|permanent (?:role|position)|service agreement|service bond|\bbond of\b|graduate engineer trainee)", re.I)
GET = re.compile(r"\bGET\b")  # the abbreviation, not the word "get"
FEE = re.compile(r"\b(registration|kit|training|security|processing|onboarding|refundable|joining)\s+(?:and\s+\w+\s+)?(fee|deposit|charges?|cost)\b|\bpay (?:a|an|the)?\s*[^.]{0,30}\bfee\b|deducted from (?:your|the|their)?\s*(?:first )?(?:month'?s? )?stipend|\bcharge (?:of )?(?:₹|rs\.?|inr)\s*\d|\b(?:interns?|candidates?|you|students?)\s+(?:\w+\s+){0,2}pay\s+(?:a\s+|an\s+)?(?:one[- ]time\s+)?(?:₹|rs\.?|inr)\s*\d"
    r"|\b(?:exam|proctoring|certification|verification|background[- ]check|security|laptop|device)\b[^.]{0,40}?(?:fee|amount|charges?|cost|deposit)\b"
    r"|\b(?:deposit|purchase[ds]?|buy)\b[^.]{0,60}(?:₹|rs\.?|inr)\s*\d"
    r"|(?:₹|rs\.?|inr)\s*[\d,]++[^.]{0,30}\b(?:emi|fee|deposit|security amount)\b"
    r"|(?:₹|rs\.?|inr)\s*\d[\d,]*+\s*(?:one[- ]time\s+)?(?:registration|enrol?ment|kit|training|processing|onboarding|joining)\b"
    # "Seat booking amount: ₹1,500", "You only cover the ₹3,000 certification exam"
    r"|\b(?:seat|slot|booking|reservation|confirmation|enrol?ment|admission|application)\s+(?:booking\s+)?"
    r"(?:fee|amount|charges?|deposit|cost|money)\b[^.]{0,20}?(?:₹|rs\.?|inr)\s*\d"
    r"|\b(?:you|candidates?|interns?|students?|applicants?)\s+(?:\w+\s+){0,2}(?:cover|bear|pay for|fund)\b[^.]{0,30}(?:₹|rs\.?|inr)\s*\d", re.I)
# every FEE match contains one of these words; a cheap check that skips FEE
# on sentences that can't match it (FEE itself is slow on long "₹1₹1..." runs)
FEE_HINT = re.compile(r"fee|deposit|charge|cost|emi|amount|money|pay|purchas|buy|registration|enrol|kit|training"
                      r"|processing|onboarding|joining|cover|bear|fund|deduct", re.I)
OPTIONAL = re.compile(r"\boptional(?:ly)?\b|\bnot (?:mandatory|compulsory|required)\b|\bif you (?:want|wish|choose)\b", re.I)
FEE_WORD = re.compile(r"\b(?:fees?|charges?|costs?|deposits?|payable)\b", re.I)
# disclaimers and warnings mention fees and WhatsApp without asking for anything
WARNING = re.compile(r"\b(never|not|no|zero|nil|don'?t|do not|doesn'?t|does not|won'?t|beware|fake|fraud|scam|waived"
                     r"|unlike|free of)\b", re.I)
# "no fees, except ₹500 registration" / "no deposit, but ₹999 for the kit" /
# "no registration fee, only a ₹2,000 onboarding kit charge"
WARNING_UNDONE = re.compile(r"\bbut\b|however|\bexcept\b|other than|apart from|\bbesides\b|\bonly\b|\bjust\b", re.I)
# "Registration fee: nil", "Registration fee: N/A", "Registration fee: ₹0"
FEE_NIL = re.compile(r"\s*(?:[:=-]|is|of)?\s*(?:nil|none|n/?a|not applicable|zero|free|waived"
                     r"|(?:₹|rs\.?|inr)\s*0+(?:\.0+)?(?![\d,]|\.\d))", re.I)
# "We pay the training cost and the laptop deposit for you"
EMPLOYER_PAYS = re.compile(r"\b(?:we|the company|the employer)(?:'ll| will)?\s+(?:pay|cover|bear|reimburse|sponsor|fund)"
                           r"\s+(?:for\s+)?(?:the|your|all|any)\b", re.I)
# "applications close as soon as the role has been filled" is about the future
CONDITIONAL = re.compile(r"\b(?:if|once|until|when|whenever|as soon as|after|unless)\b", re.I)
FILLED = re.compile(r"\b(position has been filled|role has been filled|no longer accepting|applications (?:are |have )?closed|hiring (?:is )?closed|this (?:role|position|posting) is closed)\b", re.I)
RISKY_LINK = [
    (re.compile(r"(forms\.gle|docs\.google\.com/forms)", re.I), "apply link is a Google Form, not the employer's own site"),
    (re.compile(r"(wa\.me|whatsapp|t\.me/|telegram)", re.I), "apply link is a WhatsApp/Telegram chat"),
    (re.compile(r"(bit\.ly|tinyurl|cutt\.ly|rb\.gy)", re.I), "apply link is a URL shortener"),
]


def extract(item):
    text = (item.get("description") or "")[:MAX_SCAN]
    title = item.get("title") or ""
    sents = sentences(text)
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
        # "We never charge a fee" is not a fee; "no deposit, but ₹999 for the kit" still is.
        # Every match counts: a disclaimer up front can hide a real charge further on.
        if rx is FEE and not FEE_HINT.search(s):
            return False
        for m in rx.finditer(s):
            if FEE_NIL.match(s, m.end()):
                continue
            before = s[:m.start()][-60:]
            clause = re.split(r"[;:]|\bbut\b", before)[-1]
            undone = WARNING_UNDONE.search(s[max(0, m.start() - 40):m.start()])
            if not (WARNING.search(before) or EMPLOYER_PAYS.search(clause)) or undone:
                return True
        return False
    # an optional fee ("Fees: ₹999, only for certification (optional)") isn't a
    # pay-to-intern demand, but it's not nothing either: it goes to verify
    def optional_fee(s):
        if not OPTIONAL.search(s):
            return False
        m = FEE_WORD.search(s)
        return bool(m) and (not WARNING.search(s[:m.start()][-60:]) or bool(WARNING_UNDONE.search(s[:m.start()][-40:])))
    def all_optional(s):
        # every clause that asks for money says it's optional; "a ₹5,000 deposit
        # is required; the certification is optional" still asks for the deposit
        parts = [p for p in re.split(r";|\bbut\b", s) if asks(p, FEE)]
        return bool(parts) and all(OPTIONAL.search(p) and not re.search(r"\b(?:required|mandatory|compulsory)\b", p, re.I)
                                   for p in parts)
    fees = [s for s in sents if asks(s, FEE)]
    facts["fee_required"] = next((s for s in fees if not all_optional(s)), None)
    facts["fee_optional"] = None if facts["fee_required"] else next(
        (s for s in fees + sents if s in fees or optional_fee(s)), None)
    url = item.get("url") or item.get("apply_url") or ""
    facts["apply_risk"] = next((why for rx, why in RISKY_LINK
                                if rx.search(url) or any(asks(s, rx) for s in sents)), None)
    def closed(s):
        m = FILLED.search(s)
        return bool(m) and not CONDITIONAL.search(s[max(0, m.start() - 40):m.start()])
    facts["filled"] = next((s for s in sents if closed(s)), None)
    exp = EXPERIENCE.search(text)
    facts["experience_years"] = int(exp.group(1) or exp.group(2)) if exp else None
    m = DEADLINE.search(text)
    facts["deadline_text"] = m.group(1) if m else None
    g = next((s for s in sents if GRAD.search(s)), None)
    facts["eligibility"] = g
    d = next((s for s in sents if DURATION.search(s) and re.search(r"intern|duration", s, re.I)), None)
    facts["duration"] = d
    return facts
