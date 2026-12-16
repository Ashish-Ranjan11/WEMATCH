"""Conservative consistency check for *reviewed* snapshots before ranking.
Never promotes an uncertain decision. Human-reviewed text can still be wrong.
Recognised conflicting claims and uncovered clauses require another review.
"""
from grounded_facts import FIELDS, spans, parse_fact
from temporal_engine import Salary
from track_policy import FIELDS as TRACK_FIELDS, parse_track_fact


def check(snapshot, duties):
    expected = snapshot.facts.model_dump()
    quotes = list(snapshot.evidence.values()) + (duties.evidence if duties else [])
    def clean(s):
        return ' '.join(s.strip().rstrip('.').casefold().split())
    def covered(p):
        return any(clean(p) in clean(q) for q in quotes if q.strip())
    conflicts, uncovered = [], []
    for p in spans(snapshot.text):
        known = False
        for field in (*FIELDS,*TRACK_FIELDS):
            value = parse_track_fact(field,p) if field in TRACK_FIELDS else parse_fact(field, p)
            if value is None: continue
            known = True
            if field == 'salary': value = Salary.model_validate(value).model_dump()
            if value != expected.get(field):
                conflicts.append({'field':field,'quote':p,'reviewed':expected.get(field),'parsed':value})
        if not known and not covered(p): uncovered.append(p)
    return {'conflicts': conflicts, 'uncovered': uncovered,
            'requires_review': bool(conflicts or uncovered),
            'scope':'Explicit clause consistency and coverage of reviewed quotations; not semantic entailment.'}
