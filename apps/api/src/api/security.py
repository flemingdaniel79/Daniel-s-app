from typing import Annotated

from fastapi import Depends, HTTPException
from mistralai.client.errors import MistralError
from phaseflow.schemas import Actor
from phaseflow.store import ensure_admin
from utils.mistral import MistralNotConfiguredError, caller_mistral_client


async def require_user() -> Actor:
    try:
        client = caller_mistral_client(require_caller=True)
        identity = await client.beta.users.get_identity_async(
            security={}, timeout_ms=5000
        )
    except (MistralNotConfiguredError, MistralError) as error:
        raise HTTPException(
            status_code=401, detail="Authenticate through the Mistral Apps gateway"
        ) from error
    actor = Actor(
        id=identity.id,
        email=identity.email,
        first_name=identity.first_name,
        last_name=identity.last_name,
    )
    actor.is_admin = await ensure_admin(actor)
    return actor


CurrentUser = Annotated[Actor, Depends(require_user)]


async def require_admin(user: CurrentUser) -> Actor:
    if not user.is_admin:
        raise HTTPException(
            status_code=403, detail="Phaseflow admin access is required"
        )
    return user


AdminUser = Annotated[Actor, Depends(require_admin)]
