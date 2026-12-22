"""/v1 routes for rectify mode and the upstream guard."""
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

import upstream
from layer import CandidatePolicy, PolicyStore
from rectify import AuditRequest, audit, sample_audit_request

router = APIRouter(prefix="/v1", tags=["rectify"])
store = PolicyStore()

# the fetcher used by /v1/guard/search; tests swap it for a fake
fetch = upstream.fetch_unemployment_center


class GuardSearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: Literal["unemployment_center"] = "unemployment_center"
    query: str = Field(min_length=1, max_length=200)
    location: str | None = Field(default=None, max_length=120)
    limit: int = Field(default=20, ge=1, le=50)
    candidate_id: str | None = Field(default=None, max_length=120)
    policy: CandidatePolicy | None = None
    use_model: bool = True


class GuardRowsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["jobspy", "unemployment_center"]
    rows: list[dict[str, Any]] = Field(max_length=upstream.MAX_ROWS)
    candidate_id: str | None = Field(default=None, max_length=120)
    policy: CandidatePolicy | None = None
    query: str = Field(default="", max_length=2000)
    use_model: bool = True


def guard_rows(req: GuardRowsRequest, policy_store: PolicyStore | None = None) -> dict:
    policy = upstream.resolve_policy(req.policy, req.candidate_id, policy_store or store)
    return upstream.guard_rows(req.format, req.rows, policy, query=req.query, use_model=req.use_model)


@router.post("/audit")
def audit_output(req: AuditRequest):
    """Check what an agent already showed or said, and get corrections back."""
    return audit(req, store)


@router.get("/audit/sample")
def audit_sample():
    """A ready /v1/audit body that produces every kind of correction."""
    return sample_audit_request()


@router.post("/guard/search")
def guard_search(req: GuardSearchRequest):
    """Search unemployment.center and run the results through the layer.
    If the source fails, the answer is still 200 with upstream.ok false."""
    policy = upstream.resolve_policy(req.policy, req.candidate_id, store)
    return upstream.guard_search(req.query, policy, location=req.location, limit=req.limit,
                                 use_model=req.use_model, fetch=fetch)


@router.post("/guard/rows")
def guard_rows_route(req: GuardRowsRequest):
    """Run rows an agent already fetched (JobSpy or unemployment.center) through the layer."""
    return guard_rows(req)
