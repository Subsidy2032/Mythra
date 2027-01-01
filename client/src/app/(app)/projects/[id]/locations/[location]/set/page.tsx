import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";

import { NamesProvider } from "@/components/names";
import { afterJobs } from "@/lib/after-jobs";
import {
  ApiError,
  getNumbering,
  getProject,
  getProjectRules,
  getProjectWorkflow,
  getSet,
  getSetParts,
} from "@/lib/api";
import { unlessMissing } from "@/lib/not-found";
import { outputKey } from "@/lib/scene-board";
import { getSessionToken, requireUser } from "@/lib/session";
import { rulesFor, setStep } from "@/lib/workflow";

import { keeping } from "../../../keeping";
import { saveLocationSet } from "./actions";
import { SetForm } from "./set-form";

export const metadata: Metadata = {
  title: "Set · Mythra",
};

/** Null for what a place doesn't have yet (409), or that a project that isn't staged in 3D never has (400). */
function unlessNone(error: unknown): null {
  if (error instanceof ApiError && (error.status === 409 || error.status === 400)) return null;
  throw error;
}

/**
 * The furniture of a location's set, changed by hand on the plan of its floor: where the project is staged in 3D, and
 * back to the set's takes while the location has none, or has it turned off.
 */
export default async function SetPage(props: PageProps<"/projects/[id]/locations/[location]/set">) {
  return keeping(() => load(props));
}

async function load({ params }: PageProps<"/projects/[id]/locations/[location]/set">) {
  await requireUser();
  const { id, location } = await params;
  const token = (await getSessionToken())!;
  // What there is to draw before the set itself, since it says which take both are of: one saved between the two is then
  // shown under the number of the take before, which isn't in use any more, and never saved over as if it were known.
  const readSet = async () => {
    const parts = await getSetParts(token, id, location).catch(unlessNone);
    return { parts, set: await getSet(token, id, location).catch(unlessNone) };
  };
  const [jobs, [project, allRules, workflow, { set, parts }, numbering]] = await afterJobs(token, id, () =>
    Promise.all([
      getProject(token, id),
      getProjectRules(token),
      getProjectWorkflow(token, id),
      readSet(),
      getNumbering(token, id),
    ]),
  ).catch(unlessMissing);
  const rules = rulesFor(allRules, workflow);
  const step = setStep(rules.steps);
  const place = project.locations.find((each) => each.id === location);
  if (!step || !place) notFound();
  const target = { scene: null, shot: null, effect: null, asset_kind: "location" as const, asset_id: location, image: null };
  const output = new URLSearchParams({ output: outputKey({ step: step.name, target }) });
  const takes = `/projects/${encodeURIComponent(project.id)}?${output}`;
  if (!set || !parts) redirect(takes);
  return (
    <NamesProvider names={workflow.names}>
      <SetForm
        projectId={project.id}
        projectTitle={project.title}
        location={{ id: location, name: place.name }}
        saved={{ set, parts }}
        steps={rules.steps}
        limits={rules.staging}
        numbering={numbering}
        jobs={jobs}
        takes={takes}
        action={saveLocationSet.bind(null, project.id, location, takes)}
      />
    </NamesProvider>
  );
}
