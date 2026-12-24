from fastapi import APIRouter
from phaseflow.schemas import Actor

from api.security import CurrentUser

router = APIRouter(tags=["phaseflow"])


@router.get("", operation_id="phaseflow_me")
async def me(user: CurrentUser) -> Actor:
    return user
