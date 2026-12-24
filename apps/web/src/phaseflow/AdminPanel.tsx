import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { addAdmin, listAdmins } from "./api";
import {
  Button,
  ErrorMessage,
  Field,
  Panel,
  TextInput,
  formatDate,
} from "./ui";

export const AdminPanel = ({ onChanged }: { onChanged: () => void }) => {
  const adminsQuery = useQuery({ queryKey: ["admins"], queryFn: listAdmins });
  const [userId, setUserId] = useState("");
  const [email, setEmail] = useState("");
  const mutation = useMutation({
    mutationFn: addAdmin,
    onSuccess: () => {
      onChanged();
      setUserId("");
      setEmail("");
    },
  });

  return (
    <Panel
      title="Phaseflow admins"
      description="Admins manage workflow definitions, Python rules, and approvals."
    >
      <form
        className="mb-4 grid items-end gap-3 sm:grid-cols-3"
        onSubmit={(event) => {
          event.preventDefault();
          mutation.mutate({ user_id: userId, email: email || null });
        }}
      >
        <Field label="Mistral user ID">
          <TextInput
            value={userId}
            onChange={(event) => setUserId(event.target.value)}
            required
          />
        </Field>
        <Field label="Email (optional)">
          <TextInput
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </Field>
        <Button type="submit" disabled={mutation.isPending}>
          Add admin
        </Button>
      </form>
      <ErrorMessage error={mutation.error ?? adminsQuery.error} />
      <div className="space-y-2">
        {adminsQuery.data?.map((admin) => (
          <div
            key={admin.user_id}
            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 p-3 text-sm"
          >
            <span className="font-medium text-slate-900">
              {admin.email ?? admin.user_id}
            </span>
            <span className="text-xs text-slate-500">
              {admin.user_id} · since {formatDate(admin.created_at)}
            </span>
          </div>
        ))}
      </div>
    </Panel>
  );
};
