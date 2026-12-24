from datetime import timedelta

import mistralai.workflows as workflows
from phaseflow import store
from phaseflow.rules import RuleExecutionError, RuleValidationError, execute_rule
from phaseflow.schemas import (
    ApplyTransitionInput,
    FinishRunInput,
    LoadedRun,
    RuleEvaluation,
    TransitionContext,
    TransitionWorkflowInput,
    TransitionWorkflowResult,
)


@workflows.activity(
    start_to_close_timeout=timedelta(seconds=30), retry_policy_max_attempts=3
)
async def load_transition_run(input: TransitionWorkflowInput) -> LoadedRun:
    return await store.load_run(input.run_id)


@workflows.activity(
    start_to_close_timeout=timedelta(seconds=5), retry_policy_max_attempts=1
)
async def evaluate_transition_rule(context: TransitionContext) -> RuleEvaluation:
    rule_context = {
        "instance_id": context.instance_id,
        "workflow_id": context.workflow_id,
        "transition_id": context.transition_id,
        "data": context.data,
        "input": context.input,
        "current_phase": context.current_phase,
        "target_phase": context.target_phase,
        "requested_by": context.requested_by,
    }
    try:
        result = execute_rule(context.rule_source, rule_context)
    except (RuleValidationError, RuleExecutionError) as error:
        return RuleEvaluation(error=str(error))
    return RuleEvaluation(result=result)


@workflows.activity(
    start_to_close_timeout=timedelta(seconds=30), retry_policy_max_attempts=3
)
async def mark_transition_awaiting_approval(
    input: TransitionWorkflowInput,
) -> TransitionWorkflowResult | None:
    return await store.mark_awaiting_approval(input.run_id)


@workflows.activity(
    start_to_close_timeout=timedelta(seconds=30), retry_policy_max_attempts=3
)
async def finish_transition(input: FinishRunInput) -> TransitionWorkflowResult:
    return await store.finish_run(
        input.run_id,
        input.status,
        input.reason,
        input.result,
        input.approval,
    )


@workflows.activity(
    start_to_close_timeout=timedelta(seconds=30), retry_policy_max_attempts=3
)
async def apply_transition_run(input: ApplyTransitionInput) -> TransitionWorkflowResult:
    return await store.apply_transition(input.run_id, input.evaluation, input.approval)
