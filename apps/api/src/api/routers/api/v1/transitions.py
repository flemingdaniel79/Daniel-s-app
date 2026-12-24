from typing import Annotated

from fastapi import APIRouter, Path
from phaseflow import store
from phaseflow.schemas import RuleCreate, RuleResponse

from api.security import AdminUser

router = APIRouter(tags=["phaseflow"])


@router.post(
    "/{transition_id}/rules", operation_id="phaseflow_create_rule", status_code=201
)
async def create_rule(
    transition_id: Annotated[str, Path()],
    input: RuleCreate,
    admin: AdminUser,
) -> RuleResponse:
    return await store.create_rule(transition_id, input.source, input.activate, admin)
