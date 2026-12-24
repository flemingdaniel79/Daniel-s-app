import asyncio
import logging
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import api.security as security_module
import httpx2
import pytest
from api.routers.api.v1 import instances as instances_module
from api.routers.api.v1 import runs as runs_module
from api.security import require_user
from conftest import build_app
from fastapi import HTTPException
from fastapi.testclient import TestClient
from mistralai.client.errors import MistralError
from phaseflow import store
from phaseflow.schemas import Actor, RunResponse, WorkflowResponse
from phaseflow.store import PhaseflowError
from utils.mistral import MistralNotConfiguredError

ADMIN = Actor(id="admin-1", email="admin@example.com", is_admin=True)
NOW = datetime.now(UTC)


def make_client(user: Actor = ADMIN) -> TestClient:
    app = build_app()
    app.dependency_overrides[require_user] = lambda: user
    return TestClient(app)


def workflow_response() -> WorkflowResponse:
    return WorkflowResponse(
        id="workflow-1",
        name="Approval",
        phases=["draft", "review"],
        initial_phase="draft",
        created_by=ADMIN.id,
        created_at=NOW,
    )


def run_response(status: str = "pending") -> RunResponse:
    return RunResponse(
        id=str(uuid4()),
        instance_id="instance-1",
        transition_id="transition-1",
        rule_version_id="rule-1",
        workflow_execution_id="execution-1",
        instance_version=1,
        from_phase="draft",
        requested_phase="review",
        status=status,
        requested_by=ADMIN.id,
        input={},
        result={},
        created_at=NOW,
        updated_at=NOW,
    )


def test_me_and_admin_guard() -> None:
    client = make_client()
    response = client.get("/api/v1/me")
    assert response.status_code == 200
    assert response.json()["is_admin"] is True
    nonadmin = make_client(Actor(id="user-2"))
    assert nonadmin.post("/api/v1/workflows", json={}).status_code == 403


def test_missing_caller_configuration_is_logged_without_credentials(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(*, require_caller: bool) -> None:
        assert require_caller
        raise MistralNotConfiguredError("No caller credential provider")

    monkeypatch.setattr(security_module, "caller_mistral_client", fail)
    with caplog.at_level(logging.WARNING, logger=security_module.__name__):
        with pytest.raises(HTTPException) as caught:
            asyncio.run(security_module.require_user())
    assert caught.value.status_code == 401
    assert "No caller credential provider" in caplog.text


def test_identity_error_logs_only_type_and_status(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    raw = httpx2.Response(
        403,
        text="sensitive response body",
        request=httpx2.Request("GET", "https://example.com"),
    )
    error = MistralError("sensitive error message", raw, "sensitive response body")

    def fail(*, require_caller: bool) -> None:
        assert require_caller
        raise error

    monkeypatch.setattr(security_module, "caller_mistral_client", fail)
    with caplog.at_level(logging.WARNING, logger=security_module.__name__):
        with pytest.raises(HTTPException) as caught:
            asyncio.run(security_module.require_user())
    assert caught.value.status_code == 401
    assert "error_type=MistralError status_code=403" in caplog.text
    assert "sensitive" not in caplog.text


def test_require_user_sends_both_identity_credential_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    class Users:
        async def get_identity_async(
            self,
            *,
            security: dict[str, str],
            http_headers: dict[str, str],
            timeout_ms: int,
        ) -> SimpleNamespace:
            captured.update(
                security=security, http_headers=http_headers, timeout_ms=timeout_ms
            )
            return SimpleNamespace(
                id="user-1",
                email="user@example.com",
                first_name="Test",
                last_name="User",
            )

    client = SimpleNamespace(beta=SimpleNamespace(users=Users()))

    def get_client(*, require_caller: bool) -> SimpleNamespace:
        assert require_caller
        return client

    async def ensure(actor: Actor) -> bool:
        assert actor.id == "user-1"
        return True

    monkeypatch.setattr(security_module, "caller_mistral_client", get_client)
    monkeypatch.setattr(security_module, "serving_token", lambda: "test-token")
    monkeypatch.setattr(security_module, "ensure_admin", ensure)
    actor = asyncio.run(security_module.require_user())
    assert actor.id == "user-1"
    assert actor.is_admin is True
    assert captured == {
        "security": {"bearer_user_context_auth": "test-token"},
        "http_headers": {"x-api-key": "test-token"},
        "timeout_ms": 5000,
    }


def test_workflow_creation_uses_the_admin_store(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def create(input: object, actor: Actor) -> WorkflowResponse:
        assert actor == ADMIN
        return workflow_response()

    monkeypatch.setattr(store, "create_workflow", create)
    response = make_client().post(
        "/api/v1/workflows",
        json={
            "name": "Approval",
            "phases": ["draft", "review"],
            "initial_phase": "draft",
            "transitions": [
                {"name": "submit", "from_phase": "draft", "to_phase": "review"}
            ],
        },
    )
    assert response.status_code == 201
    assert response.json()["name"] == "Approval"


def test_rule_test_returns_validation_and_execution_results() -> None:
    client = make_client()
    valid = client.post(
        "/api/v1/rules/test",
        json={
            "source": 'def evaluate(context):\n    return {"allowed": context["ok"]}\n',
            "context": {"ok": True},
        },
    )
    assert valid.status_code == 200
    assert valid.json()["valid"] is True
    assert valid.json()["result"]["allowed"] is True
    invalid = client.post(
        "/api/v1/rules/test",
        json={"source": "import os\n", "context": {}},
    )
    assert invalid.status_code == 200
    assert invalid.json()["valid"] is False


def test_transition_start_is_not_repeated_for_an_idempotent_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = run_response()
    calls: list[bool] = []

    async def create(
        instance_id: str, input: object, actor: Actor
    ) -> tuple[RunResponse, bool]:
        created = not calls
        calls.append(created)
        return run, created

    starts: list[str] = []

    async def start(*args: object, **kwargs: object) -> None:
        execution_id = kwargs["execution_id"]
        assert isinstance(execution_id, str)
        starts.append(execution_id)

    monkeypatch.setattr(store, "create_transition_run", create)
    monkeypatch.setattr(instances_module, "start_workflow", start)
    client = make_client()
    body = {"request_id": str(uuid4()), "transition_id": "transition-1", "input": {}}
    first = client.post("/api/v1/instances/instance-1/transitions", json=body)
    second = client.post("/api/v1/instances/instance-1/transitions", json=body)
    assert first.status_code == 202
    assert second.status_code == 202
    assert starts == [run.id]


def test_approval_sends_the_durable_signal(monkeypatch: pytest.MonkeyPatch) -> None:
    run = run_response("awaiting_approval")
    signals: list[dict[str, Any]] = []

    async def get_run(run_id: str) -> RunResponse:
        return run

    async def record(run_id: str, approval: object) -> None:
        return None

    class Executions:
        async def signal_workflow_execution_async(self, **kwargs: object) -> None:
            signals.append(kwargs)

    client_with_executions = SimpleNamespace(
        workflows=SimpleNamespace(executions=Executions())
    )

    async def get_client() -> SimpleNamespace:
        return client_with_executions

    monkeypatch.setattr(store, "get_run", get_run)
    monkeypatch.setattr(store, "record_approval_signal", record)
    monkeypatch.setattr(runs_module, "get_client", get_client)
    response = make_client().post(
        f"/api/v1/runs/{run.id}/approval",
        json={"decision": "approve", "reason": "looks good"},
    )
    assert response.status_code == 200
    assert signals[0]["execution_id"] == "execution-1"
    assert signals[0]["name"] == "approval"
    assert signals[0]["input"]["decision"] == "approve"


def test_domain_errors_use_their_http_status(monkeypatch: pytest.MonkeyPatch) -> None:
    async def missing(workflow_id: str) -> WorkflowResponse:
        raise PhaseflowError(404, "Workflow not found")

    monkeypatch.setattr(store, "get_workflow", missing)
    response = make_client().get("/api/v1/workflows/missing")
    assert response.status_code == 404
    assert response.json() == {"detail": "Workflow not found"}
