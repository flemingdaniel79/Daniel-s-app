from fastapi import params

from api.security import require_user

dependencies: tuple[params.Depends, ...] = (params.Depends(require_user),)
