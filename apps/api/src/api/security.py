import logging
from typing import Annotated

from fastapi import Depends, HTTPException
from mistralai.client.errors import MistralError
from mistralai_capabilities.apps.caller import serving_token
from phaseflow.schemas import Actor
from phaseflow.store import ensure_admin
from utils.mistral import MistralNotConfiguredError, caller_mistral_client

logger = logging.getLogger(__name__)


async def require_user() -> Actor:
    try:
        client = caller_mistral_client(require_caller=True)
        token = serving_token()
        if token is None:
            raise MistralNotConfiguredError("No gateway token")
        identity = await client.beta.users.get_identity_async(
            security={"bearer_user_context_auth": token},
            http_headers={"x-api-key": token},
            timeout_ms=5000,
        )
    except MistralNotConfiguredError as error:
        logger.warning("Caller authentication is not configured: %s", error)
        raise HTTPException(
            status_code=401, detail="Authenticate through the Mistral Apps gateway"
        ) from error
    except MistralError as error:
        logger.warning(
            "Caller identity request failed: error_type=%s status_code=%s",
            type(error).__name__,
            error.status_code,
        )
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
