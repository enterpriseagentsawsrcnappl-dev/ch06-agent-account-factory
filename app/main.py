"""HTTP API for the agent account factory. Swagger UI at /docs, OpenAPI at /openapi.json.

Team leads request accounts with X-Requester-Id; platform engineers approve with X-Approver-Id. Both
are verified identities set by the gateway. The body never decides who is allowed to act.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import mcp_server
from app import tools as factory_tools
from app.agent import AccountFactory, LandingZoneAssistant
from app.config import Settings, get_settings
from app.llm import build_model
from app.seed import seed
from app.store import Store, build_store

app = FastAPI(
    title="Agent Team Account Factory (ch06)",
    version="0.1.0",
    description="Provisions a governed agent-team account as a LangGraph workflow with an approval gate, "
                "automated guardrail checks and drift scans. A read-only assistant answers landing-zone "
                "questions with citations. PRD: PRD-CH06-AGENT-ACCOUNT-FACTORY.",
)


class ErrorOut(BaseModel):
    code: str
    message: str


class RequestIn(BaseModel):
    team_id: str = Field(min_length=1, max_length=40, examples=["TEAM-CLAIMS"])
    cost_centre: str = Field(min_length=1, max_length=20, examples=["CC-4100"])


class AccountRequestOut(BaseModel):
    id: str
    team_id: str
    cost_centre: str
    requester_id: str
    status: str
    approved_by: str | None
    account_id: str | None
    missing: list[str] = []
    elapsed_min: float | None = None
    within_budget: bool | None = None


class ProvisionOut(BaseModel):
    status: str = Field(description="ready, failed or awaiting_approval")
    account_id: str | None = None
    missing: list[str] = []
    trace: list[str] = []
    elapsed_min: float | None = None


class AccountOut(BaseModel):
    id: str
    team_id: str
    cost_centre: str
    tags: dict[str, str]
    observed_guardrails: list[str]


class ScanOut(BaseModel):
    id: str
    at: str
    accounts_checked: int
    drift: dict[str, list[str]]
    scan_interval_hours: int
    within_24h: bool


class QuestionIn(BaseModel):
    question: str = Field(min_length=3, max_length=500, examples=["Which guardrails apply to every agent account?"])


class AnswerOut(BaseModel):
    kind: str
    text: str
    citation: str | None = None


_state: dict[str, Any] = {}


def get_store() -> Store:
    return _state["store"]


def get_requester_id(request: Request) -> str:
    requester_id = request.headers.get("X-Requester-Id")
    if not requester_id:
        raise HTTPException(status_code=401, detail={"code": "unauthenticated", "message": "X-Requester-Id header is required"})
    if not any(t["lead_id"] == requester_id for t in get_store().list("team")):
        raise HTTPException(status_code=403, detail={"code": "forbidden", "message": "requester is not a team lead"})
    return requester_id


def get_approver_id(request: Request) -> str:
    approver_id = request.headers.get("X-Approver-Id")
    if not approver_id:
        raise HTTPException(status_code=401, detail={"code": "unauthenticated", "message": "X-Approver-Id header is required"})
    if get_store().get("platform_engineer", approver_id) is None:
        raise HTTPException(status_code=403, detail={"code": "forbidden", "message": "approver is not a platform engineer"})
    return approver_id


def _req_out(r: dict[str, Any]) -> AccountRequestOut:
    return AccountRequestOut(**{k: r.get(k) for k in AccountRequestOut.model_fields if k not in ("missing",)},
                             missing=r.get("missing", []))


@app.on_event("startup")
def startup() -> None:
    settings: Settings = get_settings()
    store = build_store(settings.database_url)
    seed(store)
    landing = factory_tools.build_landing_zone(store, settings)
    _state.update(store=store, settings=settings, landing=landing,
                  factory=AccountFactory(store, landing, settings), assistant_model=build_model(settings))
    mcp_server.bind(store, build_model(settings))


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
    return JSONResponse(status_code=exc.status_code, content=detail)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"code": "validation_error", "message": "request body is invalid"})


@app.get("/health/live", tags=["health"], summary="Liveness probe")
def live() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"], summary="Readiness probe")
def ready() -> dict[str, Any]:
    settings = get_settings()
    return {"status": "ok", "landing_zone": settings.landing_zone, "store": "postgres" if settings.database_url else "memory"}


@app.post("/v1/account-requests", response_model=AccountRequestOut, status_code=201, tags=["account requests"],
          summary="A team lead requests an account for the team and cost centre",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def create_request(body: RequestIn, requester_id: str = Depends(get_requester_id)) -> AccountRequestOut:
    result = _state["factory"].request(requester_id, body.team_id, body.cost_centre)
    if result.get("status") == "denied":
        raise HTTPException(status_code=403, detail={"code": "denied", "message": result["error"]})
    if result.get("status") == "rejected":
        raise HTTPException(status_code=422, detail={"code": "invalid_request", "message": result["error"]})
    return _req_out(result)


@app.post("/v1/account-requests/{request_id}/approve", response_model=AccountRequestOut, tags=["account requests"],
          summary="A platform engineer approves the request",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 404: {"model": ErrorOut}})
def approve(request_id: str, approver_id: str = Depends(get_approver_id)) -> AccountRequestOut:
    if get_store().get("account_request", request_id) is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "request not found"})
    return _req_out(_state["factory"].approve(request_id, approver_id))


@app.post("/v1/account-requests/{request_id}/provision", response_model=ProvisionOut, tags=["account requests"],
          summary="Run the factory workflow on an approved request",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 404: {"model": ErrorOut},
                     409: {"model": ErrorOut}, 500: {"model": ErrorOut}})
def provision(request_id: str, requester_id: str = Depends(get_requester_id)) -> ProvisionOut:
    record = get_store().get("account_request", request_id)
    if record is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "request not found"})
    if record["requester_id"] != requester_id:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "request not found"})
    result = _state["factory"].provision(request_id)
    if result["status"] == "denied":
        raise HTTPException(status_code=403, detail={"code": "denied", "message": result.get("error", "denied")})
    if result["status"] == "awaiting_approval":
        raise HTTPException(status_code=409, detail={"code": "approval_required", "message": "a platform engineer must approve first"})
    if result["status"] == "rejected":
        raise HTTPException(status_code=422, detail={"code": "invalid_request", "message": result.get("error", "rejected")})
    if result["status"] == "failed":
        raise HTTPException(status_code=500, detail={"code": "guardrails_missing", "message": f"missing: {result['missing']}"})
    return ProvisionOut(status=result["status"], account_id=result.get("account_id"), missing=result.get("missing", []),
                        trace=result.get("trace", []), elapsed_min=result.get("elapsed_min"))


@app.get("/v1/account-requests/{request_id}", response_model=AccountRequestOut, tags=["account requests"],
         summary="One account request", responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 404: {"model": ErrorOut}})
def get_request(request_id: str, requester_id: str = Depends(get_requester_id)) -> AccountRequestOut:
    record = get_store().get("account_request", request_id)
    if record is None or record["requester_id"] != requester_id:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "request not found"})
    return _req_out(record)


@app.get("/v1/accounts", response_model=list[AccountOut], tags=["accounts"], summary="The account inventory",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def accounts(requester_id: str = Depends(get_requester_id)) -> list[AccountOut]:
    return [_account(item) for item in get_store().list("inventory")]


@app.get("/v1/accounts/{account_id}", response_model=AccountOut, tags=["accounts"], summary="One account and its guardrails",
         responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 404: {"model": ErrorOut}})
def account(account_id: str, requester_id: str = Depends(get_requester_id)) -> AccountOut:
    item = get_store().get("inventory", account_id)
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "account not found"})
    return _account(item)


def _account(item: dict[str, Any]) -> AccountOut:
    observed = sorted(_state["landing"].observed_guardrails(item["id"]))
    return AccountOut(id=item["id"], team_id=item["team_id"], cost_centre=item["cost_centre"], tags=item["tags"],
                      observed_guardrails=observed)


@app.post("/v1/drift-scans", response_model=ScanOut, status_code=201, tags=["guardrails"],
          summary="Scan every inventory account for missing guardrails",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}})
def drift_scan(requester_id: str = Depends(get_requester_id)) -> ScanOut:
    store = get_store()
    accounts_ids = [item["id"] for item in store.list("inventory")]
    previous = sorted(store.list("drift_report"), key=lambda r: r["at"])
    last = dt.datetime.fromisoformat(previous[-1]["at"]) if previous else None
    report = factory_tools.scan_drift(_state["landing"], store, accounts_ids, dt.datetime.now(dt.UTC), last,
                                      _state["settings"].drift_scan_hours)
    return ScanOut(id=report["id"], at=report["at"], accounts_checked=report["accounts_checked"],
                   drift=report["drift"], scan_interval_hours=report["scan_interval_hours"], within_24h=report["within_24h"])


@app.post("/v1/assistant/questions", response_model=AnswerOut, tags=["assistant"],
          summary="Ask the read-only landing-zone assistant",
          responses={401: {"model": ErrorOut}, 403: {"model": ErrorOut}, 422: {"model": ErrorOut}})
def ask(body: QuestionIn, requester_id: str = Depends(get_requester_id)) -> AnswerOut:
    answer = LandingZoneAssistant(get_store(), _state["assistant_model"]).ask(body.question)
    return AnswerOut(kind=answer.kind, text=answer.text, citation=answer.citation)
