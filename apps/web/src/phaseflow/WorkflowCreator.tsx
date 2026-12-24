import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { createWorkflow } from "./api";
import { Button, ErrorMessage, Field, Panel, TextInput } from "./ui";

type TransitionDraft = {
  id: number;
  name: string;
  fromPhase: string;
  toPhase: string;
  requiresApproval: boolean;
};

export const WorkflowCreator = ({
  onCreated,
  onChanged,
}: {
  onCreated: (workflowId: string) => void;
  onChanged: () => void;
}) => {
  const nextId = useRef(2);
  const [name, setName] = useState("");
  const [phases, setPhases] = useState("draft, review, approved");
  const [initialPhase, setInitialPhase] = useState("draft");
  const [transitions, setTransitions] = useState<TransitionDraft[]>([
    {
      id: 1,
      name: "submit",
      fromPhase: "draft",
      toPhase: "review",
      requiresApproval: false,
    },
  ]);
  const mutation = useMutation({
    mutationFn: createWorkflow,
    onSuccess: (workflow) => {
      onCreated(workflow.id);
      onChanged();
      setName("");
    },
  });

  const update = (id: number, patch: Partial<TransitionDraft>) => {
    setTransitions((current) =>
      current.map((transition) =>
        transition.id === id ? { ...transition, ...patch } : transition,
      ),
    );
  };

  return (
    <Panel
      title="Create a workflow"
      description="Define phases and the transitions people can request."
    >
      <form
        className="space-y-4"
        onSubmit={(event) => {
          event.preventDefault();
          mutation.mutate({
            name,
            phases: phases
              .split(",")
              .map((phase) => phase.trim())
              .filter(Boolean),
            initial_phase: initialPhase,
            transitions: transitions.map((transition) => ({
              name: transition.name,
              from_phase: transition.fromPhase,
              to_phase: transition.toPhase,
              requires_approval: transition.requiresApproval,
            })),
          });
        }}
      >
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name">
            <TextInput
              value={name}
              onChange={(event) => setName(event.target.value)}
              required
              placeholder="Purchase approval"
            />
          </Field>
          <Field label="Initial phase">
            <TextInput
              value={initialPhase}
              onChange={(event) => setInitialPhase(event.target.value)}
              required
            />
          </Field>
        </div>
        <Field label="Phases (comma separated)">
          <TextInput
            value={phases}
            onChange={(event) => setPhases(event.target.value)}
            required
          />
        </Field>
        <div className="space-y-3">
          {transitions.map((transition) => (
            <div
              key={transition.id}
              className="grid items-end gap-2 rounded-lg border border-slate-200 p-3 sm:grid-cols-2 lg:grid-cols-5"
            >
              <Field label="Name">
                <TextInput
                  value={transition.name}
                  onChange={(event) =>
                    update(transition.id, { name: event.target.value })
                  }
                  required
                />
              </Field>
              <Field label="From">
                <TextInput
                  value={transition.fromPhase}
                  onChange={(event) =>
                    update(transition.id, { fromPhase: event.target.value })
                  }
                  required
                />
              </Field>
              <Field label="To">
                <TextInput
                  value={transition.toPhase}
                  onChange={(event) =>
                    update(transition.id, { toPhase: event.target.value })
                  }
                  required
                />
              </Field>
              <label className="flex items-center gap-2 pb-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={transition.requiresApproval}
                  onChange={(event) =>
                    update(transition.id, {
                      requiresApproval: event.target.checked,
                    })
                  }
                />
                Approval
              </label>
              <Button
                type="button"
                variant="secondary"
                disabled={transitions.length === 1}
                onClick={() =>
                  setTransitions((current) =>
                    current.filter(
                      (candidate) => candidate.id !== transition.id,
                    ),
                  )
                }
              >
                Remove
              </Button>
            </div>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="secondary"
            onClick={() => {
              const id = nextId.current;
              nextId.current += 1;
              setTransitions((current) => [
                ...current,
                {
                  id,
                  name: "",
                  fromPhase: initialPhase,
                  toPhase: "",
                  requiresApproval: false,
                },
              ]);
            }}
          >
            Add transition
          </Button>
          <Button type="submit" disabled={mutation.isPending}>
            {mutation.isPending ? "Creating…" : "Create workflow"}
          </Button>
        </div>
        <ErrorMessage error={mutation.error} />
      </form>
    </Panel>
  );
};
