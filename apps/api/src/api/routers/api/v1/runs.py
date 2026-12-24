from typing import Annotated

from fastapi import APIRouter, Path, Query
from mistralai_capabilities.workflows.client import get_client
from phaseflow import store
from phaseflow.schemas import ApprovalRequest, ApprovalSignal, RunResponse

from api.security import AdminUser, CurrentUser

router = APIRouter(tags=["phaseflow"])


@router.get("", operation_id="phaseflow_list_runs")
async def list_runs(
    user: CurrentUser,
    instance_id: Annotated[str | None, Query()] = None,
) -> list[RunResponse]:
    return await store.list_runs(instance_id)


@router.get("/{run_id}", operation_id="phaseflow_get_run")
async def get_run(run_id: Annotated[str, Path()], user: CurrentUser) -> RunResponse:
    return await store.get_run(run_id)


@router.post("/{run_id}/approval", operation_id="phaseflow_approve_run")
async def approve_run(
    run_id: Annotated[str, Path()],
    input: ApprovalRequest,
    admin: AdminUser,
) -> RunResponse:
    run = await store.get_run(run_id)
    if run.status != "awaiting_approval" or run.workflow_execution_id is None:
        raise store.PhaseflowError(409, "Run is not awaiting approval")
    approval = ApprovalSignal(
        decision=input.decision,
        reason=input.reason,
        approved_by=admin.id,
    )
    try:
        client = await get_client()
        await client.workflows.executions.signal_workflow_execution_async(
            execution_id=run.workflow_execution_id,
            name="approval",
            input=approval.model_dump(mode="json"),
        )
    except Exception as error:
        raise store.PhaseflowError(
            503, "Could not signal the transition workflow"
        ) from error
    await store.record_approval_signal(run_id, approval)
    return await store.get_run(run_id)
