import os
from collections.abc import AsyncGenerator
from uuid import uuid4

import pytest
import pytest_asyncio
from phaseflow import store
from phaseflow.schemas import (
    Actor,
    ApprovalSignal,
    InstanceCreate,
    RuleResult,
    TransitionCreate,
    TransitionRequest,
    WorkflowCreate,
)
from phaseflow.store import PhaseflowError, session_scope
from sqlalchemy import text

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_PG_CONTRACT") != "1",
    reason="requires the loopback Postgres contract database",
)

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
    yield
    from db.engine import dispose_engine

    await dispose_engine()


async def make_workflow(actor: Actor, *, approval: bool = True):
    workflow = await store.create_workflow(
        WorkflowCreate(
            name=f"Approval {uuid4()}",
            phases=["draft", "review", "approved"],
            initial_phase="draft",
            transitions=[
                TransitionCreate(
                    name="submit",
                    from_phase="draft",
                    to_phase="review",
                    requires_approval=approval,
                ),
                TransitionCreate(
                    name="complete", from_phase="review", to_phase="approved"
                ),
            ],
        ),
        actor,
    )
    transition = workflow.transitions[0]
    rule = await store.create_rule(transition.id, RULE, True, actor)
    instance = await store.create_instance(
        workflow.id,
        InstanceCreate(name="Example", data={"amount": 50}),
        actor,
    )
    return workflow, transition, rule, instance


async def test_admin_bootstrap_and_full_approval_flow() -> None:
    admin = Actor(id="admin-1", email="admin@example.com")
    other = Actor(id="user-2", email="user@example.com")
    assert await store.ensure_admin(admin) is True
    assert await store.ensure_admin(other) is False
    workflow, transition, rule, instance = await make_workflow(admin)
    request = TransitionRequest(
        request_id=uuid4(), transition_id=transition.id, input={"source": "test"}
    )
    run, created = await store.create_transition_run(instance.id, request, admin)
    assert created is True
    assert run.status == "pending"
    assert run.rule_version_id == rule.id
    duplicate, created = await store.create_transition_run(instance.id, request, admin)
    assert created is False
    assert duplicate.id == run.id
    with pytest.raises(PhaseflowError, match="different transition"):
        await store.create_transition_run(
            instance.id,
            TransitionRequest(
                request_id=request.request_id,
                transition_id=transition.id,
                input={"source": "other"},
            ),
            admin,
        )
    loaded = await store.load_run(run.id)
    assert loaded.context is not None
    assert loaded.context.data == {"amount": 50}
    assert loaded.context.rule_source == RULE
    assert await store.mark_awaiting_approval(run.id) is None
    assert (await store.get_run(run.id)).status == "awaiting_approval"
    approval = ApprovalSignal(
        decision="approve", reason="looks good", approved_by=admin.id
    )
    evaluation = RuleResult(
        allowed=True,
        reason="within limit",
        patch={"evaluated": True},
        next_phase="review",
    )
    result = await store.apply_transition(run.id, evaluation, approval)
    assert result.status == "succeeded"
    updated = await store.get_instance(instance.id)
    assert updated.current_phase == "review"
    assert updated.version == 2
    assert updated.data == {"amount": 50, "evaluated": True}
    assert (await store.get_run(run.id)).approved_by == admin.id
    retry = await store.apply_transition(run.id, evaluation, approval)
    assert retry.status == "succeeded"
    assert (await store.get_instance(instance.id)).version == 2
    actions = {event.action for event in await store.list_audit_events(instance.id)}
    assert {
        "instance_created",
        "transition_requested",
        "rule_started",
        "approval_requested",
        "transition_succeeded",
    } <= actions
    assert (await store.get_workflow(workflow.id)).transitions[
        0
    ].active_rule_id == rule.id


async def test_run_keeps_the_original_rule_version_and_data_snapshot() -> None:
    admin = Actor(id="admin-1")
    assert await store.ensure_admin(admin)
    _, transition, _, instance = await make_workflow(admin)
    request = TransitionRequest(request_id=uuid4(), transition_id=transition.id)
    run, _ = await store.create_transition_run(instance.id, request, admin)
    replacement = RULE.replace("within limit", "replacement")
    await store.create_rule(transition.id, replacement, True, admin)
    async with session_scope() as session:
        from db.models.phaseflow_instance import PhaseflowInstance

        current = await session.get(PhaseflowInstance, instance.id)
        assert current is not None
        current.data = {"amount": 999}
        current.version += 1
    loaded = await store.load_run(run.id)
    assert loaded.context is not None
    assert loaded.context.rule_source == RULE
    assert loaded.context.data == {"amount": 50}
    result = await store.apply_transition(
        run.id,
        RuleResult(allowed=True, next_phase="review"),
    )
    assert result.status == "failed"
    assert "changed" in (result.reason or "")


async def test_denied_and_invalid_next_phase_do_not_change_the_instance() -> None:
    admin = Actor(id="admin-1")
    assert await store.ensure_admin(admin)
    _, transition, _, instance = await make_workflow(admin)
    denied_run, _ = await store.create_transition_run(
        instance.id,
        TransitionRequest(request_id=uuid4(), transition_id=transition.id),
        admin,
    )
    await store.load_run(denied_run.id)
    denied = await store.finish_run(
        denied_run.id,
        "denied",
        "above limit",
        {"allowed": False},
    )
    assert denied.status == "denied"
    assert (await store.get_instance(instance.id)).current_phase == "draft"
    other_run, _ = await store.create_transition_run(
        instance.id,
        TransitionRequest(request_id=uuid4(), transition_id=transition.id),
        admin,
    )
    await store.load_run(other_run.id)
    invalid = await store.apply_transition(
        other_run.id,
        RuleResult(allowed=True, next_phase="approved"),
    )
    assert invalid.status == "failed"
    assert "invalid next phase" in (invalid.reason or "")
    assert (await store.get_instance(instance.id)).version == 1


async def test_completed_instance_and_rule_activation() -> None:
    admin = Actor(id="admin-1")
    assert await store.ensure_admin(admin)
    workflow, transition, first_rule, instance = await make_workflow(
        admin, approval=False
    )
    second_rule = await store.create_rule(
        transition.id, RULE.replace("within limit", "second"), False, admin
    )
    assert second_rule.is_active is False
    activated = await store.activate_rule(second_rule.id, admin)
    assert activated.is_active is True
    assert (await store.get_workflow(workflow.id)).transitions[
        0
    ].active_rule_id == second_rule.id
    assert first_rule.id != second_rule.id
    run, _ = await store.create_transition_run(
        instance.id,
        TransitionRequest(request_id=uuid4(), transition_id=transition.id),
        admin,
    )
    await store.load_run(run.id)
    result = await store.apply_transition(
        run.id, RuleResult(allowed=True, next_phase="review")
    )
    assert result.status == "succeeded"
    complete_transition = workflow.transitions[1]
    await store.create_rule(
        complete_transition.id, RULE.replace("review", "approved"), True, admin
    )
    complete_run, _ = await store.create_transition_run(
        instance.id,
        TransitionRequest(request_id=uuid4(), transition_id=complete_transition.id),
        admin,
    )
    await store.load_run(complete_run.id)
    completed = await store.apply_transition(
        complete_run.id, RuleResult(allowed=True, next_phase="approved")
    )
    assert completed.status == "succeeded"
    assert (await store.get_instance(instance.id)).status == "completed"
