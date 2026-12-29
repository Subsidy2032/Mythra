import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { NumberingProvider } from "@/components/numbering";
import {
  ApiError,
  getNumbering,
  getProjectRules,
  getProjectWorkflow,
  listModels,
  listUnofferedModels,
  listWorkflows,
} from "@/lib/api";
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
  // Like the new-project page: with the models that can't run now, which say why, and those no client lists, since the
  // project can use one that's still its type's default.
  const [models, unoffered, rules, workflows] = await Promise.all([
    listModels(token),
    listUnofferedModels(token),
    getProjectRules(token),
    listWorkflows(token),
  ]);
  const [saved, workflow, numbering] = await Promise.all([
    loadSavedProject(token, id),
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
        unoffered={unoffered}
        rules={rules}
        action={saveProject.bind(null, saved.id)}
        saved={saved}
        workflows={workflows}
        workflow={workflow}
      />
    </NumberingProvider>
  );
}
