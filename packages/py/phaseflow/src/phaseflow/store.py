import hashlib
import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from db.engine import get_session_maker
from db.models.phaseflow_admin import PhaseflowAdmin
from db.models.phaseflow_audit import PhaseflowAudit
from db.models.phaseflow_instance import PhaseflowInstance
from db.models.phaseflow_rule import PhaseflowRule
from db.models.phaseflow_run import PhaseflowRun
from db.models.phaseflow_transition import PhaseflowTransition
from db.models.phaseflow_workflow import PhaseflowWorkflow
from sqlalchemy import func, or_, text
from sqlalchemy.engine import ScalarResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from .rules import RuleValidationError, validate_source
from .schemas import (
    Actor,
    AdminCreate,
    AdminResponse,
    ApprovalSignal,
    AuditResponse,
    InstanceCreate,
    InstanceResponse,
    LoadedRun,
    RuleResponse,
    RuleResult,
    RunResponse,
    TransitionContext,
    TransitionRequest,
    TransitionResponse,
    TransitionWorkflowResult,
    WorkflowCreate,
    WorkflowResponse,
)

_TERMINAL_STATUSES = frozenset({"succeeded", "denied", "rejected", "failed"})
_ADMIN_LOCK_KEY = 741852963


class PhaseflowError(RuntimeError):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


@asynccontextmanager
async def session_scope() -> AsyncGenerator[AsyncSession]:
    async with get_session_maker()() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def _now() -> datetime:
    return datetime.now(UTC)


async def _scalars(session: AsyncSession, statement: Any) -> ScalarResult[Any]:
    return (await session.execute(statement)).scalars()


def _audit(
    session: AsyncSession,
    *,
    entity_type: str,
    entity_id: str,
    action: str,
    actor_id: str,
    details: dict[str, Any] | None = None,
) -> None:
    session.add(
        PhaseflowAudit(
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            actor_id=actor_id,
            details=details or {},
        )
    )


def _rule_response(rule: PhaseflowRule) -> RuleResponse:
    return RuleResponse(
        id=rule.id,
        transition_id=rule.transition_id,
        version=rule.version,
        source=rule.source,
        is_active=rule.is_active,
        created_by=rule.created_by,
        created_at=rule.created_at,
    )


def _instance_response(instance: PhaseflowInstance) -> InstanceResponse:
    return InstanceResponse(
        id=instance.id,
        workflow_id=instance.workflow_id,
        name=instance.name,
        current_phase=instance.current_phase,
        data=instance.data,
        status=instance.status,
        version=instance.version,
        created_by=instance.created_by,
        created_at=instance.created_at,
        updated_at=instance.updated_at,
    )


def _run_response(run: PhaseflowRun) -> RunResponse:
    return RunResponse(
        id=run.id,
        instance_id=run.instance_id,
        transition_id=run.transition_id,
        rule_version_id=run.rule_version_id,
        workflow_execution_id=run.workflow_execution_id,
        instance_version=run.instance_version,
        from_phase=run.from_phase,
        requested_phase=run.requested_phase,
        status=run.status,
        requested_by=run.requested_by,
        input=run.input_data,
        result=run.result,
        reason=run.reason,
        approved_by=run.approved_by,
        approved_at=run.approved_at,
        created_at=run.created_at,
        updated_at=run.updated_at,
    )


def _workflow_result(run: PhaseflowRun) -> TransitionWorkflowResult:
    return TransitionWorkflowResult(
        run_id=run.id,
        status=run.status,
        reason=run.reason,
        result=run.result,
    )


async def _workflow_response(
    session: AsyncSession, workflow: PhaseflowWorkflow
) -> WorkflowResponse:
    transitions = (
        await _scalars(
            session,
            select(PhaseflowTransition)
            .where(PhaseflowTransition.workflow_id == workflow.id)
            .order_by(col(PhaseflowTransition.created_at)),
        )
    ).all()
    transition_ids = [transition.id for transition in transitions]
    rules = (
        (
            await _scalars(
                session,
                select(PhaseflowRule)
                .where(col(PhaseflowRule.transition_id).in_(transition_ids))
                .order_by(col(PhaseflowRule.version)),
            )
        ).all()
        if transition_ids
        else []
    )
    rules_by_transition: dict[str, list[PhaseflowRule]] = {}
    for rule in rules:
        rules_by_transition.setdefault(rule.transition_id, []).append(rule)
    return WorkflowResponse(
        id=workflow.id,
        name=workflow.name,
        description=workflow.description,
        phases=workflow.phases,
        initial_phase=workflow.initial_phase,
        created_by=workflow.created_by,
        created_at=workflow.created_at,
        transitions=[
            TransitionResponse(
                id=transition.id,
                workflow_id=transition.workflow_id,
                name=transition.name,
                from_phase=transition.from_phase,
                to_phase=transition.to_phase,
                requires_approval=transition.requires_approval,
                active_rule_id=next(
                    (
                        rule.id
                        for rule in rules_by_transition.get(transition.id, [])
                        if rule.is_active
                    ),
                    None,
                ),
                rules=[
                    _rule_response(rule)
                    for rule in rules_by_transition.get(transition.id, [])
                ],
            )
            for transition in transitions
        ],
    )


async def ensure_admin(actor: Actor) -> bool:
    async with session_scope() as session:
        await session.execute(
            text("SELECT pg_advisory_xact_lock(:key)"), {"key": _ADMIN_LOCK_KEY}
        )
        admin = await session.get(PhaseflowAdmin, actor.id)
        count = (
            await _scalars(session, select(func.count(col(PhaseflowAdmin.user_id))))
        ).one()
        if count == 0:
            session.add(PhaseflowAdmin(user_id=actor.id, email=actor.email))
            _audit(
                session,
                entity_type="admin",
                entity_id=actor.id,
                action="admin_bootstrapped",
                actor_id=actor.id,
            )
            return True
        if admin is None:
            return False
        if admin.email != actor.email:
            admin.email = actor.email
        return True


async def list_admins() -> list[AdminResponse]:
    async with session_scope() as session:
        admins = (
            await _scalars(
                session, select(PhaseflowAdmin).order_by(col(PhaseflowAdmin.created_at))
            )
        ).all()
        return [
            AdminResponse(
                user_id=admin.user_id, email=admin.email, created_at=admin.created_at
            )
            for admin in admins
        ]


async def add_admin(input: AdminCreate, actor: Actor) -> AdminResponse:
    async with session_scope() as session:
        admin = await session.get(PhaseflowAdmin, input.user_id)
        if admin is None:
            admin = PhaseflowAdmin(user_id=input.user_id, email=input.email)
            session.add(admin)
            _audit(
                session,
                entity_type="admin",
                entity_id=admin.user_id,
                action="admin_added",
                actor_id=actor.id,
            )
            await session.flush()
        return AdminResponse(
            user_id=admin.user_id, email=admin.email, created_at=admin.created_at
        )


async def create_workflow(input: WorkflowCreate, actor: Actor) -> WorkflowResponse:
    async with session_scope() as session:
        existing = (
            await _scalars(
                session,
                select(PhaseflowWorkflow).where(PhaseflowWorkflow.name == input.name),
            )
        ).first()
        if existing is not None:
            raise PhaseflowError(409, "A workflow with this name already exists")
        workflow = PhaseflowWorkflow(
            name=input.name,
            description=input.description,
            phases=input.phases,
            initial_phase=input.initial_phase,
            created_by=actor.id,
        )
        session.add(workflow)
        try:
            await session.flush()
        except IntegrityError as error:
            raise PhaseflowError(
                409, "A workflow with this name already exists"
            ) from error
        for transition in input.transitions:
            session.add(
                PhaseflowTransition(
                    workflow_id=workflow.id,
                    name=transition.name,
                    from_phase=transition.from_phase,
                    to_phase=transition.to_phase,
                    requires_approval=transition.requires_approval,
                )
            )
        _audit(
            session,
            entity_type="workflow",
            entity_id=workflow.id,
            action="workflow_created",
            actor_id=actor.id,
            details={"name": workflow.name},
        )
        await session.flush()
        return await _workflow_response(session, workflow)


async def list_workflows() -> list[WorkflowResponse]:
    async with session_scope() as session:
        workflows = (
            await _scalars(
                session, select(PhaseflowWorkflow).order_by(PhaseflowWorkflow.name)
            )
        ).all()
        return [await _workflow_response(session, workflow) for workflow in workflows]


async def get_workflow(workflow_id: str) -> WorkflowResponse:
    async with session_scope() as session:
        workflow = await session.get(PhaseflowWorkflow, workflow_id)
        if workflow is None:
            raise PhaseflowError(404, "Workflow not found")
        return await _workflow_response(session, workflow)


async def create_rule(
    transition_id: str, source: str, activate: bool, actor: Actor
) -> RuleResponse:
    try:
        validate_source(source)
    except RuleValidationError as error:
        raise PhaseflowError(422, str(error)) from error
    async with session_scope() as session:
        transition = (
            await _scalars(
                session,
                select(PhaseflowTransition)
                .where(PhaseflowTransition.id == transition_id)
                .with_for_update(),
            )
        ).first()
        if transition is None:
            raise PhaseflowError(404, "Transition not found")
        current_version = (
            await _scalars(
                session,
                select(func.coalesce(func.max(PhaseflowRule.version), 0)).where(
                    PhaseflowRule.transition_id == transition_id
                ),
            )
        ).one()
        if activate:
            existing = (
                await _scalars(
                    session,
                    select(PhaseflowRule).where(
                        PhaseflowRule.transition_id == transition_id
                    ),
                )
            ).all()
            for rule in existing:
                rule.is_active = False
        rule = PhaseflowRule(
            transition_id=transition_id,
            version=current_version + 1,
            source=source,
            is_active=activate,
            created_by=actor.id,
        )
        session.add(rule)
        await session.flush()
        _audit(
            session,
            entity_type="transition",
            entity_id=transition_id,
            action="rule_activated" if activate else "rule_created",
            actor_id=actor.id,
            details={"rule_id": rule.id, "version": rule.version},
        )
        return _rule_response(rule)


async def activate_rule(rule_id: str, actor: Actor) -> RuleResponse:
    async with session_scope() as session:
        rule = (
            await _scalars(
                session,
                select(PhaseflowRule)
                .where(PhaseflowRule.id == rule_id)
                .with_for_update(),
            )
        ).first()
        if rule is None:
            raise PhaseflowError(404, "Rule not found")
        try:
            validate_source(rule.source)
        except RuleValidationError as error:
            raise PhaseflowError(422, str(error)) from error
        existing = (
            await _scalars(
                session,
                select(PhaseflowRule).where(
                    PhaseflowRule.transition_id == rule.transition_id
                ),
            )
        ).all()
        for candidate in existing:
            candidate.is_active = candidate.id == rule.id
        _audit(
            session,
            entity_type="transition",
            entity_id=rule.transition_id,
            action="rule_activated",
            actor_id=actor.id,
            details={"rule_id": rule.id, "version": rule.version},
        )
        await session.flush()
        return _rule_response(rule)


async def create_instance(
    workflow_id: str, input: InstanceCreate, actor: Actor
) -> InstanceResponse:
    async with session_scope() as session:
        workflow = await session.get(PhaseflowWorkflow, workflow_id)
        if workflow is None:
            raise PhaseflowError(404, "Workflow not found")
        instance = PhaseflowInstance(
            workflow_id=workflow_id,
            name=input.name,
            current_phase=workflow.initial_phase,
            data=input.data,
            created_by=actor.id,
        )
        session.add(instance)
        await session.flush()
        _audit(
            session,
            entity_type="instance",
            entity_id=instance.id,
            action="instance_created",
            actor_id=actor.id,
            details={"workflow_id": workflow_id, "phase": instance.current_phase},
        )
        return _instance_response(instance)


async def list_instances(workflow_id: str | None = None) -> list[InstanceResponse]:
    async with session_scope() as session:
        statement = select(PhaseflowInstance).order_by(
            col(PhaseflowInstance.created_at).desc()
        )
        if workflow_id is not None:
            statement = statement.where(PhaseflowInstance.workflow_id == workflow_id)
        instances = (await _scalars(session, statement)).all()
        return [_instance_response(instance) for instance in instances]


async def get_instance(instance_id: str) -> InstanceResponse:
    async with session_scope() as session:
        instance = await session.get(PhaseflowInstance, instance_id)
        if instance is None:
            raise PhaseflowError(404, "Instance not found")
        return _instance_response(instance)


async def create_transition_run(
    instance_id: str,
    input: TransitionRequest,
    actor: Actor,
) -> tuple[RunResponse, bool]:
    try:
        canonical = json.dumps(
            {
                "instance_id": instance_id,
                "transition_id": input.transition_id,
                "input": input.input,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError) as error:
        raise PhaseflowError(
            422, "Transition input must contain only finite JSON values"
        ) from error
    request_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    async with session_scope() as session:
        existing = await session.get(PhaseflowRun, str(input.request_id))
        if existing is not None:
            if existing.request_hash != request_hash:
                raise PhaseflowError(
                    409, "request_id was already used for a different transition"
                )
            return _run_response(existing), False
        instance = (
            await _scalars(
                session,
                select(PhaseflowInstance)
                .where(PhaseflowInstance.id == instance_id)
                .with_for_update(),
            )
        ).first()
        if instance is None:
            raise PhaseflowError(404, "Instance not found")
        transition = await session.get(PhaseflowTransition, input.transition_id)
        if transition is None or transition.workflow_id != instance.workflow_id:
            raise PhaseflowError(404, "Transition not found for this instance")
        if instance.current_phase != transition.from_phase:
            raise PhaseflowError(
                409,
                f"Instance is in {instance.current_phase!r}, not {transition.from_phase!r}",
            )
        rule = (
            await _scalars(
                session,
                select(PhaseflowRule).where(
                    PhaseflowRule.transition_id == transition.id,
                    col(PhaseflowRule.is_active).is_(True),
                ),
            )
        ).first()
        if rule is None:
            raise PhaseflowError(409, "Transition needs an active rule")
        run = PhaseflowRun(
            id=str(input.request_id),
            instance_id=instance.id,
            transition_id=transition.id,
            rule_version_id=rule.id,
            workflow_execution_id=str(input.request_id),
            request_hash=request_hash,
            instance_version=instance.version,
            from_phase=instance.current_phase,
            requested_phase=transition.to_phase,
            requested_by=actor.id,
            input_data=input.input,
            instance_data=instance.data,
        )
        session.add(run)
        _audit(
            session,
            entity_type="instance",
            entity_id=instance.id,
            action="transition_requested",
            actor_id=actor.id,
            details={
                "run_id": run.id,
                "transition_id": transition.id,
                "rule_id": rule.id,
            },
        )
        await session.flush()
        return _run_response(run), True


async def get_run(run_id: str) -> RunResponse:
    async with session_scope() as session:
        run = await session.get(PhaseflowRun, run_id)
        if run is None:
            raise PhaseflowError(404, "Run not found")
        return _run_response(run)


async def list_runs(instance_id: str | None = None) -> list[RunResponse]:
    async with session_scope() as session:
        statement = (
            select(PhaseflowRun)
            .order_by(col(PhaseflowRun.created_at).desc())
            .limit(100)
        )
        if instance_id is not None:
            statement = statement.where(PhaseflowRun.instance_id == instance_id)
        runs = (await _scalars(session, statement)).all()
        return [_run_response(run) for run in runs]


async def load_run(run_id: str) -> LoadedRun:
    async with session_scope() as session:
        run = (
            await _scalars(
                session,
                select(PhaseflowRun).where(PhaseflowRun.id == run_id).with_for_update(),
            )
        ).first()
        if run is None:
            raise PhaseflowError(404, "Run not found")
        if run.status in _TERMINAL_STATUSES:
            return LoadedRun(terminal_result=_workflow_result(run))
        instance = await session.get(PhaseflowInstance, run.instance_id)
        transition = await session.get(PhaseflowTransition, run.transition_id)
        rule = (
            await session.get(PhaseflowRule, run.rule_version_id)
            if run.rule_version_id
            else None
        )
        if instance is None or transition is None or rule is None:
            run.status = "failed"
            run.reason = "Run data is incomplete"
            run.updated_at = _now()
            _audit(
                session,
                entity_type="run",
                entity_id=run.id,
                action="transition_failed",
                actor_id="phaseflow-worker",
                details={"reason": run.reason},
            )
            await session.flush()
            return LoadedRun(terminal_result=_workflow_result(run))
        if run.status == "pending":
            run.status = "running"
            run.updated_at = _now()
            _audit(
                session,
                entity_type="run",
                entity_id=run.id,
                action="rule_started",
                actor_id="phaseflow-worker",
                details={"rule_id": rule.id, "version": rule.version},
            )
        return LoadedRun(
            context=TransitionContext(
                run_id=run.id,
                instance_id=instance.id,
                workflow_id=instance.workflow_id,
                transition_id=transition.id,
                rule_version_id=rule.id,
                rule_source=rule.source,
                instance_version=run.instance_version,
                current_phase=run.from_phase,
                target_phase=run.requested_phase,
                requires_approval=transition.requires_approval,
                data=run.instance_data,
                input=run.input_data,
                requested_by=run.requested_by,
            )
        )


async def mark_awaiting_approval(run_id: str) -> TransitionWorkflowResult | None:
    async with session_scope() as session:
        run = (
            await _scalars(
                session,
                select(PhaseflowRun).where(PhaseflowRun.id == run_id).with_for_update(),
            )
        ).first()
        if run is None:
            raise PhaseflowError(404, "Run not found")
        if run.status in _TERMINAL_STATUSES:
            return _workflow_result(run)
        if run.status != "awaiting_approval":
            run.status = "awaiting_approval"
            run.updated_at = _now()
            _audit(
                session,
                entity_type="run",
                entity_id=run.id,
                action="approval_requested",
                actor_id="phaseflow-worker",
            )
        return None


async def finish_run(
    run_id: str,
    status: str,
    reason: str | None,
    result: dict[str, Any],
    approval: ApprovalSignal | None = None,
) -> TransitionWorkflowResult:
    if status not in {"denied", "rejected", "failed"}:
        raise ValueError("finish_run only completes denied, rejected, or failed runs")
    async with session_scope() as session:
        run = (
            await _scalars(
                session,
                select(PhaseflowRun).where(PhaseflowRun.id == run_id).with_for_update(),
            )
        ).first()
        if run is None:
            raise PhaseflowError(404, "Run not found")
        if run.status in _TERMINAL_STATUSES:
            return _workflow_result(run)
        run.status = status
        run.reason = reason
        run.result = result
        run.updated_at = _now()
        if approval is not None and approval.decision == "approve":
            run.approved_by = approval.approved_by
            run.approved_at = run.updated_at
        _audit(
            session,
            entity_type="run",
            entity_id=run.id,
            action=f"transition_{status}",
            actor_id=approval.approved_by if approval else "phaseflow-worker",
            details={
                "reason": reason,
                "decision": approval.decision if approval else None,
            },
        )
        await session.flush()
        return _workflow_result(run)


async def apply_transition(
    run_id: str,
    evaluation: RuleResult,
    approval: ApprovalSignal | None = None,
) -> TransitionWorkflowResult:
    async with session_scope() as session:
        run = (
            await _scalars(
                session,
                select(PhaseflowRun).where(PhaseflowRun.id == run_id).with_for_update(),
            )
        ).first()
        if run is None:
            raise PhaseflowError(404, "Run not found")
        if run.status in _TERMINAL_STATUSES:
            return _workflow_result(run)
        instance = (
            await _scalars(
                session,
                select(PhaseflowInstance)
                .where(PhaseflowInstance.id == run.instance_id)
                .with_for_update(),
            )
        ).first()
        transition = await session.get(PhaseflowTransition, run.transition_id)
        if instance is None or transition is None:
            raise PhaseflowError(409, "Run data is incomplete")
        result = evaluation.model_dump(mode="json")
        if not evaluation.allowed:
            run.status = "denied"
            run.reason = evaluation.reason or "Rule denied the transition"
            run.result = result
            run.updated_at = _now()
            _audit(
                session,
                entity_type="run",
                entity_id=run.id,
                action="transition_denied",
                actor_id="phaseflow-worker",
                details={"reason": run.reason},
            )
            await session.flush()
            return _workflow_result(run)
        if (
            instance.version != run.instance_version
            or instance.current_phase != run.from_phase
        ):
            run.status = "failed"
            run.reason = "Instance changed before the transition could be applied"
            run.result = result
            run.updated_at = _now()
            _audit(
                session,
                entity_type="run",
                entity_id=run.id,
                action="transition_failed",
                actor_id="phaseflow-worker",
                details={"reason": run.reason},
            )
            await session.flush()
            return _workflow_result(run)
        if (
            evaluation.next_phase not in (None, run.requested_phase)
            or transition.to_phase != run.requested_phase
        ):
            run.status = "failed"
            run.reason = (
                f"Rule selected an invalid next phase; expected {run.requested_phase!r}"
            )
            run.result = result
            run.updated_at = _now()
            _audit(
                session,
                entity_type="run",
                entity_id=run.id,
                action="transition_failed",
                actor_id="phaseflow-worker",
                details={"reason": run.reason},
            )
            await session.flush()
            return _workflow_result(run)
        data = dict(instance.data)
        data.update(evaluation.patch)
        instance.data = data
        instance.current_phase = run.requested_phase
        instance.version += 1
        instance.updated_at = _now()
        outgoing = (
            await _scalars(
                session,
                select(PhaseflowTransition.id)
                .where(
                    PhaseflowTransition.workflow_id == instance.workflow_id,
                    PhaseflowTransition.from_phase == instance.current_phase,
                )
                .limit(1),
            )
        ).first()
        instance.status = "active" if outgoing else "completed"
        run.status = "succeeded"
        run.reason = evaluation.reason or None
        run.result = {
            **result,
            "from_phase": run.from_phase,
            "to_phase": run.requested_phase,
        }
        run.updated_at = instance.updated_at
        if approval is not None:
            run.approved_by = approval.approved_by
            run.approved_at = run.updated_at
        _audit(
            session,
            entity_type="instance",
            entity_id=instance.id,
            action="transition_succeeded",
            actor_id=approval.approved_by if approval else run.requested_by,
            details={
                "run_id": run.id,
                "from_phase": run.from_phase,
                "to_phase": run.requested_phase,
                "version": instance.version,
            },
        )
        await session.flush()
        return _workflow_result(run)


async def record_approval_signal(run_id: str, approval: ApprovalSignal) -> None:
    async with session_scope() as session:
        run = await session.get(PhaseflowRun, run_id)
        if run is None:
            raise PhaseflowError(404, "Run not found")
        _audit(
            session,
            entity_type="run",
            entity_id=run.id,
            action="approval_signalled",
            actor_id=approval.approved_by,
            details={"decision": approval.decision, "reason": approval.reason},
        )


async def list_audit_events(entity_id: str) -> list[AuditResponse]:
    async with session_scope() as session:
        run_ids = (
            await _scalars(
                session,
                select(PhaseflowRun.id).where(PhaseflowRun.instance_id == entity_id),
            )
        ).all()
        events = (
            await _scalars(
                session,
                select(PhaseflowAudit)
                .where(
                    or_(
                        col(PhaseflowAudit.entity_id) == entity_id,
                        col(PhaseflowAudit.entity_id).in_(run_ids),
                    )
                )
                .order_by(col(PhaseflowAudit.created_at).desc())
                .limit(100),
            )
        ).all()
        return [
            AuditResponse(
                id=event.id,
                entity_type=event.entity_type,
                entity_id=event.entity_id,
                action=event.action,
                actor_id=event.actor_id,
                details=event.details,
                created_at=event.created_at,
            )
            for event in events
        ]
