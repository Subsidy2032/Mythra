import type { CSSProperties } from "react";
import type { Metadata } from "next";
import Link from "next/link";

import { NamesProvider } from "@/components/names";
import { NumberingProvider } from "@/components/numbering";
import { StatesProvider } from "@/components/state-badge";
import { afterJobs } from "@/lib/after-jobs";
import {
  ApiError,
  getProject,
  getProjectRules,
  getProjectWorkflow,
  getScene,
  getSceneCosts,
  getSceneLength,
  getSceneStatus,
  getNumbering,
  getScript,
  getStaging,
  REFERENCE_STEP,
  type SceneLength,
  type Script,
} from "@/lib/api";
import { aboutCost, costsByOutput, describeCosts, habitsNote, mayNote, runCost, startNote, totalNote } from "@/lib/costs";
import { sceneNumberOf, unlessMissing, unlessNoSuchScene } from "@/lib/not-found";
import { sceneLabels } from "@/lib/numbering";
import { remakeOffer, sceneRunGoesOn } from "@/lib/remakes";
import {
  buildBoard,
  editsWait,
  held,
  locationOf,
  imagesRefused,
  imagesToAskFor,
  imagesToMake,
  makingInScene,
  needsWork,
  ofBible,
  placesWait,
  referenceName,
  refusedOutputs,
  fromPicture,
  runMayMake,
  runSummary,
  shotWaitsFor,
  stagedOnceMade,
  stagedThere,
  videosOfRun,
  waitingImages,
  waitingOnUser,
  whyRefused,
  type Cell,
  type StepCount,
} from "@/lib/scene-board";
import { getSessionToken, requireUser } from "@/lib/session";
import { offerOf, stagingNotes, stepOffer } from "@/lib/step-offer";
import { plateStep, rulesFor, setStep } from "@/lib/workflow";

import { LiveJobs } from "../../live-jobs";
import { OutputDrawer } from "../../output-drawer";
import { EditorLoader } from "./_editor/editor-loader";
import { SceneHeader, type RunList } from "./scene-header";
import styles from "./scene.module.css";
import { ScenePlayer } from "./scene-player";
import { ScriptCard } from "./script-card";
import { StagingCard } from "./staging-card";
import { StepStrip } from "./step-strip";
import { ReferenceStrip, SceneSound, Storyboard } from "./storyboard";

export const metadata: Metadata = {
  title: "Scene · Mythra",
};

/**
 * The scene's storyboard: its script, the steps' progress, the whole scene put together, a row per shot with each step's
 * output, and its sound. ?output= opens an output's takes beside it, with ?shot= at the script's the change form for
 * that shot alone, and ?edit= the editor of the scene or of a shot.
 */
export default async function ScenePage({ params, searchParams }: PageProps<"/projects/[id]/scenes/[n]">) {
  await requireUser();
  const { id, n } = await params;
  const { output, shot, edit } = await searchParams;
  const number = sceneNumberOf(n);
  const token = (await getSessionToken())!;
  /** null when the API answers 409, which it does while the scene has no script. */
  const unlessConflict = <T,>(error: unknown): T | null => {
    if (error instanceof ApiError && error.status === 409) return null;
    throw error;
  };
  const [jobs, [project, allRules, workflow, [scene, statuses, script, length, costs], numbering]] = await afterJobs(
    token,
    id,
    () =>
      Promise.all([
        getProject(token, id),
        getProjectRules(token),
        getProjectWorkflow(token, id),
        // The scene's own reads, together: a number no scene can have is refused by whichever of them answers first.
        Promise.all([
          getScene(token, id, number),
          getSceneStatus(token, id, number),
          getScript(token, id, number).catch(unlessConflict<Script>),
          // Also 409 when a shot's clip length can't be worked out, such as a line too long for any clip.
          getSceneLength(token, id, number).catch(unlessConflict<SceneLength>),
          getSceneCosts(token, id, number),
        ]).catch(unlessNoSuchScene),
        getNumbering(token, id),
      ]),
  ).catch(unlessMissing);
  // The steps the project's workflow runs, in its order.
  const rules = rulesFor(allRules, workflow);
  const board = buildBoard(rules.steps, statuses, script, jobs);
  // A project staged in 3D: each place of the scene, with its staging where it's staged, which says which shots have a
  // camera, and its set; and the step of their plates.
  const stagings = await Promise.all(
    board.stagings.map(async (cell) => {
      const location = locationOf(cell.status.target)!;
      return {
        cell,
        location,
        staging: cell.status.selected && stagedThere(cell.status) ? await getStaging(token, id, number, location) : null,
        set: board.references.find(
          ({ status }) => status.step === setStep(rules.steps)?.name && status.target.asset_id === location,
        ),
      };
    }),
  );
  const plates = plateStep(rules.steps)?.name;
  const labels = sceneLabels(numbering, number);
  // A run makes one take of each output it makes, at what a take costs now.
  const outputCosts = costsByOutput(costs);
  // What comes of a set that's being made isn't priced yet, though its model is known.
  for (const key of stagedOnceMade(board)) {
    const output = outputCosts.get(key);
    if (output) outputCosts.set(key, { ...output, per_take: null });
  }
  // Nothing for outputs made without a model (subtitles, the scene put together). upTo: not all of them need be made.
  const priced = (keys: string[], upTo = false) => aboutCost(runCost(outputCosts, keys), costs.currency, upTo);
  const starts = (what: string, key: string) => {
    const output = outputCosts.get(key);
    return output ? startNote(what, { cost: output.per_take, gap: output.take_gap }, costs.currency) : "";
  };
  // What a run makes, may go on to make and stops before, and what that costs. without: the steps it's asked to leave out.
  const runList = (without: string[] = []): RunList => {
    const [makes, mayMake] = [runSummary(board, without), runMayMake(board, without)];
    const rows = (counts: StepCount[]) =>
      counts.map(({ step, count, keys }) => ({ label: step.label, count, cost: priced(keys) }));
    const keysOf = (counts: StepCount[]) => counts.flatMap(({ keys }) => keys);
    return {
      makes: rows(makes),
      total: totalNote(runCost(outputCosts, keysOf(makes)), costs.currency),
      mayMake: rows(mayMake),
      mayCost: mayNote(runCost(outputCosts, keysOf(mayMake)), costs.currency, priced(keysOf(makes)) !== ""),
      price: priced(keysOf([...makes, ...mayMake]), mayMake.length > 0),
      waiting: waitingOnUser(board, labels, project, without),
      refused: refusedOutputs(board, labels, without),
    };
  };
  const everything = runList();
  const butVideos = runList(fromPicture(board));
  const { videos, first } = videosOfRun(board, workflow.picture);
  // What each step's ▶ makes, and what's said of it first when it costs: as things are, since it doesn't wait for a set.
  const offerContext = { labels, project, costs: costsByOutput(costs), currency: costs.currency };
  const offers = Object.fromEntries(
    board.progress.map((each) => [each.step.name, stepOffer(each, offerContext, workflow.names.scene)]),
  );
  // The reference images and sets the scene's outputs wait for, which a run doesn't make: "Make the reference images"
  // and "Make the sets" queue those they can and say why the others can't be made, and the shots that wait say which.
  const imageName = (cell: Cell) => referenceName(project, cell.status.target);
  const waited = waitingImages(board);
  const toMakeOf = (cells: Cell[]) => {
    const step = rules.steps.find(({ name }) => name === cells[0]?.status.step);
    const toMake = imagesToMake(cells);
    const refused = imagesRefused(cells);
    return {
      offer: step ? offerOf(step, cells, toMake, offerContext) : null,
      making: cells.some((cell) => cell.state === "queued" || cell.state === "making"),
      refused: refused.length ? { count: refused.length, why: whyRefused(refused, workflow.names.scene) } : null,
    };
  };
  const shotsWaiting = board.shots
    .map((row) => ({ shot: labels.shot(row.id), images: imagesToAskFor(shotWaitsFor(board, row)).map(imageName) }))
    .filter(({ images }) => images.length > 0);
  const shotCosts = Object.fromEntries(
    costs.shots.map((each) => [each.shot, describeCosts(each, costs.currency)]),
  );
  // What each step's outputs that another model made are, which its ↻ makes again.
  const remakeContext = { labels, costs: outputCosts, editing: scene.editing, picture: workflow.picture };
  const remakes = Object.fromEntries(board.shotSteps.map((step) => [step.name, remakeOffer(board, step, remakeContext)]));
  const remakesWait = sceneRunGoesOn(jobs, number)
    ? `Wait until the run of the ${workflow.names.scene} is done, since it would make, and pay for, what the new takes ` +
      "put out of date"
    : null;
  // Every edit waits while the script is written (the API refuses them); an output's own edits wait while it's being
  // made, which its drawer knows. Queuing more doesn't wait.
  const busy = editsWait(jobs);
  const context = { projectId: project.id, scene: number, busy };
  const here = `/projects/${encodeURIComponent(project.id)}/scenes/${number}`;
  return (
    <NamesProvider names={workflow.names}>
      <NumberingProvider numbering={numbering} scene={number}>
        <StatesProvider states={rules.states}>
          <main className={styles.page} style={{ "--ratio": project.aspect_ratio.replace(":", " / ") } as CSSProperties}>
            <Link href={`/projects/${encodeURIComponent(project.id)}`} className={styles.back}>
              ← <bdi>{project.title}</bdi>
            </Link>
            <SceneHeader
              {...context}
              direction={scene.direction}
              targetSeconds={scene.target_seconds}
              plannedSeconds={length?.seconds ?? null}
              everything={everything}
              butVideos={butVideos}
              videos={videos}
              previewFirst={first && videos === "made"}
              scriptAgain={script !== null && runSummary(board).some(({ step }) => step.media === "script")}
              staged={stagingNotes(board, project, workflow.names.scene)}
              costs={{
                text: describeCosts(costs.total, costs.currency),
                note: [habitsNote(costs.takes_per_output, rules.steps), ...new Set(costs.total.gaps)].join(" "),
              }}
              images={toMakeOf(waited.filter((cell) => cell.status.step === REFERENCE_STEP))}
              sets={toMakeOf(waited.filter((cell) => cell.status.step !== REFERENCE_STEP))}
              shotsWaiting={shotsWaiting}
              stalled={statuses.some((each) => !ofBible(each.target) && needsWork(each.state) && held(each))}
              scripted={script !== null}
              running={jobs.some((job) => job.scene === number)}
              making={makingInScene(jobs, number)}
              trashDays={rules.trash_days}
            />
            <div className={styles.cards}>
              <ScriptCard {...context} project={project} script={script} cell={board.script} targetSeconds={scene.target_seconds} price={starts("writing it", "script")} />
              {stagings.map(({ cell, location, staging, set }) => (
                <StagingCard
                  key={location}
                  {...context}
                  project={project}
                  cell={cell}
                  location={location}
                  staging={staging}
                  several={stagings.length > 1}
                  waits={placesWait(jobs, number, workflow.names.scene)}
                  set={set?.status.selected ?? null}
                  rows={board.shots.filter(({ shot }) => shot?.location === location)}
                  plates={plates ?? ""}
                  sceneName={workflow.names.scene}
                  labels={labels}
                  price={starts("staging it", cell.key)}
                />
              ))}
            </div>
            <StepStrip
              {...context}
              progress={board.progress}
              offers={offers}
              remakes={remakes}
              remakesWait={remakesWait}
              currency={costs.currency}
            />
            <ScenePlayer
              {...context}
              project={project}
              board={board}
              editing={scene.editing}
              rules={rules}
              names={workflow.names}
              picture={workflow.picture}
            />
            <ReferenceStrip project={project} cells={board.references} steps={rules.steps} />
            <Storyboard
              project={project}
              board={board}
              shotCosts={shotCosts}
              steps={rules.steps}
              states={rules.states}
              scene={number}
              busy={busy}
              editing={scene.editing}
              maxTransitionSeconds={rules.max_transition_seconds}
              labels={labels}
            />
            <SceneSound
              project={project}
              cells={board.sceneCells}
              steps={rules.steps}
              states={rules.states}
              scene={workflow.names.scene}
            />
            <LiveJobs projectId={project.id} jobs={jobs} steps={rules.steps} />
            <OutputDrawer
              token={token}
              project={project}
              rules={rules}
              statuses={statuses}
              jobs={jobs}
              output={typeof output === "string" ? output : undefined}
              changeShot={typeof shot === "string" ? shot : undefined}
              scene={number}
              closeHref={here}
              numbering={numbering}
              sceneName={workflow.names.scene}
              picture={workflow.picture}
              script={script}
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
        </StatesProvider>
      </NumberingProvider>
    </NamesProvider>
  );
}
