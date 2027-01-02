import type { CSSProperties } from "react";
import type { Metadata } from "next";
import Link from "next/link";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { NamesProvider } from "@/components/names";
import { NumberingProvider } from "@/components/numbering";
import { StatesProvider } from "@/components/state-badge";
import { afterJobs } from "@/lib/after-jobs";
import {
  getFilm,
  getProject,
  getProjectCosts,
  getProjectRules,
  getProjectWorkflow,
  getNumbering,
  getOutputCosts,
  getStepModels,
  listReferences,
  listScenes,
  listTrashedScenes,
  type Job,
  type Names,
  type Project,
  type ProjectCosts,
  type ProjectRules,
  type SceneSummary,
} from "@/lib/api";
import { describeCosts, describeSpent, formatCost } from "@/lib/costs";
import { takeUrl } from "@/lib/files";
import { hueOf } from "@/lib/hue";
import { unlessMissing } from "@/lib/not-found";
import { cellState, editsWait, makingAny, progressOf } from "@/lib/scene-board";
import { sceneOrder } from "@/lib/scene-order";
import { scriptsBeforeRules } from "@/lib/script-change";
import { getSessionToken, requireUser } from "@/lib/session";
import { modelsThatCantRun, type ModelThatCantRun } from "@/lib/step-models";
import { capitalized, rulesFor, setStep, stagingStep } from "@/lib/workflow";

import { ApplyRules } from "./apply-rules";
import { DeleteProject } from "./delete-project";
import { FilmPlayer } from "./film-player";
import { Graphics } from "./graphics";
import { LiveJobs } from "./live-jobs";
import { MoveScene, SceneMoves } from "./move-scene";
import { NewScene } from "./new-scene";
import { OutputDrawer } from "./output-drawer";
import styles from "./project.module.css";
import { References } from "./references";
import { SceneTrash } from "./scene-trash";

export const metadata: Metadata = {
  title: "Project · Mythra",
};

/**
 * The project's page: which of its steps' models can't run here, if any, its scenes, each opening its storyboard, with
 * a way to move it among them, to apply the project's rules to the scripts written before them, to add another, and to
 * restore those deleted, the whole film they make (where the workflow joins them), its reference images (and its
 * locations' sets, where it's staged in 3D), and its graphics for end cards; and over them all, a way to edit the project
 * and to delete it.
 */
export default async function ProjectPage({ params, searchParams }: PageProps<"/projects/[id]">) {
  await requireUser();
  const { id } = await params;
  const { output } = await searchParams;
  const token = (await getSessionToken())!;
  const [jobs, [project, scenes, trashed, references, film, allRules, workflow, costs, numbering, stepModels]] = await afterJobs(
    token,
    id,
    () =>
      Promise.all([
        getProject(token, id),
        listScenes(token, id),
        listTrashedScenes(token, id),
        listReferences(token, id),
        getFilm(token, id),
        getProjectRules(token),
        getProjectWorkflow(token, id),
        getProjectCosts(token, id),
        getNumbering(token, id),
        getStepModels(token, id),
      ]),
  ).catch(unlessMissing);
  const rules = rulesFor(allRules, workflow);
  const sceneCosts = Object.fromEntries(
    costs.scenes.map((each) => [each.number, describeCosts(each, costs.currency)]),
  );
  // The scripts written before some of the project's rules, and what applying the rules to them costs: for each, about
  // what changing one does, which is much the same for every scene, so it's asked of one. The page works without it.
  const beforeRules = scriptsBeforeRules(scenes, project.rules, jobs);
  const scriptCost = beforeRules.apply.length
    ? await getOutputCosts(token, id, { scene: beforeRules.apply[0].scene, step: "script" }).catch(() => null)
    : null;
  const perScript = scriptCost?.changes.find(({ take }) => take === beforeRules.apply[0].take)?.cost ?? null;
  const rulesCost =
    scriptCost && perScript ? `about ${formatCost(perScript * beforeRules.apply.length, scriptCost.currency)}` : null;
  const { names } = workflow;
  return (
    <NamesProvider names={names}>
      <StatesProvider states={rules.states}>
        <main className={styles.page}>
          <Hero project={project} rules={rules} names={names} costs={costs} jobs={jobs} />
          <ModelNotice project={project} names={names} models={modelsThatCantRun(stepModels, rules.steps)} />

          <section className={styles.part} aria-labelledby="scenes">
            <header className={styles.partHeader}>
              <h2 id="scenes" tabIndex={-1}>{capitalized(names.scenes)}</h2>
              <p className={controls.hint}>
                Each {names.scene} is made step by step, as the {workflow.name.toLowerCase()} workflow has it. Open one
                to run it and choose its takes.
              </p>
            </header>
            {beforeRules.apply.length + beforeRules.again.length > 0 && (
              <ApplyRules
                projectId={project.id}
                {...beforeRules}
                cost={rulesCost}
                unknown={perScript === null}
                staged={stagingStep(rules.steps) !== undefined}
              />
            )}
            <SceneMoves
              order={sceneOrder(scenes)}
              film={film.some((each) => each.takes > 0 || cellState(each, jobs) === "making")}
            >
              <ol className={styles.scenes}>
                {scenes.map((scene, index) => (
                  <li key={scene.number}>
                    <SceneCard
                      project={project}
                      scene={scene}
                      place={index + 1}
                      names={names}
                      cost={sceneCosts[scene.number] ?? null}
                    />
                    <MoveScene projectId={project.id} scene={scene.number} busy={editsWait(jobs)} />
                  </li>
                ))}
                <li>
                  <NewScene projectId={project.id} />
                </li>
              </ol>
            </SceneMoves>
            <SceneTrash projectId={project.id} scenes={trashed} busy={editsWait(jobs)} />
          </section>

          {film.length > 0 && scenes.length > 0 && (
            <section className={styles.part} aria-labelledby="film">
              <header className={styles.partHeader}>
                <h2 id="film">The whole {names.project}</h2>
              </header>
              <FilmPlayer project={project} statuses={film} jobs={jobs} steps={rules.steps} scenes={scenes} names={names} />
            </section>
          )}

          <section className={styles.part} aria-labelledby="references">
            <header className={styles.partHeader}>
              <h2 id="references">References</h2>
              <p className={controls.hint}>
                How each character, place and object looks. Every {names.scene}&apos;s keyframes and videos are drawn
                from these.
                {setStep(rules.steps) && " A place's set is a simple 3D model of it, which its shots are drawn in."}
              </p>
            </header>
            <References project={project} references={references} jobs={jobs} steps={rules.steps} />
          </section>

          <section className={styles.part} aria-labelledby="graphics">
            <header className={styles.partHeader}>
              <h2 id="graphics">Graphics</h2>
              <p className={controls.hint}>
                Logos and cards a {names.scene} can end on. They&apos;re drawn over the {names.scene} as they are, since
                models garble lettering.
              </p>
            </header>
            <Graphics projectId={project.id} graphics={project.graphics} rules={rules} busy={editsWait(jobs)} />
          </section>

          <NumberingProvider numbering={numbering}>
            <LiveJobs projectId={project.id} jobs={jobs} steps={rules.steps} />
          </NumberingProvider>
          <OutputDrawer
            token={token}
            project={project}
            rules={rules}
            statuses={[...references, ...film]}
            jobs={jobs}
            output={typeof output === "string" ? output : undefined}
            scene={null}
            closeHref={`/projects/${encodeURIComponent(project.id)}`}
            numbering={numbering}
            sceneName={names.scene}
            projectName={names.project}
          />
        </main>
      </StatesProvider>
    </NamesProvider>
  );
}

/**
 * The project's title over its poster color, with its premise, look, where it will play, what it has cost and will
 * have cost once it's made, and a way to edit it and to delete it.
 */
function Hero({
  project,
  rules,
  names,
  costs,
  jobs,
}: {
  project: Project;
  rules: ProjectRules;
  names: Names;
  costs: ProjectCosts;
  jobs: Job[];
}) {
  const { spent } = costs.total;
  const loudness = rules.loudness_standards.find((standard) => standard.name === project.loudness);
  const counts = [
    [project.characters.length, "character"],
    [project.locations.length, "location"],
    [project.props.length, "prop"],
  ] as const;
  return (
    <header className={styles.hero} style={{ "--hue": hueOf(project.id) } as CSSProperties}>
      <div className={styles.heroText}>
        <p className={styles.heroEyebrow}>Production</p>
        <h1 dir="auto">{project.title}</h1>
        <p className={styles.premise} dir="auto">{project.premise}</p>
        <p className={styles.meta}>
          <span>{project.aspect_ratio}</span>
          {loudness && <span>{loudness.label}</span>}
          {counts.map(([count, one]) => (
            <span key={one}>
              {count} {one}
              {count === 1 ? "" : "s"}
            </span>
          ))}
          {project.style && <span dir="auto">{project.style}</span>}
          <span>{describeCosts(costs.total, costs.currency)}</span>
        </p>
      </div>
      <div className={styles.heroActions}>
        <Link href={`/projects/${encodeURIComponent(project.id)}/edit`} className={styles.heroAction}>
          <Icon name="story" size={16} />
          Edit {names.project}
        </Link>
        <DeleteProject
          projectId={project.id}
          title={project.title}
          spent={spent.cost || spent.unpriced || spent.unrecorded ? describeSpent(spent, costs.currency) : null}
          trashDays={rules.trash_days}
          busy={editsWait(jobs)}
          making={makingAny(jobs)}
          queued={jobs.length > 0}
        />
      </div>
    </header>
  );
}

/**
 * Which of the models the project's steps use can't run here (a key was removed, say, or Ollama stopped, since they
 * were chosen), each once with its steps and the API's reason, where to choose another, and for one that needs its
 * provider's key, where to set it. Nothing when every one can run.
 */
function ModelNotice({ project, names, models }: { project: Project; names: Names; models: ModelThatCantRun[] }) {
  if (models.length === 0) return null;
  const one = models.length === 1;
  return (
    <aside className={styles.modelNotice} aria-label="Models that can't run here">
      <p>
        This {names.project} uses {one ? "a model" : "models"} that can&apos;t run here, so the steps that use{" "}
        {one ? "it" : "them"} would fail:
      </p>
      <ul>
        {models.map((model) => (
          <li key={model.key}>
            <strong>{model.steps}</strong>: {model.model}. {model.reason}
          </li>
        ))}
      </ul>
      <p>
        <Link href={`/projects/${encodeURIComponent(project.id)}/edit#models`}>Choose another model</Link>
        {models.some((model) => model.kind === "api_key") && (
          <>
            , or set the API key in <Link href="/settings#api-keys">Settings</Link>
          </>
        )}
        .
      </p>
    </aside>
  );
}

/**
 * A scene as a card: its cover (the first keyframe), what happens in it, its shots, how far along it is, and what it
 * has cost and is expected to (cost). place: its place among the project's scenes, which is how people number it.
 */
function SceneCard({
  project,
  scene,
  place,
  names,
  cost,
}: {
  project: Project;
  scene: SceneSummary;
  place: number;
  names: Names;
  cost: string | null;
}) {
  const progress = progressOf(scene.states);
  const percent = (count: number) => `${(100 * count) / Math.max(progress.total, 1)}%`;
  const what = scene.summary ?? scene.direction;
  const cover =
    scene.cover_shot &&
    takeUrl(project.id, { scene: scene.number, step: "keyframe", shot: scene.cover_shot }, null);
  return (
    <Link
      href={`/projects/${encodeURIComponent(project.id)}/scenes/${scene.number}`}
      className={styles.scene}
      style={{ "--ratio": project.aspect_ratio.replace(":", " / ") } as CSSProperties}
    >
      <div className={styles.cover}>
        {/* eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it */}
        {cover ? <img src={cover} alt="" /> : <span aria-hidden>{place}</span>}
      </div>
      <div className={styles.sceneBody}>
        <p className={styles.sceneNumber}>
          {capitalized(names.scene)} {String(place).padStart(2, "0")}
        </p>
        <p className={what ? styles.sceneText : `${styles.sceneText} ${styles.muted}`} dir="auto">
          {what ?? `The story goes on from the ${names.scenes} before.`}
        </p>
        <div
          className={styles.progress}
          role="img"
          aria-label={`${progress.finished} of ${progress.total} outputs done`}
        >
          <span className={styles.finished} style={{ width: percent(progress.finished) }} />
          <span className={styles.stale} style={{ width: percent(progress.stale) }} />
          <span className={styles.failed} style={{ width: percent(progress.failed) }} />
        </div>
        <p className={styles.sceneMeta}>
          <span>{scene.shots ? `${scene.shots} shot${scene.shots === 1 ? "" : "s"}` : "No script yet"}</span>
          <span>
            {progress.finished} of {progress.total} done
            {progress.failed > 0 && ` · ${progress.failed} failed`}
          </span>
        </p>
        {cost && <p className={styles.sceneCost}>{cost}</p>}
      </div>
    </Link>
  );
}
