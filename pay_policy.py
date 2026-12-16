"""Explicit INR monthly floors: bounded grammar, no speculative interpretation.
Other requests must use reviewed configuration or a separate semantic proposal.
"""
import re
from inspection_engine import fingerprint
from operational import Config
from temporal_engine import Floors

ROLE = r'(?P<role>ai research|research|software engineering|software|applied ai)'
AMOUNT = r'(?P<amount>(?:[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d{0,8}))'
CURRENCY = r'(?:INR\s*|₹\s*)'
MONTH = r'(?:per\s+month|monthly|/month)'
PATTERNS = [
 re.compile(rf'for\s+{ROLE}(?:\s+internships?)?\s+i\s+require\s+(?:at\s+least\s+)?{CURRENCY}{AMOUNT}\s*{MONTH}', re.I),
 re.compile(rf'(?:set\s+)?{ROLE}\s+(?:minimum\s+)?(?:pay|stipend|salary)\s+to\s+{CURRENCY}{AMOUNT}\s*{MONTH}', re.I),
]
FIELDS={'ai research':'ai_research','research':'ai_research','software engineering':'software_engineering','software':'software_engineering','applied ai':'applied_ai'}

def parse(message):
    # Full coverage required; no edits from questions, hypotheticals, negative clauses,
    # currency conversions, ranges, or partially understood compound requests.
    if not message.strip() or len(message)>3000: return []
    text=message.strip()
    text=re.sub(r'\s*\.\s*save these as separate requirements\.?\s*$', '',text,flags=re.I)
    text=text.rstrip('.').strip()
    clauses=re.split(r'\s*,?\s+but\s+|\s*,?\s+and\s+|\s*;\s*',text,flags=re.I)
    edits=[]; seen=set()
    for clause in clauses:
        c=clause.strip(); m=next((m for p in PATTERNS if (m:=p.fullmatch(c))),None)
        if not m: return []
        field=FIELDS[m['role'].lower()]; value=int(m['amount'].replace(',',''))
        if field in seen or not 1<=value<=10000000: return []
        seen.add(field); edits.append({'field':field,'value':value,'quote':c})
    return edits

def preview(engine,candidate,message):
    current=engine.config(candidate)
    if current['config'] is None: raise ValueError('Approve initial candidate config first')
    before=Config.model_validate(current['config']); edits=parse(message)
    after=before.model_dump()
    for e in edits: after['floors'][e['field']]=e['value']
    after=Config.model_validate(after).model_dump()
    data={'candidate':candidate,'revision':current['revision'],'message':message,'edits':edits,'before':before.model_dump(),'after':after}
    return {**data,'token':fingerprint(data),'requires_confirmation':True,'clarification':None if edits else 'Use explicit INR monthly minimums for named roles; no changes proposed.'}

def confirm(engine,candidate,message,revision,token,approved):
    p=preview(engine,candidate,message)
    if not approved or not p['edits'] or p['revision']!=revision or p['token']!=token: raise ValueError('Explicit approval of current, understood preview required')
    return engine.save_config(candidate,revision,Config.model_validate(p['after']),True,provenance={'kind':'explicit_pay_policy','message':message,'edits':p['edits'],'preview_token':token})
