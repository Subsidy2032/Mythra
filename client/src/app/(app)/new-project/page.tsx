import type { Metadata } from "next";

import { getProjectRules, getResolvedWorkflow, listModels, listWorkflows } from "@/lib/api";
import { initialSeeds } from "@/lib/project-form";
import { getSessionToken, requireUser } from "@/lib/session";

import ProjectForm from "../projects/_form/project-form";
import { createNewProject } from "./actions";

export const metadata: Metadata = {
  title: "New project · Mythra",
};

/** The form for a new project. Its address isn't under /projects/, where any word can be a project's ID. */
export default async function NewProjectPage() {
  await requireUser();
  // Only models that can run: their platform has a client for their type. Voices are listed by the fields that ask.
  const token = (await getSessionToken())!;
  const [models, rules, workflows] = await Promise.all([listModels(token), getProjectRules(token), listWorkflows(token)]);
  // The default workflow, with its choices' defaults.
  const workflow = await getResolvedWorkflow(token, workflows[0].id, {});
  // Picked here rather than in the form, which would pick others in the browser than it rendered with.
  const seeds = initialSeeds(rules.model_types, rules.max_seed);
  return (
    <ProjectForm
      models={models}
      rules={rules}
      action={createNewProject}
      seeds={seeds}
      workflows={workflows}
      workflow={workflow}
    />
  );
}
