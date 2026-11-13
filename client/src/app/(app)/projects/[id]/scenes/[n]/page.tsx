import type { CSSProperties } from "react";
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import {
  ApiError,
  getProject,
  getProjectRules,
  getScene,
  getSceneLength,
  getSceneStatus,
  getScript,
  listJobs,
  type SceneLength,
  type Script,
} from "@/lib/api";
import { buildBoard, runSummary, waitingOnUser } from "@/lib/scene-board";
import { getSessionToken, requireUser } from "@/lib/session";

import { LiveJobs } from "../../live-jobs";
import { OutputDrawer } from "../../output-drawer";
import { EditorLoader } from "./_editor/editor-loader";
import { SceneHeader } from "./scene-header";
import styles from "./scene.module.css";
import { ScenePlayer } from "./scene-player";
import { ScriptCard } from "./script-card";
import { StepStrip } from "./step-strip";
import { ReferenceStrip, SceneSound, Storyboard } from "./storyboard";

export const metadata: Metadata = {
  title: "Scene · Mythra",
};

/**
 * The scene's storyboard: its script, the steps' progress, the whole scene put together, a row per shot with each step's
 * output, and its sound. ?output= opens an output's takes beside it, and ?edit= the editor of the scene or of a shot.
 */
export default async function ScenePage({ params, searchParams }: PageProps<"/projects/[id]/scenes/[n]">) {
  await requireUser();
  const { id, n } = await params;
  const { output, edit } = await searchParams;
  const number = Number(n);
  if (!Number.isInteger(number) || number < 1) notFound();
  const token = (await getSessionToken())!;
  /** null when the API answers 409, which it does while the scene has no script. */
  const unlessConflict = <T,>(error: unknown): T | null => {
    if (error instanceof ApiError && error.status === 409) return null;
    throw error;
  };
  const [project, rules, scene, statuses, jobs, script, length] = await Promise.all([
    getProject(token, id),
    getProjectRules(token),
    getScene(token, id, number),
    getSceneStatus(token, id, number),
    listJobs(token, id, ["queued", "running"]),
    getScript(token, id, number).catch(unlessConflict<Script>),
    // Also 409 when a shot's clip length can't be worked out, such as a line too long for any clip.
    getSceneLength(token, id, number).catch(unlessConflict<SceneLength>),
  ]).catch((error) => {
    if (error instanceof ApiError && error.status === 404) notFound();
    throw error;
  });
  const board = buildBoard(rules.steps, statuses, script, jobs);
  // Edits wait while a job runs (the API refuses them); queuing more doesn't.
  const busy = jobs.some((job) => job.status === "running");
  const context = { projectId: project.id, scene: number, busy };
  const here = `/projects/${encodeURIComponent(project.id)}/scenes/${number}`;
  return (
    <main className={styles.page} style={{ "--ratio": project.aspect_ratio.replace(":", " / ") } as CSSProperties}>
      <Link href={`/projects/${encodeURIComponent(project.id)}`} className={styles.back}>
        ← {project.title}
      </Link>
      <SceneHeader
        {...context}
        direction={scene.direction}
        targetSeconds={scene.target_seconds}
        plannedSeconds={length?.seconds ?? null}
        summary={runSummary(board).map(({ step, count }) => ({ label: step.label, count }))}
        waiting={waitingOnUser(board)}
        scripted={script !== null}
        running={jobs.some((job) => job.scene === number)}
      />
      <ScriptCard {...context} project={project} script={script} cell={board.script} />
      <StepStrip {...context} progress={board.progress} />
      <ScenePlayer {...context} project={project} board={board} editing={scene.editing} rules={rules} />
      <ReferenceStrip project={project} cells={board.references} />
      <Storyboard
        project={project}
        board={board}
        steps={rules.steps}
        scene={number}
        busy={busy}
        editing={scene.editing}
        maxTransitionSeconds={rules.max_transition_seconds}
      />
      <SceneSound project={project} cells={board.sceneCells} steps={rules.steps} />
      <LiveJobs projectId={project.id} jobs={jobs} steps={rules.steps} />
      <OutputDrawer
        token={token}
        project={project}
        rules={rules}
        statuses={statuses}
        jobs={jobs}
        output={typeof output === "string" ? output : undefined}
        scene={number}
        closeHref={here}
      />
      <EditorLoader
        token={token}
        project={project}
        rules={rules}
        statuses={statuses}
        script={script}
        scene={number}
        edit={typeof edit === "string" ? edit : undefined}
        busy={busy}
        closeHref={here}
      />
    </main>
  );
}
