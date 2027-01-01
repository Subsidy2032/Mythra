import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { NamesProvider } from "@/components/names";
import { NumberingProvider } from "@/components/numbering";
import { afterJobs } from "@/lib/after-jobs";
import {
  ApiError,
  getNumbering,
  getProject,
  getProjectRules,
  getProjectWorkflow,
  getSceneCosts,
  getScript,
  getStaging,
  getStagingParts,
  type Script,
} from "@/lib/api";
import { aspectOf } from "@/lib/crop";
import { sceneNumberOf, unlessMissing, unlessNoSuchScene } from "@/lib/not-found";
import { getSessionToken, requireUser } from "@/lib/session";
import { rulesFor, stagingStep } from "@/lib/workflow";

import { saveSceneStaging } from "./actions";
import { StagingForm } from "./staging-form";

export const metadata: Metadata = {
  title: "Staging · Mythra",
};

/** Null for what a scene doesn't have yet (409), or that a project that isn't staged in 3D never has (400). */
function unlessNone(error: unknown): null {
  if (error instanceof ApiError && (error.status === 409 || error.status === 400)) return null;
  throw error;
}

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
  // What there is to draw before the staging itself, since it says which take both are of: one saved between the two is
  // then shown under the number of the take before, which isn't in use any more, and never saved over as if it were known.
  const readAt = async (location?: string) => {
    const parts = await getStagingParts(token, id, scene, location).catch(unlessNone);
    return { parts, staging: await getStaging(token, id, scene, location).catch(unlessNone) };
  };
  // For a shot, the script comes before both, since it says the shot's place.
  const readStaged = async (reading: Promise<Script | null>) => {
    const location = shot ? (await reading)?.shots.find((each) => each.id === shot)?.location : null;
    const there = location ? await readAt(location) : null;
    if (there?.parts) return there;
    const only = await readAt();
    if (only.parts) return only;
    // The API has no one staging to give of several: the first there is, in the script's order.
    for (const other of new Set((await reading)?.shots.map((each) => each.location))) {
      const first = other && other !== location ? await readAt(other) : null;
      if (first?.parts) return first;
    }
    return only;
  };
  const [jobs, [project, allRules, workflow, [script, costs, { staging, parts }], numbering]] = await afterJobs(token, id, () => {
    const reading = getScript(token, id, scene).catch(unlessNone);
    return Promise.all([
      getProject(token, id),
      getProjectRules(token),
      getProjectWorkflow(token, id),
      // The scene's own reads, together: a number no scene can have is refused by whichever of them answers first.
      Promise.all([
        reading,
        getSceneCosts(token, id, scene),
        readStaged(reading),
      ]).catch(unlessNoSuchScene),
      getNumbering(token, id),
    ]);
  }).catch(unlessMissing);
  const rules = rulesFor(allRules, workflow);
  if (!stagingStep(rules.steps)) notFound();
  // The staged shots with a camera, in the script's order: what there is to draw leaves out one that has left the place.
  const shots = (script?.shots ?? []).flatMap(({ id: shotId, visual, characters }) =>
    shotId && staging?.shots[shotId] && parts?.shots[shotId] ? [{ id: shotId, visual, characters }] : [],
  );
  if (!staging || !parts || !shots.length) redirect(`/projects/${encodeURIComponent(project.id)}/scenes/${scene}`);
  return (
    <NamesProvider names={workflow.names}>
      <NumberingProvider numbering={numbering} scene={scene}>
        <StagingForm
          projectId={project.id}
          projectTitle={project.title}
          scene={scene}
          aspect={aspectOf(project.aspect_ratio)}
          shots={shots}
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
