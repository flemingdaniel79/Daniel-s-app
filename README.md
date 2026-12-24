# Phaseflow

Phaseflow is a Mistral Studio App for controlling object and workflow phase transitions with versioned, restricted Python rules. It combines a TanStack Start web console, FastAPI, Postgres, and a durable Mistral Workflows worker.

## What it does

- Define workflows, phases, and allowed transitions in the web console.
- Write and test pure Python `evaluate(context)` rules against sample JSON.
- Save immutable draft rule versions and activate one version per transition.
- Create workflow instances and request transitions with idempotent request IDs.
- Require human approval for selected transitions.
- Inspect live run status, rule results, instance data, and audit events.
- Bootstrap the first signed-in user as the initial admin, then manage other admins in the console.

Admins control definitions, rules, and approvals. Other signed-in workspace users can create instances, request transitions, and inspect status and history.

## Rule contract

A rule contains exactly one function:

```python
def evaluate(context):
    amount = get(context["data"], "amount", 0)
    if amount < 100:
        return {
            "allowed": True,
            "reason": "Within the automatic limit",
            "patch": {"evaluated": True},
            "next_phase": context["target_phase"],
        }
    return {
        "allowed": False,
        "reason": "Manual review is required",
        "patch": {},
        "next_phase": None,
    }
```

The context contains `instance_id`, `workflow_id`, `transition_id`, `data`, `input`, `current_phase`, `target_phase`, and `requested_by`.

The result contains:

- `allowed`: whether the transition may continue.
- `reason`: a short explanation shown in the run history.
- `patch`: a JSON object merged into instance data after all checks and approvals pass.
- `next_phase`: `null` or the transition's defined target. Other targets are rejected.

Rules run in a separate Python process with a small AST allowlist, a minimal builtin set, JSON-only inputs, and time and memory limits. Imports, attribute access, private names, loops, file access, network access, connectors, and secrets are unavailable. This is a restricted rule engine for trusted admins, not a sandbox for hostile multi-tenant code.

Each run pins the active rule version and the instance data/version captured at request time. Applying a transition is idempotent and uses optimistic concurrency checks.

## Local development

Install the workspace and start the local Postgres required by the app:

```bash
bun run install-all
mistral dev
```

Set `MISTRAL_API_KEY` in the generated, gitignored `.env` before starting the worker. Never commit that file or share its values in chat. Open the gateway URL printed by `mistral dev`.

Apply database migrations with:

```bash
bunx nx run db:migrate
```

## Checks

```bash
bun run check
bun run test
bunx nx run worker:semgrep
bunx tsc --noEmit -p apps/web/tsconfig.json
bunx oxlint apps/web/src/phaseflow apps/web/src/routes/index.tsx
```

The default test targets skip live-Postgres contract tests. To run those tests, provide a loopback Postgres `DATABASE_URL`, set `RUN_PG_CONTRACT=1`, and run:

```bash
bash tools/uv.sh run --no-sync pytest -q -o asyncio_mode=auto packages/py/phaseflow/tests/test_store_pg.py
bash tools/uv.sh run --no-sync pytest -q -o asyncio_mode=auto -p mistralai_capabilities.workflows.testing apps/worker/tests/test_transition_workflow.py
```

The workflow suite uses the SDK's in-memory Temporal test worker with the real activities and database. It covers direct transitions, approval signals, and denial behavior.

## Deployment

Managed Apps require pay-as-you-go or Enterprise. The GitHub repository must be visible to the Mistral GitHub App, and deployment builds a pushed commit:

```bash
mistral deploy --name phaseflow --yes --json
```

Set any required `MISTRAL_API_KEY` values in Studio's app and worker secret settings; `.env` is not deployed. The first deployment creates the managed Postgres database and the hardened workflow worker. No schedule, webhook, external connector, or external side effect is configured by default.
