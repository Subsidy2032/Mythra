import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { ApiError, getProjectRules, getProjectWorkflow, listModels, listWorkflows } from "@/lib/api";
import { loadSavedProject } from "@/lib/saved-project";
import { getSessionToken, requireUser } from "@/lib/session";

import ProjectForm from "../../_form/project-form";
import { saveProject } from "./actions";

export const metadata: Metadata = {
  title: "Edit project · Mythra",
};

export default async function EditProjectPage({ params }: PageProps<"/projects/[id]/edit">) {
  await requireUser();
  const { id } = await params;
  const token = (await getSessionToken())!;
  // Like the new-project page: only models that can run.
  const [models, rules, workflows] = await Promise.all([listModels(token), getProjectRules(token), listWorkflows(token)]);
  const [saved, workflow] = await Promise.all([
    loadSavedProject(token, id, rules),
    getProjectWorkflow(token, id),
  ]).catch((error) => {
    if (error instanceof ApiError && error.status === 404) notFound();
    throw error;
  });
  return (
    <ProjectForm
      models={models}
      rules={rules}
      action={saveProject.bind(null, saved.id)}
      saved={saved}
      workflows={workflows}
      workflow={workflow}
    />
  );
}
