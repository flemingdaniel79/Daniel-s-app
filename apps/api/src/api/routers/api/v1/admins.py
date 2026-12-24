from fastapi import APIRouter
from phaseflow import store
from phaseflow.schemas import AdminCreate, AdminResponse

from api.security import AdminUser

router = APIRouter(tags=["phaseflow"])


@router.get("", operation_id="phaseflow_list_admins")
async def list_admins(admin: AdminUser) -> list[AdminResponse]:
    return await store.list_admins()


@router.post("", operation_id="phaseflow_add_admin", status_code=201)
async def add_admin(input: AdminCreate, admin: AdminUser) -> AdminResponse:
    return await store.add_admin(input, admin)
