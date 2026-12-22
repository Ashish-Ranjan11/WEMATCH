"""/v1 routes for the layer."""
from fastapi import APIRouter, HTTPException

from pydantic import BaseModel, Field

from layer import (CandidatePolicy, EvaluateRequest, FeedbackRequest,
                   PolicyStore, evaluate, explain, sample_request, search as search_listings)

router = APIRouter(prefix="/v1", tags=["intelligence layer"])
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
    return store.get(candidate_id)


@router.put("/candidates/{candidate_id}/policy")
def put_policy(candidate_id: str, policy: CandidatePolicy):
    if policy.candidate_id not in ("anonymous", candidate_id):
        raise HTTPException(422, "candidate_id in body does not match the path")
    return store.put(policy.model_copy(update={"candidate_id": candidate_id}))


@router.post("/feedback")
def feedback(fb: FeedbackRequest):
    """Rejected and applied picks get suppressed from then on."""
    return {"policy": store.feedback(fb), "history": store.history(fb.candidate_id)}


@router.get("/sample")
def sample():
    """Example /v1/evaluate body."""
    return sample_request()


@router.post("/search")
def search(req: SearchRequest):
    """Reference agent for testing: a plain keyword search over the live listings
    WEMATCH collects, with every pick then run through the layer. For agents
    that don't have listings of their own; the layer itself is /v1/evaluate."""
    policy = req.policy or (store.get(req.candidate_id) if req.candidate_id else CandidatePolicy())
    return search_listings(store.db, policy, req.query, req.limit)


@router.get("/listings/stats")
def listing_stats():
    return store.db.stats()
