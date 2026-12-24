from typing import Annotated

from fastapi import APIRouter, Path
from phaseflow import store
from phaseflow.rules import RuleExecutionError, RuleValidationError, execute_rule
from phaseflow.schemas import RuleResponse, RuleTestRequest, RuleTestResponse

from api.security import AdminUser

router = APIRouter(tags=["phaseflow"])


@router.post("/test", operation_id="phaseflow_test_rule")
def test_rule(input: RuleTestRequest, admin: AdminUser) -> RuleTestResponse:
    try:
        result = execute_rule(input.source, input.context)
    except (RuleValidationError, RuleExecutionError) as error:
        return RuleTestResponse(valid=False, error=str(error))
    return RuleTestResponse(valid=True, result=result)


@router.post("/{rule_id}/activate", operation_id="phaseflow_activate_rule")
async def activate_rule(
    rule_id: Annotated[str, Path()], admin: AdminUser
) -> RuleResponse:
    return await store.activate_rule(rule_id, admin)
