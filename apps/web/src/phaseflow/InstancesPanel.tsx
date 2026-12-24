import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import type { InstanceResponse, WorkflowResponse } from "@/api/generated";

import { createInstance, requestTransition } from "./api";
import {
  Badge,
  Button,
  ErrorMessage,
  Field,
  JsonBlock,
  Panel,
  TextArea,
  TextInput,
  parseObject,
} from "./ui";

export const InstancesPanel = ({
  workflows,
  instances,
  activeWorkflowId,
  onSelectWorkflow,
  activeInstanceId,
  onSelectInstance,
  onChanged,
}: {
  workflows: WorkflowResponse[];
  instances: InstanceResponse[];
  activeWorkflowId: string;
  onSelectWorkflow: (workflowId: string) => void;
  activeInstanceId: string;
  onSelectInstance: (instanceId: string) => void;
  onChanged: () => void;
}) => {
  const [name, setName] = useState("");
  const [dataText, setDataText] = useState('{\n  "amount": 50\n}');
  const [inputText, setInputText] = useState("{}");
  const createMutation = useMutation({
    mutationFn: ({
      workflowId,
      instanceName,
      data,
    }: {
      workflowId: string;
      instanceName: string;
      data: string;
    }) =>
      createInstance(workflowId, {
        name: instanceName,
        data: parseObject(data),
      }),
    onSuccess: (instance) => {
      onSelectInstance(instance.id);
      onChanged();
      setName("");
    },
  });
  const transitionMutation = useMutation({
    mutationFn: ({
      instanceId,
      transitionId,
      input,
    }: {
      instanceId: string;
      transitionId: string;
      input: string;
    }) =>
      requestTransition(instanceId, {
        request_id: crypto.randomUUID(),
        transition_id: transitionId,
        input: parseObject(input),
      }),
    onSuccess: onChanged,
  });
  const instance =
    instances.find((candidate) => candidate.id === activeInstanceId) ??
    instances[0];
  const workflow = workflows.find(
    (candidate) => candidate.id === instance?.workflow_id,
  );
  const availableTransitions = (workflow?.transitions ?? []).filter(
    (transition) =>
      transition.from_phase === instance?.current_phase &&
      transition.active_rule_id,
  );

  return (
    <Panel
      title="Workflow instances"
      description="Create an object, inspect its data, and request an allowed transition."
    >
      <form
        className="mb-5 grid items-end gap-3 rounded-lg bg-slate-50 p-3 lg:grid-cols-4"
        onSubmit={(event) => {
          event.preventDefault();
          createMutation.mutate({
            workflowId: activeWorkflowId,
            instanceName: name,
            data: dataText,
          });
        }}
      >
        <Field label="Workflow">
          <select
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            value={activeWorkflowId}
            onChange={(event) => onSelectWorkflow(event.target.value)}
            required
          >
            {workflows.length === 0 ? (
              <option value="">Create a workflow first</option>
            ) : null}
            {workflows.map((candidate) => (
              <option key={candidate.id} value={candidate.id}>
                {candidate.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Instance name">
          <TextInput
            value={name}
            onChange={(event) => setName(event.target.value)}
            required
            placeholder="Order 42"
          />
        </Field>
        <Field label="Data (JSON)">
          <TextArea
            value={dataText}
            onChange={(event) => setDataText(event.target.value)}
            rows={2}
            spellCheck={false}
          />
        </Field>
        <Button
          type="submit"
          disabled={mutationDisabled(
            createMutation.isPending,
            activeWorkflowId,
          )}
        >
          {createMutation.isPending ? "Creating…" : "Create instance"}
        </Button>
      </form>
      <ErrorMessage error={createMutation.error ?? transitionMutation.error} />
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-2">
          {instances.length === 0 ? (
            <p className="text-sm text-slate-500">No instances yet.</p>
          ) : null}
          {instances.map((candidate) => (
            <button
              key={candidate.id}
              type="button"
              className={`w-full rounded-lg border p-3 text-left transition ${candidate.id === instance?.id ? "border-indigo-400 bg-indigo-50" : "border-slate-200 hover:bg-slate-50"}`}
              onClick={() => onSelectInstance(candidate.id)}
            >
              <span className="flex items-center justify-between gap-2">
                <span className="font-medium text-slate-900">
                  {candidate.name}
                </span>
                <Badge
                  tone={candidate.status === "completed" ? "green" : "indigo"}
                >
                  {candidate.status}
                </Badge>
              </span>
              <span className="mt-1 block text-sm text-slate-600">
                {workflows.find((item) => item.id === candidate.workflow_id)
                  ?.name ?? candidate.workflow_id}{" "}
                · {candidate.current_phase} · v{candidate.version}
              </span>
            </button>
          ))}
        </div>
        {instance ? (
          <div className="space-y-3 rounded-lg border border-slate-200 p-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="font-semibold text-slate-900">{instance.name}</h3>
              <Badge tone="indigo">{instance.current_phase}</Badge>
            </div>
            <JsonBlock value={instance.data} />
            <Field label="Transition input (JSON)">
              <TextArea
                value={inputText}
                onChange={(event) => setInputText(event.target.value)}
                rows={3}
                spellCheck={false}
              />
            </Field>
            {availableTransitions.length === 0 ? (
              <p className="text-sm text-slate-500">
                No active-rule transitions are available from this phase.
              </p>
            ) : null}
            <div className="flex flex-wrap gap-2">
              {availableTransitions.map((transition) => (
                <Button
                  key={transition.id}
                  disabled={transitionMutation.isPending}
                  onClick={() =>
                    transitionMutation.mutate({
                      instanceId: instance.id,
                      transitionId: transition.id,
                      input: inputText,
                    })
                  }
                >
                  {transition.name}: {transition.from_phase} →{" "}
                  {transition.to_phase}
                  {transition.requires_approval ? " (approval)" : ""}
                </Button>
              ))}
            </div>
          </div>
        ) : null}
      </div>
    </Panel>
  );
};

const mutationDisabled = (pending: boolean, workflowId: string) =>
  pending || !workflowId;
