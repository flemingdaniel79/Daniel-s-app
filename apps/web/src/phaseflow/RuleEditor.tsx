import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import type { TransitionResponse, WorkflowResponse } from "@/api/generated";

import { activateRule, createRule, testRule } from "./api";
import {
  Badge,
  Button,
  DEFAULT_RULE,
  ErrorMessage,
  Field,
  JsonBlock,
  Panel,
  TextArea,
  TextInput,
  parseObject,
} from "./ui";

const contextFor = (transition: TransitionResponse | undefined) =>
  JSON.stringify(
    {
      data: { amount: 50 },
      input: {},
      current_phase: transition?.from_phase ?? "draft",
      target_phase: transition?.to_phase ?? "review",
    },
    null,
    2,
  );

export const RuleEditor = ({
  workflows,
  activeWorkflowId,
  isAdmin,
  onChanged,
}: {
  workflows: WorkflowResponse[];
  activeWorkflowId: string;
  isAdmin: boolean;
  onChanged: () => void;
}) => {
  const workflow = workflows.find(
    (candidate) => candidate.id === activeWorkflowId,
  );
  const transitions = workflow?.transitions ?? [];
  const [selectedTransitionId, setSelectedTransitionId] = useState("");
  const transition =
    transitions.find((candidate) => candidate.id === selectedTransitionId) ??
    transitions[0];
  const rules = transition?.rules ?? [];
  const [source, setSource] = useState(DEFAULT_RULE);
  const [contextText, setContextText] = useState(contextFor(transition));
  const testMutation = useMutation({
    mutationFn: ({ code, context }: { code: string; context: string }) =>
      testRule({ source: code, context: parseObject(context) }),
  });
  const saveMutation = useMutation({
    mutationFn: ({
      transitionId,
      code,
      activate,
    }: {
      transitionId: string;
      code: string;
      activate: boolean;
    }) => createRule(transitionId, { source: code, activate }),
    onSuccess: onChanged,
  });
  const activateMutation = useMutation({
    mutationFn: activateRule,
    onSuccess: onChanged,
  });

  const chooseTransition = (transitionId: string) => {
    setSelectedTransitionId(transitionId);
    const next = transitions.find((candidate) => candidate.id === transitionId);
    setContextText(contextFor(next));
  };

  return (
    <Panel
      title="Python transition rules"
      description="Pure evaluate(context) functions. Imports, attributes, files, network, and private names are blocked."
    >
      <div className="mb-4 grid gap-3 sm:grid-cols-2">
        <Field label="Workflow">
          <TextInput
            value={workflow?.name ?? "No workflow selected"}
            readOnly
            aria-label="Selected workflow"
          />
        </Field>
        <Field label="Transition">
          <select
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
            value={transition?.id ?? ""}
            onChange={(event) => chooseTransition(event.target.value)}
            disabled={!transitions.length}
          >
            {transitions.length ? null : (
              <option value="">Create a workflow first</option>
            )}
            {transitions.map((candidate) => (
              <option key={candidate.id} value={candidate.id}>
                {candidate.name}: {candidate.from_phase} → {candidate.to_phase}
              </option>
            ))}
          </select>
        </Field>
      </div>
      {isAdmin && transition ? (
        <div className="space-y-3">
          <Field label="Rule source">
            <TextArea
              value={source}
              onChange={(event) => setSource(event.target.value)}
              rows={16}
              spellCheck={false}
            />
          </Field>
          <Field label="Sample context (JSON)">
            <TextArea
              value={contextText}
              onChange={(event) => setContextText(event.target.value)}
              rows={8}
              spellCheck={false}
            />
          </Field>
          <div className="flex flex-wrap gap-2">
            <Button
              variant="secondary"
              disabled={testMutation.isPending}
              onClick={() =>
                testMutation.mutate({ code: source, context: contextText })
              }
            >
              {testMutation.isPending ? "Testing…" : "Test rule"}
            </Button>
            <Button
              variant="secondary"
              disabled={saveMutation.isPending}
              onClick={() =>
                saveMutation.mutate({
                  transitionId: transition.id,
                  code: source,
                  activate: false,
                })
              }
            >
              Save draft
            </Button>
            <Button
              disabled={saveMutation.isPending}
              onClick={() =>
                saveMutation.mutate({
                  transitionId: transition.id,
                  code: source,
                  activate: true,
                })
              }
            >
              Save & activate
            </Button>
          </div>
          <p className="text-xs text-slate-500">
            next_phase may be null or the transition target. patch is merged
            into the instance data only after approval.
          </p>
          <ErrorMessage
            error={
              testMutation.error ?? saveMutation.error ?? activateMutation.error
            }
          />
          {testMutation.data ? (
            <div className="space-y-2 rounded-lg border border-slate-200 p-3">
              <Badge tone={testMutation.data.valid ? "green" : "rose"}>
                {testMutation.data.valid ? "Valid rule" : "Rule failed"}
              </Badge>
              {testMutation.data.error ? (
                <p className="text-sm text-rose-700">
                  {testMutation.data.error}
                </p>
              ) : null}
              {testMutation.data.result ? (
                <JsonBlock value={testMutation.data.result} />
              ) : null}
            </div>
          ) : null}
        </div>
      ) : (
        <p className="text-sm text-slate-500">
          Admin access is required to edit or test rules.
        </p>
      )}
      {transition ? (
        <div className="mt-5 space-y-2">
          <h3 className="text-sm font-semibold text-slate-800">
            Version history
          </h3>
          {rules.length === 0 ? (
            <p className="text-sm text-slate-500">No rules saved yet.</p>
          ) : null}
          {rules.map((rule) => (
            <details
              key={rule.id}
              className="rounded-lg border border-slate-200 p-3"
            >
              <summary className="flex cursor-pointer items-center justify-between gap-2 text-sm">
                <span>Version {rule.version}</span>
                <span className="flex items-center gap-2">
                  {rule.is_active ? (
                    <Badge tone="green">Active</Badge>
                  ) : (
                    <Badge>Draft</Badge>
                  )}
                  {isAdmin && !rule.is_active ? (
                    <Button
                      variant="secondary"
                      className="px-2 py-1 text-xs"
                      disabled={activateMutation.isPending}
                      onClick={(event) => {
                        event.preventDefault();
                        activateMutation.mutate(rule.id);
                      }}
                    >
                      Activate
                    </Button>
                  ) : null}
                </span>
              </summary>
              <pre className="mt-3 max-h-64 overflow-auto rounded-lg bg-slate-950 p-3 text-xs text-slate-100">
                {rule.source}
              </pre>
            </details>
          ))}
        </div>
      ) : null}
    </Panel>
  );
};
