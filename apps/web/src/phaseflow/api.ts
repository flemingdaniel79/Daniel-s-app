import {
  phaseflowActivateRule,
  phaseflowAddAdmin,
  phaseflowApproveRun,
  phaseflowCreateInstance,
  phaseflowCreateRule,
  phaseflowCreateWorkflow,
  phaseflowListAdmins,
  phaseflowListAudit,
  phaseflowListInstances,
  phaseflowListRuns,
  phaseflowListWorkflows,
  phaseflowMe,
  phaseflowRequestTransition,
  phaseflowTestRule,
} from "@/api/generated";
import type {
  AdminCreate,
  ApprovalRequest,
  InstanceCreate,
  RuleCreate,
  RuleTestRequest,
  TransitionRequest,
  WorkflowCreate,
} from "@/api/generated";
import { unwrap } from "@/api/unwrap";

export const getMe = () => unwrap(phaseflowMe({ throwOnError: true }));

export const listWorkflows = () =>
  unwrap(phaseflowListWorkflows({ throwOnError: true }));

export const createWorkflow = (body: WorkflowCreate) =>
  unwrap(phaseflowCreateWorkflow({ body, throwOnError: true }));

export const createInstance = (workflowId: string, body: InstanceCreate) =>
  unwrap(
    phaseflowCreateInstance({
      path: { workflow_id: workflowId },
      body,
      throwOnError: true,
    }),
  );

export const listInstances = (workflowId?: string) =>
  unwrap(
    phaseflowListInstances({
      query: { workflow_id: workflowId },
      throwOnError: true,
    }),
  );

export const createRule = (transitionId: string, body: RuleCreate) =>
  unwrap(
    phaseflowCreateRule({
      path: { transition_id: transitionId },
      body,
      throwOnError: true,
    }),
  );

export const activateRule = (ruleId: string) =>
  unwrap(
    phaseflowActivateRule({
      path: { rule_id: ruleId },
      throwOnError: true,
    }),
  );

export const testRule = (body: RuleTestRequest) =>
  unwrap(phaseflowTestRule({ body, throwOnError: true }));

export const requestTransition = (
  instanceId: string,
  body: TransitionRequest,
) =>
  unwrap(
    phaseflowRequestTransition({
      path: { instance_id: instanceId },
      body,
      throwOnError: true,
    }),
  );

export const listRuns = (instanceId?: string) =>
  unwrap(
    phaseflowListRuns({
      query: { instance_id: instanceId },
      throwOnError: true,
    }),
  );

export const approveRun = (runId: string, body: ApprovalRequest) =>
  unwrap(
    phaseflowApproveRun({
      path: { run_id: runId },
      body,
      throwOnError: true,
    }),
  );

export const listAudit = (entityId: string) =>
  unwrap(
    phaseflowListAudit({
      query: { entity_id: entityId },
      throwOnError: true,
    }),
  );

export const listAdmins = () =>
  unwrap(phaseflowListAdmins({ throwOnError: true }));

export const addAdmin = (body: AdminCreate) =>
  unwrap(phaseflowAddAdmin({ body, throwOnError: true }));
