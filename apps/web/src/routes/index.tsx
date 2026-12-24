import { createFileRoute } from "@tanstack/react-router";

import { PhaseflowApp } from "@/phaseflow/PhaseflowApp";

export const Route = createFileRoute("/")({
  component: PhaseflowApp,
});
