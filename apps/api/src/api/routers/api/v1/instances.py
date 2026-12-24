from typing import Annotated

from fastapi import APIRouter, Path, Query
from mistralai_capabilities.workflows.client import start_workflow
from phaseflow import store
from phaseflow.schemas import (
    InstanceResponse,
    RunResponse,
    TransitionRequest,
    TransitionWorkflowInput,
)
from worker.workflows.transition import PhaseflowTransitionWorkflow

from api.security import CurrentUser

router = APIRouter(tags=["phaseflow"])


@router.get("", operation_id="phaseflow_list_instances")
async def list_instances(
    user: CurrentUser,
    workflow_id: Annotated[str | None, Query()] = None,
) -> list[InstanceResponse]:
    return await store.list_instances(workflow_id)


@router.get("/{instance_id}", operation_id="phaseflow_get_instance")
async def get_instance(
    instance_id: Annotated[str, Path()], user: CurrentUser
) -> InstanceResponse:
    return await store.get_instance(instance_id)


@router.post(
    "/{instance_id}/transitions",
    operation_id="phaseflow_request_transition",
    status_code=202,
)
async def request_transition(
    instance_id: Annotated[str, Path()],
    input: TransitionRequest,
    user: CurrentUser,
) -> RunResponse:
    run, created = await store.create_transition_run(instance_id, input, user)
    if created:
        try:
            await start_workflow(
                PhaseflowTransitionWorkflow,
                TransitionWorkflowInput(run_id=run.id),
                wait_for_result=False,
                execution_id=run.id,
            )
        except Exception as error:
            await store.finish_run(
                run.id, "failed", "Could not start the transition workflow", {}
            )
            raise store.PhaseflowError(
                503, "Could not start the transition workflow"
            ) from error
    return run
