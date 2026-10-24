import type { Metadata } from "next";

import { getProjectRules, listModels } from "@/lib/api";
import { initialSeeds } from "@/lib/project-form";
import { getSessionToken, requireUser } from "@/lib/session";

import ProjectForm from "../_form/project-form";
import { createNewProject } from "./actions";

export const metadata: Metadata = {
  title: "New project · Mythra",
};

export default async function NewProjectPage() {
  await requireUser();
  // Only models that can run: their platform has a client for their type. Voices are listed by the fields that ask.
  const token = (await getSessionToken())!;
  const [models, rules] = await Promise.all([listModels(token), getProjectRules(token)]);
  // Picked here rather than in the form, which would pick others in the browser than it rendered with.
  const seeds = initialSeeds(rules.model_types, rules.max_seed);
  return <ProjectForm models={models} rules={rules} action={createNewProject} seeds={seeds} />;
}
