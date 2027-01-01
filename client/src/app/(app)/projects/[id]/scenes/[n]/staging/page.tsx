import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { NamesProvider } from "@/components/names";
import { NumberingProvider } from "@/components/numbering";
import { afterJobs } from "@/lib/after-jobs";
import {
  getNumbering,
  getProject,
  getProjectRules,
  getProjectWorkflow,
  getSceneCosts,
} from "@/lib/api";
import { aspectOf } from "@/lib/crop";
import { sceneNumberOf, unlessMissing, unlessNoSuchScene } from "@/lib/not-found";
import { placeName } from "@/lib/scene-board";
import { getSessionToken, requireUser } from "@/lib/session";
import { rulesFor, stagingStep } from "@/lib/workflow";

import { saveSceneStaging } from "./actions";
import { readStaged, shownShots } from "./read";
import { StagingForm } from "./staging-form";

export const metadata: Metadata = {
  title: "Staging · Mythra",
};

/**
 * The people, props and cameras of the scene's staged shots, moved by hand: where a scene is staged in 3D, and back to
 * the scene while it isn't staged yet. ?shot= says which shot is shown first, and so which staging: that of the shot's
 * place, or without one, or for a shot at a place the scene isn't staged at, that of the first place it's staged at.
 */
export default async function StagingPage({ params, searchParams }: PageProps<"/projects/[id]/scenes/[n]/staging">) {
  await requireUser();
  const { id, n } = await params;
  const scene = sceneNumberOf(n);
  const { shot } = await searchParams;
  const token = (await getSessionToken())!;
  const [jobs, [project, allRules, workflow, [read, costs], numbering]] = await afterJobs(token, id, () =>
    Promise.all([
      getProject(token, id),
      getProjectRules(token),
      getProjectWorkflow(token, id),
      // The scene's own reads, together: a number no scene can have is refused by whichever of them answers first.
      Promise.all([readStaged(token, id, scene, shot), getSceneCosts(token, id, scene)]).catch(unlessNoSuchScene),
      getNumbering(token, id),
    ]),
  ).catch(unlessMissing);
  const rules = rulesFor(allRules, workflow);
  if (!stagingStep(rules.steps)) notFound();
  const shown = shownShots(read);
  if (!shown) redirect(`/projects/${encodeURIComponent(project.id)}/scenes/${scene}`);
  const { staging, parts, shots } = shown;
  return (
    <NamesProvider names={workflow.names}>
      <NumberingProvider numbering={numbering} scene={scene}>
        <StagingForm
          projectId={project.id}
          projectTitle={project.title}
          scene={scene}
          aspect={aspectOf(project.aspect_ratio)}
          shots={shots}
          place={placeName(project, staging.location)!}
          asked={typeof shot === "string" ? shot : null}
          first={shots.find((each) => each.id === shot)?.id ?? shots[0].id}
          saved={{ staging, parts }}
          steps={rules.steps}
          limits={rules.staging}
          mustMatch={project.props.filter((prop) => prop.must_match).map((prop) => prop.id)}
          costs={costs}
          jobs={jobs}
          action={saveSceneStaging.bind(null, project.id, scene)}
        />
      </NumberingProvider>
    </NamesProvider>
  );
}
