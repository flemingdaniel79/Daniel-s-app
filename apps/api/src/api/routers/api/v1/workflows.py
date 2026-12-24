from typing import Annotated

from fastapi import APIRouter, Path
from phaseflow import store
from phaseflow.schemas import (
    InstanceCreate,
    InstanceResponse,
    WorkflowCreate,
    WorkflowResponse,
)

from api.security import AdminUser, CurrentUser

router = APIRouter(tags=["phaseflow"])


@router.get("", operation_id="phaseflow_list_workflows")
async def list_workflows(user: CurrentUser) -> list[WorkflowResponse]:
    return await store.list_workflows()


@router.post("", operation_id="phaseflow_create_workflow", status_code=201)
async def create_workflow(input: WorkflowCreate, admin: AdminUser) -> WorkflowResponse:
    return await store.create_workflow(input, admin)


@router.get("/{workflow_id}", operation_id="phaseflow_get_workflow")
async def get_workflow(
    workflow_id: Annotated[str, Path()], user: CurrentUser
) -> WorkflowResponse:
    return await store.get_workflow(workflow_id)


@router.post(
    "/{workflow_id}/instances",
    operation_id="phaseflow_create_instance",
    status_code=201,
)
async def create_instance(
    workflow_id: Annotated[str, Path()],
    input: InstanceCreate,
    user: CurrentUser,
) -> InstanceResponse:
    return await store.create_instance(workflow_id, input, user)
