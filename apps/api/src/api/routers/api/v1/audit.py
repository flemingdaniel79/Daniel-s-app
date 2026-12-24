from typing import Annotated

from fastapi import APIRouter, Query
from phaseflow import store
from phaseflow.schemas import AuditResponse

from api.security import CurrentUser

router = APIRouter(tags=["phaseflow"])


@router.get("", operation_id="phaseflow_list_audit")
async def list_audit(
    user: CurrentUser,
    entity_id: Annotated[str, Query(min_length=1)],
) -> list[AuditResponse]:
    return await store.list_audit_events(entity_id)
