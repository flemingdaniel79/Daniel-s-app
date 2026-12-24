import mistralai.workflows as workflows

with workflows.workflow.unsafe.imports_passed_through():
    from phaseflow.schemas import (
        ApplyTransitionInput,
        ApprovalSignal,
        FinishRunInput,
        TransitionWorkflowInput,
        TransitionWorkflowResult,
    )

    from worker.phaseflow.activities import (
        apply_transition_run,
        evaluate_transition_rule,
        finish_transition,
        load_transition_run,
        mark_transition_awaiting_approval,
    )


@workflows.workflow.define(name="phaseflow_transition")
class PhaseflowTransitionWorkflow:
    def __init__(self) -> None:
        self.approval_decision: ApprovalSignal | None = None

    @workflows.workflow.signal(name="approval")
    async def receive_approval(self, input: ApprovalSignal) -> None:
        if self.approval_decision is None:
            self.approval_decision = input

    @workflows.workflow.entrypoint
    async def run(self, input: TransitionWorkflowInput) -> TransitionWorkflowResult:
        try:
            return await self._execute(input)
        except Exception as error:
            return await finish_transition(
                FinishRunInput(
                    run_id=input.run_id,
                    status="failed",
                    reason="Transition workflow failed",
                    result={"error_type": type(error).__name__},
                )
            )

    async def _execute(
        self, input: TransitionWorkflowInput
    ) -> TransitionWorkflowResult:
        loaded = await load_transition_run(input)
        if loaded.terminal_result is not None:
            return loaded.terminal_result
        context = loaded.context
        if context is None:
            raise ValueError("Loaded run has no transition context")
        evaluation = await evaluate_transition_rule(context)
        result = evaluation.result
        if result is None:
            return await finish_transition(
                FinishRunInput(
                    run_id=input.run_id,
                    status="failed",
                    reason=evaluation.error or "Rule returned no result",
                )
            )
        result_payload = result.model_dump(mode="json")
        if not result.allowed:
            return await finish_transition(
                FinishRunInput(
                    run_id=input.run_id,
                    status="denied",
                    reason=result.reason or "Rule denied the transition",
                    result=result_payload,
                )
            )
        if result.next_phase not in (None, context.target_phase):
            return await finish_transition(
                FinishRunInput(
                    run_id=input.run_id,
                    status="failed",
                    reason=f"Rule selected an invalid next phase; expected {context.target_phase!r}",
                    result=result_payload,
                )
            )
        approval: ApprovalSignal | None = None
        if context.requires_approval:
            terminal = await mark_transition_awaiting_approval(input)
            if terminal is not None:
                return terminal
            await workflows.workflow.wait_condition(
                lambda: self.approval_decision is not None
            )
            approval = self.approval_decision
            if approval is None:
                raise RuntimeError("Approval wait ended without a decision")
            if approval.decision == "reject":
                return await finish_transition(
                    FinishRunInput(
                        run_id=input.run_id,
                        status="rejected",
                        reason=approval.reason or "Approver rejected the transition",
                        result=result_payload,
                        approval=approval,
                    )
                )
        return await apply_transition_run(
            ApplyTransitionInput(
                run_id=input.run_id,
                evaluation=result,
                approval=approval,
            )
        )
