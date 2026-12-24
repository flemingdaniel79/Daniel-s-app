import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { AdminPanel } from "./AdminPanel";
import { InstancesPanel } from "./InstancesPanel";
import { RuleEditor } from "./RuleEditor";
import { RunsPanel } from "./RunsPanel";
import { WorkflowCreator } from "./WorkflowCreator";
import { getMe, listInstances, listRuns, listWorkflows } from "./api";
import { Badge, ErrorMessage, Panel } from "./ui";

export const PhaseflowApp = () => {
  const queryClient = useQueryClient();
  const meQuery = useQuery({ queryKey: ["me"], queryFn: getMe, retry: false });
  const authenticated = Boolean(meQuery.data);
  const [workflowSelection, setWorkflowSelection] = useState("");
  const [instanceSelection, setInstanceSelection] = useState("");
  const workflowsQuery = useQuery({
    queryKey: ["workflows"],
    queryFn: listWorkflows,
    enabled: authenticated,
  });
  const instancesQuery = useQuery({
    queryKey: ["instances"],
    queryFn: () => listInstances(),
    enabled: authenticated,
    refetchInterval: 5000,
  });
  const workflows = workflowsQuery.data ?? [];
  const instances = instancesQuery.data ?? [];
  const activeWorkflowId = workflowSelection || workflows[0]?.id || "";
  const activeInstanceId = instanceSelection || instances[0]?.id || "";
  const runsQuery = useQuery({
    queryKey: ["runs", activeInstanceId],
    queryFn: () => listRuns(activeInstanceId),
    enabled: authenticated && Boolean(activeInstanceId),
    refetchInterval: 2000,
  });
  const isAdmin = meQuery.data?.is_admin ?? false;
  const refresh = () => {
    for (const key of ["workflows", "instances", "runs", "audit", "admins"]) {
      void queryClient.invalidateQueries({ queryKey: [key] });
    }
  };

  if (meQuery.isLoading) {
    return (
      <main className="p-8 text-sm text-slate-500">Loading Phaseflow…</main>
    );
  }

  return (
    <main className="min-h-full bg-slate-50 px-4 py-6 text-slate-900 sm:px-6 lg:px-8">
      <div className="mx-auto max-w-7xl space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-3">
              <h1 className="text-3xl font-bold tracking-tight">Phaseflow</h1>
              <Badge tone="indigo">Python rules</Badge>
            </div>
            <p className="mt-1 text-sm text-slate-600">
              Control object and workflow phase transitions with tested,
              versioned logic.
            </p>
          </div>
          {meQuery.data ? (
            <div className="text-right text-sm">
              <p className="font-medium">
                {meQuery.data.email ?? meQuery.data.id}
              </p>
              <Badge tone={isAdmin ? "green" : "slate"}>
                {isAdmin ? "Admin" : "Member"}
              </Badge>
            </div>
          ) : null}
        </header>
        <ErrorMessage
          error={
            meQuery.error ??
            workflowsQuery.error ??
            instancesQuery.error ??
            runsQuery.error
          }
        />
        {authenticated ? (
          <>
            <div className="grid items-start gap-6 xl:grid-cols-2">
              <div className="space-y-6">
                {isAdmin ? (
                  <WorkflowCreator
                    onCreated={setWorkflowSelection}
                    onChanged={refresh}
                  />
                ) : null}
                <Panel
                  title="Workflow definitions"
                  description="Select a workflow to edit its rules or create instances."
                >
                  <div className="space-y-2">
                    {workflowsQuery.isLoading ? (
                      <p className="text-sm text-slate-500">
                        Loading workflows…
                      </p>
                    ) : null}
                    {workflows.length === 0 && !workflowsQuery.isLoading ? (
                      <p className="text-sm text-slate-500">
                        No workflows yet. Create one to get started.
                      </p>
                    ) : null}
                    {workflows.map((workflow) => (
                      <button
                        key={workflow.id}
                        type="button"
                        className={`w-full rounded-lg border p-3 text-left transition ${workflow.id === activeWorkflowId ? "border-indigo-400 bg-indigo-50" : "border-slate-200 hover:bg-slate-50"}`}
                        onClick={() => setWorkflowSelection(workflow.id)}
                      >
                        <span className="flex items-center justify-between gap-2">
                          <span className="font-semibold">{workflow.name}</span>
                          <Badge>
                            {workflow.transitions?.length ?? 0} transitions
                          </Badge>
                        </span>
                        <span className="mt-2 flex flex-wrap gap-1">
                          {workflow.phases.map((phase) => (
                            <Badge
                              key={phase}
                              tone={
                                phase === workflow.initial_phase
                                  ? "indigo"
                                  : "slate"
                              }
                            >
                              {phase}
                            </Badge>
                          ))}
                        </span>
                      </button>
                    ))}
                  </div>
                </Panel>
              </div>
              <RuleEditor
                key={activeWorkflowId}
                workflows={workflows}
                activeWorkflowId={activeWorkflowId}
                isAdmin={isAdmin}
                onChanged={refresh}
              />
            </div>
            <InstancesPanel
              workflows={workflows}
              instances={instances}
              activeWorkflowId={activeWorkflowId}
              onSelectWorkflow={setWorkflowSelection}
              activeInstanceId={activeInstanceId}
              onSelectInstance={setInstanceSelection}
              onChanged={refresh}
            />
            <RunsPanel
              runs={runsQuery.data ?? []}
              instances={instances}
              activeInstanceId={activeInstanceId}
              isAdmin={isAdmin}
              onChanged={refresh}
            />
            {isAdmin ? <AdminPanel onChanged={refresh} /> : null}
          </>
        ) : null}
      </div>
    </main>
  );
};
