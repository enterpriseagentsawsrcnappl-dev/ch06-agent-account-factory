H_LEAD = {"X-Requester-Id": "LEAD-01"}
H_PE = {"X-Approver-Id": "PE-01"}


def test_health_live(client):
    assert client.get("/health/live").json() == {"status": "ok"}


def test_request_needs_a_verified_team_lead(client):
    assert client.post("/v1/account-requests", json={"team_id": "TEAM-CLAIMS", "cost_centre": "CC-4100"}).status_code == 401
    r = client.post("/v1/account-requests", json={"team_id": "TEAM-CLAIMS", "cost_centre": "CC-4100"}, headers={"X-Requester-Id": "NOBODY"})
    assert r.status_code == 403


def test_request_without_cost_centre_is_422(client):
    r = client.post("/v1/account-requests", json={"team_id": "TEAM-CLAIMS", "cost_centre": ""}, headers=H_LEAD)
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    r = client.post("/v1/account-requests", json={"team_id": "TEAM-CLAIMS", "cost_centre": "CC-9999"}, headers=H_LEAD)
    assert r.status_code == 422 and r.json()["code"] == "invalid_request"


def test_provision_before_approval_is_409(client):
    req = client.post("/v1/account-requests", json={"team_id": "TEAM-CLAIMS", "cost_centre": "CC-4100"}, headers=H_LEAD).json()
    r = client.post(f"/v1/account-requests/{req['id']}/provision", headers=H_LEAD)
    assert r.status_code == 409 and r.json()["code"] == "approval_required"


def test_approve_then_provision_returns_ready_and_account_detail(client):
    req = client.post("/v1/account-requests", json={"team_id": "TEAM-CLAIMS", "cost_centre": "CC-4100"}, headers=H_LEAD).json()
    assert client.post(f"/v1/account-requests/{req['id']}/approve", headers={"X-Approver-Id": "LEAD-01"}).status_code == 403
    approved = client.post(f"/v1/account-requests/{req['id']}/approve", headers=H_PE).json()
    assert approved["approved_by"] == "PE-01"
    done = client.post(f"/v1/account-requests/{req['id']}/provision", headers=H_LEAD).json()
    assert done["status"] == "ready" and done["elapsed_min"] < 30
    detail = client.get(f"/v1/accounts/{done['account_id']}", headers=H_LEAD).json()
    assert detail["tags"]["cost_centre"] == "CC-4100" and "scp:require-cost-centre-tag" in detail["observed_guardrails"]


def test_other_leads_cannot_see_the_request(client):
    req = client.post("/v1/account-requests", json={"team_id": "TEAM-CLAIMS", "cost_centre": "CC-4100"}, headers=H_LEAD).json()
    assert client.get(f"/v1/account-requests/{req['id']}", headers={"X-Requester-Id": "LEAD-02"}).status_code == 404


def test_drift_scan_endpoint_runs(client):
    r = client.post("/v1/drift-scans", headers=H_LEAD)
    assert r.status_code == 201 and r.json()["scan_interval_hours"] <= 24


def test_assistant_endpoint_answers_with_citation(client):
    r = client.post("/v1/assistant/questions", json={"question": "Which tags must every resource carry?"}, headers=H_LEAD)
    assert r.json()["citation"] == "LZ-05"


def test_assistant_question_is_validated(client):
    assert client.post("/v1/assistant/questions", json={"question": "hi"}, headers=H_LEAD).status_code == 422


def test_openapi_documents_every_route(client):
    spec = client.get("/openapi.json").json()
    for path in ("/v1/account-requests", "/v1/account-requests/{request_id}/approve", "/v1/account-requests/{request_id}/provision",
                 "/v1/accounts", "/v1/drift-scans", "/v1/assistant/questions"):
        operation = next(iter(spec["paths"][path].values()))
        assert "summary" in operation and operation.get("tags")
