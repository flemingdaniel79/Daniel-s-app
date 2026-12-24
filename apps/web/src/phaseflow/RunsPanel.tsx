import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import type { InstanceResponse, RunResponse } from "@/api/generated";

import { approveRun, listAudit } from "./api";
import {
  Badge,
  Button,
  ErrorMessage,
  Field,
  JsonBlock,
  Panel,
  TextInput,
  formatDate,
} from "./ui";

const statusTone = (
  status: string,
): "slate" | "green" | "amber" | "rose" | "indigo" => {
  if (status === "succeeded") return "green";
  if (status === "awaiting_approval") return "amber";
  if (["denied", "rejected", "failed"].includes(status)) return "rose";
  return "indigo";
};

export const RunsPanel = ({
  runs,
  instances,
  activeInstanceId,
  isAdmin,
  onChanged,
}: {
  runs: RunResponse[];
  instances: InstanceResponse[];
  activeInstanceId: string;
  isAdmin: boolean;
  onChanged: () => void;
}) => {
  const [reason, setReason] = useState("");
  const auditQuery = useQuery({
    queryKey: ["audit", activeInstanceId],
    queryFn: () => listAudit(activeInstanceId),
    enabled: Boolean(activeInstanceId),
    refetchInterval: 3000,
  });
  const approvalMutation = useMutation({
    mutationFn: ({
      runId,
      decision,
      reason: approvalReason,
    }: {
      runId: string;
      decision: "approve" | "reject";
      reason: string;
    }) => approveRun(runId, { decision, reason: approvalReason }),
    onSuccess: onChanged,
  });

  return (
    <Panel
      title="Runs, approvals, and audit"
      description="Live status for the selected instance and its complete transition history."
    >
      <ErrorMessage error={approvalMutation.error ?? auditQuery.error} />
      <div className="grid gap-4 xl:grid-cols-2">
        <div className="space-y-3">
          {runs.length === 0 ? (
            <p className="text-sm text-slate-500">No runs for this instance.</p>
          ) : null}
          {runs.map((run) => (
            <article
              key={run.id}
              className="rounded-lg border border-slate-200 p-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="font-medium text-slate-900">
                    {run.from_phase} → {run.requested_phase}
                  </p>
                  <p className="text-xs text-slate-500">
                    {instances.find(
                      (instance) => instance.id === run.instance_id,
                    )?.name ?? run.instance_id}{" "}
                    · {formatDate(run.created_at)}
                  </p>
                </div>
                <Badge tone={statusTone(run.status)}>
                  {run.status.replaceAll("_", " ")}
                </Badge>
              </div>
              {run.reason ? (
                <p className="mt-2 text-sm text-slate-600">{run.reason}</p>
              ) : null}
              {isAdmin && run.status === "awaiting_approval" ? (
                <div className="mt-3 space-y-2 rounded-lg bg-amber-50 p-3">
                  <Field label="Approval reason">
                    <TextInput
                      value={reason}
                      onChange={(event) => setReason(event.target.value)}
                      placeholder="Optional note"
                    />
                  </Field>
                  <div className="flex gap-2">
                    <Button
                      disabled={approvalMutation.isPending}
                      onClick={() =>
                        approvalMutation.mutate({
                          runId: run.id,
                          decision: "approve",
                          reason,
                        })
                      }
                    >
                      Approve
                    </Button>
                    <Button
                      variant="danger"
                      disabled={approvalMutation.isPending}
                      onClick={() =>
                        approvalMutation.mutate({
                          runId: run.id,
                          decision: "reject",
                          reason,
                        })
                      }
                    >
                      Reject
                    </Button>
                  </div>
                </div>
              ) : null}
              <details className="mt-3">
                <summary className="cursor-pointer text-xs font-medium text-slate-600">
                  Run details
                </summary>
                <div className="mt-2 grid gap-2 sm:grid-cols-2">
                  <JsonBlock value={run.input} />
                  <JsonBlock value={run.result} />
                </div>
              </details>
            </article>
          ))}
        </div>
        <div className="space-y-2">
          <h3 className="text-sm font-semibold text-slate-800">Audit events</h3>
          {auditQuery.isLoading ? (
            <p className="text-sm text-slate-500">Loading audit events…</p>
          ) : null}
          {auditQuery.data?.length === 0 ? (
            <p className="text-sm text-slate-500">No audit events yet.</p>
          ) : null}
          {auditQuery.data?.map((event) => (
            <div
              key={event.id}
              className="rounded-lg border border-slate-200 p-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-sm font-medium text-slate-900">
                  {event.action.replaceAll("_", " ")}
                </p>
                <span className="text-xs text-slate-500">
                  {formatDate(event.created_at)}
                </span>
              </div>
              <p className="mt-1 text-xs text-slate-500">
                {event.actor_id} · {event.entity_type}
              </p>
              <details className="mt-2">
                <summary className="cursor-pointer text-xs text-slate-600">
                  Details
                </summary>
                <div className="mt-2">
                  <JsonBlock value={event.details} />
                </div>
              </details>
            </div>
          ))}
        </div>
      </div>
    </Panel>
  );
};
