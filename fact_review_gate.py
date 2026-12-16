"""Fail-closed review gate for explicit-clause candidate decisions.
Unparsed text may qualify or contradict a recognised positive claim. Never
promote a result; preserve the original facts for human inspection.
"""
from grounded_facts import FIELDS, spans, parse_fact
from fact_control import extract
from temporal_engine import Floors, Snapshot, decision

def assess(text, as_of, floors=None):
    proposal, trace = extract(text)
    snapshot = Snapshot(listing_id='review', title='Imported listing', observed_at=as_of+'T00:00:00+00:00', source='provided:text', origin='synthetic', text=text, **proposal)
    base=decision(snapshot.facts, floors or Floors(), as_of)
    unparsed=[p for p in spans(text) if not any(parse_fact(f,p) is not None for f in FIELDS)]
    outcome=base['decision']; reasons=[]
    if outcome=='pass' and unparsed:
        outcome='verify'; reasons.append('Unparsed source passages may qualify or contradict positive evidence; review required.')
    return {'decision':outcome,'base_decision':base['decision'],'unparsed':unparsed,'review_reasons':reasons,'proposal':proposal,'trace':trace}
