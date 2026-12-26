import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { NumberingProvider } from "@/components/numbering";
import { ApiError, getNumbering, getProjectRules, getProjectWorkflow, listModels, listWorkflows } from "@/lib/api";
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
  // Like the new-project page: with the models that can't run now, which say why.
  const [models, rules, workflows] = await Promise.all([listModels(token), getProjectRules(token), listWorkflows(token)]);
  const [saved, workflow, numbering] = await Promise.all([
    loadSavedProject(token, id, rules),
    getProjectWorkflow(token, id),
    getNumbering(token, id),
  ]).catch((error) => {
    if (error instanceof ApiError && error.status === 404) notFound();
    throw error;
  });
  return (
    // Which scenes' scripts use what's removed is told by their places.
    <NumberingProvider numbering={numbering}>
      <ProjectForm
        models={models}
        rules={rules}
        action={saveProject.bind(null, saved.id)}
        saved={saved}
        workflows={workflows}
        workflow={workflow}
      />
    </NumberingProvider>
  );
}
