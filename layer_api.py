"""/v1 routes for the layer."""
from fastapi import APIRouter, HTTPException

from layer import (CandidatePolicy, EvaluateRequest, FeedbackRequest,
                   PolicyStore, evaluate, explain, sample_request)

router = APIRouter(prefix="/v1", tags=["intelligence layer"])
store = PolicyStore()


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
