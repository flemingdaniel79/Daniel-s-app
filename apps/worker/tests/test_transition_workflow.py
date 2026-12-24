import asyncio
import os
from collections.abc import AsyncGenerator, Callable
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio
import worker.phaseflow.activities as activities_module
from db.engine import dispose_engine
from mistralai.workflows.testing import create_test_worker
from phaseflow import store
from phaseflow.schemas import (
    Actor,
    InstanceCreate,
    TransitionCreate,
    TransitionRequest,
    TransitionWorkflowInput,
    WorkflowCreate,
)
from phaseflow.store import session_scope
from sqlalchemy import text
from temporalio.testing import WorkflowEnvironment
from worker.phaseflow.activities import (
    apply_transition_run,
    evaluate_transition_rule,
    finish_transition,
    load_transition_run,
    mark_transition_awaiting_approval,
)
from worker.workflows.transition import PhaseflowTransitionWorkflow

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_PG_CONTRACT") != "1",
    reason="requires the loopback Postgres contract database",
)

EXECUTION_TIMEOUT = timedelta(seconds=10)
ACTIVITIES: list[Callable[..., Any]] = [
    load_transition_run,
    evaluate_transition_rule,
    mark_transition_awaiting_approval,
    finish_transition,
    apply_transition_run,
]
RULE = """def evaluate(context):
    if context["data"]["amount"] < 100:
        return {"allowed": True, "reason": "within limit", "patch": {"evaluated": True}, "next_phase": "review"}
    return {"allowed": False, "reason": "above limit", "patch": {}, "next_phase": None}
"""


@pytest_asyncio.fixture(autouse=True)
async def clean_database() -> AsyncGenerator[None]:
    async with session_scope() as session:
        await session.execute(
            text(
                "TRUNCATE phaseflow_audit_events, phaseflow_runs, phaseflow_rules, "
                "phaseflow_instances, phaseflow_transitions, phaseflow_workflows, phaseflow_admins CASCADE"
            )
        )
    await dispose_engine()
    yield
    await dispose_engine()


async def make_run(*, approval: bool, amount: int = 50) -> tuple[Actor, str, str]:
    admin = Actor(id="admin-1")
    await store.ensure_admin(admin)
    workflow = await store.create_workflow(
        WorkflowCreate(
            name=f"Workflow {uuid4()}",
            phases=["draft", "review"],
            initial_phase="draft",
            transitions=[
                TransitionCreate(
                    name="submit",
                    from_phase="draft",
                    to_phase="review",
                    requires_approval=approval,
                )
            ],
        ),
        admin,
    )
    transition = workflow.transitions[0]
    await store.create_rule(transition.id, RULE, True, admin)
    instance = await store.create_instance(
        workflow.id,
        InstanceCreate(name="Example", data={"amount": amount}),
        admin,
    )
    run, _ = await store.create_transition_run(
        instance.id,
        TransitionRequest(request_id=uuid4(), transition_id=transition.id),
        admin,
    )
    return admin, run.id, instance.id


async def test_transition_without_approval(temporal_env: WorkflowEnvironment) -> None:
    _, run_id, instance_id = await make_run(approval=False)
    async with create_test_worker(
        temporal_env,
        workflows=[PhaseflowTransitionWorkflow],
        activities=ACTIVITIES,
    ):
        handle = await temporal_env.client.start_workflow(
            "phaseflow_transition",
            TransitionWorkflowInput(run_id=run_id).model_dump(mode="json"),
            id=f"test-{run_id}",
            task_queue="test-task-queue",
            execution_timeout=EXECUTION_TIMEOUT,
        )
        result = await asyncio.wait_for(handle.result(), timeout=15)
    assert result["status"] == "succeeded"
    instance = await store.get_instance(instance_id)
    assert instance.current_phase == "review"
    assert instance.data == {"amount": 50, "evaluated": True}


async def test_transition_waits_for_approval_signal(
    temporal_env: WorkflowEnvironment,
) -> None:
    admin, run_id, instance_id = await make_run(approval=True)
    async with create_test_worker(
        temporal_env,
        workflows=[PhaseflowTransitionWorkflow],
        activities=ACTIVITIES,
    ):
        handle = await temporal_env.client.start_workflow(
            "phaseflow_transition",
            TransitionWorkflowInput(run_id=run_id).model_dump(mode="json"),
            id=f"test-{run_id}",
            task_queue="test-task-queue",
            execution_timeout=EXECUTION_TIMEOUT,
        )
        for _ in range(100):
            if (await store.get_run(run_id)).status == "awaiting_approval":
                break
            await asyncio.sleep(0.05)
        else:
            pytest.fail("Workflow did not reach awaiting_approval")
        await handle.signal(
            "approval",
            {"decision": "approve", "reason": "looks good", "approved_by": admin.id},
        )
        result = await asyncio.wait_for(handle.result(), timeout=15)
    assert result["status"] == "succeeded"
    assert (await store.get_run(run_id)).approved_by == admin.id
    assert (await store.get_instance(instance_id)).current_phase == "review"


async def test_denied_rule_preserves_the_phase(
    temporal_env: WorkflowEnvironment,
) -> None:
    _, run_id, instance_id = await make_run(approval=False, amount=150)
    async with create_test_worker(
        temporal_env,
        workflows=[PhaseflowTransitionWorkflow],
        activities=ACTIVITIES,
    ):
        handle = await temporal_env.client.start_workflow(
            "phaseflow_transition",
            TransitionWorkflowInput(run_id=run_id).model_dump(mode="json"),
            id=f"test-{run_id}",
            task_queue="test-task-queue",
            execution_timeout=EXECUTION_TIMEOUT,
        )
        result = await asyncio.wait_for(handle.result(), timeout=15)
    assert result["status"] == "denied"
    assert result["reason"] == "above limit"
    assert (await store.get_instance(instance_id)).current_phase == "draft"


async def test_rejection_signal_preserves_the_phase(
    temporal_env: WorkflowEnvironment,
) -> None:
    admin, run_id, instance_id = await make_run(approval=True)
    async with create_test_worker(
        temporal_env,
        workflows=[PhaseflowTransitionWorkflow],
        activities=ACTIVITIES,
    ):
        handle = await temporal_env.client.start_workflow(
            "phaseflow_transition",
            TransitionWorkflowInput(run_id=run_id).model_dump(mode="json"),
            id=f"test-{run_id}",
            task_queue="test-task-queue",
            execution_timeout=EXECUTION_TIMEOUT,
        )
        for _ in range(100):
            if (await store.get_run(run_id)).status == "awaiting_approval":
                break
            await asyncio.sleep(0.05)
        else:
            pytest.fail("Workflow did not reach awaiting_approval")
        await handle.signal(
            "approval",
            {"decision": "reject", "reason": "not ready", "approved_by": admin.id},
        )
        result = await asyncio.wait_for(handle.result(), timeout=15)
    assert result["status"] == "rejected"
    assert result["reason"] == "not ready"
    assert (await store.get_instance(instance_id)).current_phase == "draft"


async def test_unexpected_activity_error_marks_the_run_failed(
    temporal_env: WorkflowEnvironment,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, run_id, instance_id = await make_run(approval=False)

    def fail_evaluation(*args: object, **kwargs: object) -> None:
        raise RuntimeError("sensitive detail")

    monkeypatch.setattr(activities_module, "execute_rule", fail_evaluation)
    async with create_test_worker(
        temporal_env,
        workflows=[PhaseflowTransitionWorkflow],
        activities=ACTIVITIES,
    ):
        handle = await temporal_env.client.start_workflow(
            "phaseflow_transition",
            TransitionWorkflowInput(run_id=run_id).model_dump(mode="json"),
            id=f"test-{run_id}",
            task_queue="test-task-queue",
            execution_timeout=EXECUTION_TIMEOUT,
        )
        result = await asyncio.wait_for(handle.result(), timeout=15)
    assert result["status"] == "failed"
    assert result["reason"] == "Transition workflow failed"
    assert result["result"] == {"error_type": "ActivityError"}
    assert (await store.get_instance(instance_id)).current_phase == "draft"
