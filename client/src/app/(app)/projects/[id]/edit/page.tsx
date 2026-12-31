import type { Metadata } from "next";

import { NumberingProvider } from "@/components/numbering";
import {
  getNumbering,
  getProjectRules,
  getProjectWorkflow,
  listModels,
  listUnofferedModels,
  listWorkflows,
} from "@/lib/api";
import { afterJobs } from "@/lib/after-jobs";
import { unlessMissing } from "@/lib/not-found";
import { loadSavedProject } from "@/lib/saved-project";
import { editsWait } from "@/lib/scene-board";
import { getSessionToken, requireUser } from "@/lib/session";
import { rulesFor } from "@/lib/workflow";

import ProjectForm from "../../_form/project-form";
import { LiveJobs } from "../live-jobs";
import { saveProject } from "./actions";

export const metadata: Metadata = {
  title: "Edit project · Mythra",
};

export default async function EditProjectPage({ params }: PageProps<"/projects/[id]/edit">) {
  await requireUser();
  const { id } = await params;
  const token = (await getSessionToken())!;
  // The project's unfinished jobs first, as on its other pages (afterJobs): a script being written adds to the bible,
  // so a form opened with no job left starts from all they made. Then, like the new-project page, the models that can't
  // run now, which say why, and those no client lists, since the project can use one that's still its type's default.
  const [jobs, [models, unoffered, rules, workflows, saved, workflow, numbering]] = await afterJobs(token, id, () =>
    Promise.all([
      listModels(token),
      listUnofferedModels(token),
      getProjectRules(token),
      listWorkflows(token),
      loadSavedProject(token, id),
      getProjectWorkflow(token, id),
      getNumbering(token, id),
    ]),
  ).catch(unlessMissing);
  return (
    // Which scenes' scripts use what's removed is told by their places, and so is what the jobs are making.
    <NumberingProvider numbering={numbering}>
      <ProjectForm
        models={models}
        unoffered={unoffered}
        rules={rules}
        action={saveProject.bind(null, saved.id)}
        saved={saved}
        workflows={workflows}
        workflow={workflow}
        // The API refuses to delete an entry whose image is being made, and any save while a script is written, which
        // this waits for. By the page's own jobs, as they come with what the script added.
        waits={editsWait(jobs)}
        notice={<LiveJobs projectId={saved.id} jobs={jobs} steps={rulesFor(rules, workflow).steps} inForm />}
      />
    </NumberingProvider>
  );
}
