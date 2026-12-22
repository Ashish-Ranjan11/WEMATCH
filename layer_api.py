"""/v1 routes for the layer."""
import re

from fastapi import APIRouter, HTTPException

from pydantic import BaseModel, Field

import chat_brain as brain
import model_reader as mr
from layer import (ORDER, CandidatePolicy, EvaluateRequest, FeedbackRequest,
                   PolicyStore, evaluate, explain, policy_view, sample_request,
                   search as search_listings)
from security import has_lone_surrogate

router = APIRouter(prefix="/v1", tags=["decision layer"])
store = PolicyStore()


class SearchRequest(BaseModel):
    policy: CandidatePolicy | None = None
    candidate_id: str | None = None
    query: str = Field(default="", max_length=500)
    limit: int = Field(default=20, ge=1, le=100)


@router.post("/evaluate")
def evaluate_picks(req: EvaluateRequest):
    """send / verify / excluded / suppress for each pick."""
    return evaluate(req, store)


@router.post("/explain/{opportunity_id}")
def explain_pick(opportunity_id: str, req: EvaluateRequest):
    result = evaluate(req, store)
    return {"opportunity_id": opportunity_id, "explanation": explain(result, opportunity_id)}


@router.get("/candidates/{candidate_id}/policy")
def get_policy(candidate_id: str):
    """The saved policy plus floor_sources, so default floors show as defaults."""
    return policy_view(store.get(candidate_id))


@router.put("/candidates/{candidate_id}/policy")
def put_policy(candidate_id: str, policy: CandidatePolicy):
    if policy.candidate_id not in ("anonymous", candidate_id):
        raise HTTPException(422, "candidate_id in body does not match the path")
    if has_lone_surrogate(candidate_id) or has_lone_surrogate(policy.model_dump()):
        raise HTTPException(422, "policy has text with an unpaired surrogate")
    return store.put(policy.model_copy(update={"candidate_id": candidate_id}))


@router.post("/feedback")
def feedback(fb: FeedbackRequest):
    """Rejected and applied picks get suppressed from then on."""
    if has_lone_surrogate(fb.model_dump()):
        raise HTTPException(422, "feedback has text with an unpaired surrogate")
    return {"policy": store.feedback(fb), "history": store.history(fb.candidate_id)}


@router.get("/sample")
def sample():
    """Example /v1/evaluate body."""
    return sample_request()


# words that say nothing about which job is meant
FILLER = {"a", "an", "the", "and", "or", "for", "in", "on", "at", "to", "of", "with", "from",
          "me", "my", "i", "any", "some", "find", "show", "want", "looking", "job", "jobs",
          "role", "roles", "position", "positions", "opening", "openings"}


def query_words(query: str) -> list[str]:
    return [w for w in re.findall(r"[^\W_]+(?:[+#.][^\W_]*)*", query.lower()) if w not in FILLER]


def matches_query(row: dict, words: list[str], topics: set[str]) -> bool:
    text = f'{row.get("title") or ""} {row.get("company") or ""} {row.get("location") or ""} ' \
           f'{row.get("description") or ""}'.lower()
    if any(re.search(r"(?<![^\W_])" + re.escape(w) + r"(?![^\W_])", text) for w in words):
        return True
    # "ML" should find a listing that only says "machine learning"
    return bool(topics and topics & set(brain.topics_in(text)))


class _Rows:
    """The store, with open_listings() answering from rows already read."""

    def __init__(self, db, rows):
        self._db, self._rows = db, rows

    def open_listings(self, *args, **kwargs):
        return self._rows

    def __getattr__(self, name):
        return getattr(self._db, name)


@router.post("/search")
def search(req: SearchRequest):
    """Reference agent for testing: a plain keyword search over the live listings
    WEMATCH collects, with every pick then run through the layer. For agents
    that don't have listings of their own; the layer itself is /v1/evaluate.
    A query none of whose words appear in any listing returns no picks; an
    empty query browses everything."""
    policy = req.policy or (store.get(req.candidate_id) if req.candidate_id else CandidatePolicy())
    rows = store.db.open_listings()
    words = query_words(req.query)
    if words:
        topics = set(brain.topics_in(req.query))
        if not any(matches_query(r, words, topics) for r in rows):
            return {"summary": {k: 0 for k in ORDER}, "deliver": [], "decisions": [], "next_actions": [],
                    "searched": len(rows), "reader": mr.off_summary()}
    return search_listings(_Rows(store.db, rows), policy, req.query, req.limit)


@router.get("/listings/stats")
def listing_stats():
    return store.db.stats()
