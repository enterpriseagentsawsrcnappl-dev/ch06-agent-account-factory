"""Tools for the account factory and the landing-zone assistant. Plain Python, used by the workflow,
the REST API and the MCP server. Each tool declares its permission in TOOL_PERMISSIONS.

The landing-zone adapter sits behind a small interface. SimulatedLandingZone is the offline default and
keeps state in the store. AwsLandingZone calls Service Catalog only when FACTORY_LANDING_ZONE=aws; tests
never use it, and the operations it does not implement fail loudly.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any, Protocol

from app.config import Settings
from app.seed import REQUIRED_GUARDRAILS
from app.store import Store

TOOL_PERMISSIONS = {
    "validate_request": "factory:read",
    "provision_account": "landing:write",
    "apply_guardrails": "landing:write",
    "enable_invocation_logging": "landing:write",
    "register_inventory": "inventory:write",
    "verify_guardrails": "guardrail:read",
    "scan_drift": "guardrail:read",
    "search_docs": "docs:read",
}
ALL_SCOPES = frozenset(TOOL_PERMISSIONS.values())
DRIFT_WINDOW_HOURS = 24
STOPWORDS = {"the", "and", "for", "are", "how", "what", "does", "can", "is", "a", "an", "to", "of", "my", "do", "i", "we", "which", "who", "when", "where", "should", "use", "it"}


class LandingZone(Protocol):
    name: str

    def provision_account(self, team_id: str, cost_centre: str) -> str: ...
    def apply_guardrails(self, account_id: str) -> None: ...
    def enable_invocation_logging(self, account_id: str) -> None: ...
    def observed_guardrails(self, account_id: str) -> set[str]: ...


class SimulatedLandingZone:
    """In-memory landing zone used offline. Every state change is written to the store."""

    name = "simulated-landing-zone-v1"

    def __init__(self, store: Store) -> None:
        self._store = store

    def _state(self, account_id: str) -> dict[str, Any]:
        return self._store.get("lz_state", account_id) or {"id": account_id, "guardrails": [], "logging": False}

    def provision_account(self, team_id: str, cost_centre: str) -> str:
        number = len(self._store.list("lz_state")) + 1
        account_id = f"ACC-LZ-{number:04d}"
        self._store.put("lz_state", {"id": account_id, "team_id": team_id, "cost_centre": cost_centre, "guardrails": [], "logging": False})
        return account_id

    def apply_guardrails(self, account_id: str) -> None:
        state = self._state(account_id)
        state["guardrails"] = sorted(set(state["guardrails"]) | {g for g in REQUIRED_GUARDRAILS if g != "bedrock:invocation-logging-on"})
        self._store.put("lz_state", state)

    def enable_invocation_logging(self, account_id: str) -> None:
        state = self._state(account_id)
        state["logging"] = True
        self._store.put("lz_state", state)

    def observed_guardrails(self, account_id: str) -> set[str]:
        state = self._state(account_id)
        return set(state["guardrails"]) | ({"bedrock:invocation-logging-on"} if state["logging"] else set())

    def remove_guardrail(self, account_id: str, guardrail: str) -> None:
        """Simulates an out-of-band change, used by the drift tests."""
        state = self._state(account_id)
        state["guardrails"] = [g for g in state["guardrails"] if g != guardrail]
        self._store.put("lz_state", state)


class AwsLandingZone:
    """Service Catalog account product. Only provisioning is implemented; the other steps are not
    exercised and raise, so a run fails rather than reporting a false success."""

    name = "aws-service-catalog"

    def __init__(self, settings: Settings) -> None:
        import boto3

        self._client = boto3.client("servicecatalog", region_name=settings.aws_region)
        self._product = settings.service_catalog_product_id

    def provision_account(self, team_id: str, cost_centre: str) -> str:
        resp = self._client.provision_product(ProductId=self._product, ProvisionedProductName=f"agent-{team_id.lower()}",
                                              ProvisioningArtifactName="standard")
        return resp["RecordDetail"]["RecordId"]

    def apply_guardrails(self, account_id: str) -> None:
        raise NotImplementedError("guardrail apply is not implemented for the AWS landing zone")

    def enable_invocation_logging(self, account_id: str) -> None:
        raise NotImplementedError("invocation logging is not implemented for the AWS landing zone")

    def observed_guardrails(self, account_id: str) -> set[str]:
        raise NotImplementedError("guardrail observation is not implemented for the AWS landing zone")


def build_landing_zone(store: Store, settings: Settings) -> LandingZone:
    return AwsLandingZone(settings) if settings.landing_zone == "aws" else SimulatedLandingZone(store)


def get_team(store: Store, team_id: str) -> dict[str, Any] | None:
    team = store.get("team", team_id)
    return team if team and team.get("status") == "active" else None


def validate_request(store: Store, requester_id: str, team_id: str, cost_centre: str) -> dict[str, Any]:
    """Deny by default: only the team's lead may request, and only for one of the team's cost centres."""
    team = get_team(store, team_id)
    if team is None:
        raise PermissionError("team is not active")
    if team["lead_id"] != requester_id:
        raise PermissionError("only the team lead can request an account")
    if not cost_centre or cost_centre not in team["cost_centres"]:
        raise ValueError("cost centre is required and must belong to the team")
    return team


def verify_guardrails(observed: set[str]) -> list[str]:
    """Automated guardrail check: returns the required guardrails that are missing."""
    return sorted(g for g in REQUIRED_GUARDRAILS if g not in observed)


def scan_drift(landing: LandingZone, store: Store, account_ids: list[str], now: dt.datetime,
               last_scan: dt.datetime | None, interval_hours: int) -> dict[str, Any]:
    drift = {acc: verify_guardrails(landing.observed_guardrails(acc)) for acc in account_ids}
    report = {"id": f"scan-{now.strftime('%Y%m%dT%H%M')}", "at": now.isoformat(),
              "drift": {k: v for k, v in drift.items() if v}, "accounts_checked": len(account_ids),
              "scan_interval_hours": interval_hours,
              "within_24h": interval_hours <= DRIFT_WINDOW_HOURS and (last_scan is None or now - last_scan <= dt.timedelta(hours=DRIFT_WINDOW_HOURS))}
    store.put("drift_report", report)
    return report


def register_inventory(store: Store, account_id: str, team_id: str, cost_centre: str) -> dict[str, Any]:
    return store.put("inventory", {"id": account_id, "team_id": team_id, "cost_centre": cost_centre,
                                   "tags": {"team": team_id, "cost_centre": cost_centre, "managed_by": "account-factory"}})


def search_docs(store: Store, question: str) -> tuple[dict[str, Any] | None, int]:
    words = {w for w in re.findall(r"[a-z]+", question.lower()) if len(w) > 2 and w not in STOPWORDS}
    best, best_score = None, 0
    for doc in sorted(store.list("lz_doc"), key=lambda d: d["id"]):
        score = len(words & set(re.findall(r"[a-z]+", (doc["title"] + " " + doc["text"]).lower())))
        if score > best_score:
            best, best_score = doc, score
    return best, best_score
