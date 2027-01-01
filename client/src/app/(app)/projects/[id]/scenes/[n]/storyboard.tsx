import Link from "next/link";
import { Fragment } from "react";

import { Icon, type IconName } from "@/components/icon";
import { StateBadge } from "@/components/state-badge";
import { REFERENCE_STEP, type Editing, type Project, type Shot, type StateInfo, type StepInfo } from "@/lib/api";
import { referenceUrl, setViewUrl, takeUrl, type TakeFileOptions } from "@/lib/files";
import type { SceneLabels } from "@/lib/numbering";
import {
  ofBible,
  referenceParts,
  shotWaitsFor,
  slotOf,
  stateLabel,
  turnedOff,
  type Board,
  type Cell,
  type ShotRow,
} from "@/lib/scene-board";
import { keyframeStep, plateStep } from "@/lib/workflow";

import { ReferenceName } from "../../reference-name";
import styles from "./scene.module.css";
import { CutRow } from "./transitions";

const MEDIA_ICONS: Record<StepInfo["media"], IconName> = {
  script: "document",
  image: "image",
  audio: "sound",
  video: "video",
  captions: "document",
  layout: "location",
};

/** The URL of the take in use of an output, or null without one; options apply to a scene's outputs. */
export function selectedUrl(project: Project, cell: Cell, options?: TakeFileOptions): string | null {
  const { step, target, selected } = cell.status;
  if (selected === null) return null;
  if (ofBible(target)) {
    // A location's set is shown from above; a reference image as it is.
    if (step !== REFERENCE_STEP) return setViewUrl(project.id, target.asset_id!, null, selected);
    return referenceUrl(project.id, target.asset_kind, target.asset_id!, selected, target.image);
  }
  return takeUrl(project.id, slotOf(step, target), selected, options);
}

/**
 * One output on the board, which opens its takes: the take in use (an image, or for a video the shot's keyframe; audio
 * and captions as an icon), or where it stands without one. poster: the keyframe a video is shown by. One that isn't
 * needed (such as lip sync for narration) is grayed out with the reason, and opens nothing: there's nothing to do;
 * one the user turned off is grayed out the same way but opens its takes, to turn it back on. states: what the API
 * calls each state (ProjectRules.states).
 */
function CellView({
  project,
  cell,
  step,
  states,
  poster,
}: {
  project: Project;
  cell: Cell;
  step: StepInfo;
  states: StateInfo[];
  poster?: string | null;
}) {
  // Where it stands, in its badge's words, for the cell's name.
  const standing = stateLabel(states, cell.state);
  if (cell.state === "skipped") {
    const content = (
      <>
        <span className={styles.preview}>
          <span className={styles.reason}>{cell.status.message ?? standing}</span>
        </span>
        <span className={styles.cellFooter}>
          <StateBadge state="skipped" />
        </span>
      </>
    );
    const label = `${step.label}: ${standing}`;
    return turnedOff(cell.status) ? (
      <Link href={`?output=${cell.key}`} scroll={false} className={`${styles.cell} ${styles.notNeeded}`} data-media={step.media} aria-label={label}>
        {content}
      </Link>
    ) : (
      <div className={`${styles.cell} ${styles.notNeeded}`} data-media={step.media} aria-label={label}>
        {content}
      </div>
    );
  }
  const url = selectedUrl(project, cell);
  const { takes, selected } = cell.status;
  const image = step.media === "image" ? url : step.media === "video" && url ? poster : null;
  return (
    <Link
      href={`?output=${cell.key}`}
      scroll={false}
      className={styles.cell}
      data-state={cell.state}
      data-media={step.media}
      aria-label={`${step.label}: ${standing}${selected ? `, take ${selected}` : ""}`}
    >
      <span className={styles.preview}>
        {image ? (
          // eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it
          <img src={image} alt="" />
        ) : (
          <Icon name={MEDIA_ICONS[step.media]} size={20} />
        )}
        {step.media === "video" && url && (
          <span className={styles.play}>
            <Icon name="play" size={14} />
          </span>
        )}
      </span>
      <span className={styles.cellFooter}>
        <StateBadge state={cell.state} />
        {takes > 0 && (
          <span className={styles.takeCount}>
            {selected ?? "–"}/{takes}
          </span>
        )}
      </span>
    </Link>
  );
}

/** A shot's sound effects, each opening its takes: where it starts, and what it is. */
function EffectList({ cells, shot, labels }: { cells: Cell[]; shot: Shot | null; labels: SceneLabels }) {
  if (!cells.length) return <span className={styles.none}>None</span>;
  return (
    <ul className={styles.effects}>
      {cells.map((cell) => {
        const effect = shot?.sounds.find((each) => each.id === cell.status.target.effect);
        return (
          <li key={cell.key}>
            <Link href={`?output=${cell.key}`} scroll={false} className={styles.effect} data-state={cell.state}>
              <StateBadge state={cell.state} compact />
              <span className={styles.effectText}>
                <span className={styles.effectWhen}>
                  {labels.effect(cell.status.target.effect!)}
                  {effect && ` · ${effect.start_seconds} s`}
                </span>
                {effect && <span className={styles.effectWhat} dir="auto">{effect.description}</span>}
              </span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

/**
 * What the shot shows and says, from the script, with the ways into the shot's editor and to a change of its words by
 * the text model (in the script's takes, for this shot alone), and what it has cost and is expected to (cost, null for
 * a shot no longer in the script). waitsFor: the reference images its outputs wait for, which running the scene
 * doesn't make, each opening its takes.
 */
function ShotInfo({
  project,
  row,
  cost,
  labels,
  waitsFor,
}: {
  project: Project;
  row: ShotRow;
  cost: string | null;
  labels: SceneLabels;
  waitsFor: Cell[];
}) {
  const { shot } = row;
  const speaker = (id: string | null) =>
    id === null ? "Narrator" : (project.characters.find((each) => each.id === id)?.name ?? id);
  const location = shot?.location && project.locations.find((each) => each.id === shot.location)?.name;
  return (
    <div className={styles.shotInfo}>
      <p className={styles.shotNumber}>{labels.shot(row.id)}</p>
      {cost && <p className={styles.shotCost}>{cost}</p>}
      {shot ? (
        <>
          <p className={styles.shotLinks}>
            <Link href={`?edit=${row.id}`} scroll={false} className={styles.editShot} aria-label={`Edit ${labels.shot(row.id)}`}>
              <Icon name="edit" size={13} />
              Edit
            </Link>
            <Link
              href={`?output=script&shot=${row.id}`}
              scroll={false}
              className={styles.editShot}
              aria-label={`Ask for a change of ${labels.shot(row.id)}`}
            >
              <Icon name="document" size={13} />
              Ask for a change
            </Link>
          </p>
          <p className={styles.visual} dir="auto">{shot.visual}</p>
          {(shot.camera || location) && (
            <p className={styles.camera}>
              {location && <bdi>{location}</bdi>}
              {location && shot.camera && " · "}
              {shot.camera && <bdi>{shot.camera}</bdi>}
            </p>
          )}
          {shot.line && (
            <p className={styles.line}>
              <span dir="auto">{speaker(shot.speaker)}</span> “<bdi>{shot.line}</bdi>”
              {shot.delivery && <> (<bdi>{shot.delivery}</bdi>)</>}
            </p>
          )}
          {waitsFor.length > 0 && (
            <p className={styles.waitsFor}>
              Waits for reference images:{" "}
              {waitsFor.map((cell, index) => (
                <Fragment key={cell.key}>
                  {index > 0 && ", "}
                  <Link href={`?output=${cell.key}`} scroll={false}>
                    <ReferenceName {...referenceParts(project, cell.status.target)} />
                  </Link>
                </Fragment>
              ))}
            </p>
          )}
        </>
      ) : (
        <p className={styles.camera}>No longer in the script</p>
      )}
    </div>
  );
}

/**
 * A row per shot, with a cell per step (its sound effects together), in the order the steps run, and between shots,
 * how each follows the one before it (editing.cuts), which can be changed unless busy. shotCosts: by shot, what it has
 * cost and is expected to. labels: what the scene's shots and sound effects are called. states: what the API calls
 * each state, for the name of a cell's link.
 */
export function Storyboard({
  project,
  board,
  shotCosts,
  states,
  scene,
  busy,
  editing,
  maxTransitionSeconds,
  labels,
}: {
  project: Project;
  board: Board;
  shotCosts: Record<string, string>;
  steps: StepInfo[];
  states: StateInfo[];
  scene: number;
  busy: boolean;
  editing: Editing;
  maxTransitionSeconds: number;
  labels: SceneLabels;
}) {
  // The shot's own image, to show its video by before the video plays.
  const posterStep = keyframeStep(board.shotSteps);
  const plates = plateStep(board.shotSteps)?.name;
  return (
    <section className={styles.board} aria-labelledby="shots">
      <h2 id="shots" className={styles.boardTitle}>
        Shots
      </h2>
      {board.shots.length === 0 ? (
        <p className={styles.empty}>The shots come from the script: once it&apos;s written, each one gets a row here.</p>
      ) : (
        <div className={styles.tableScroll}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Shot</th>
                {board.shotSteps.map((step) => (
                  <th key={step.name} scope="col">
                    {step.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {board.shots.map((row, index) => {
                const posterCell = posterStep && row.cells[posterStep.name]?.[0];
                const poster = posterCell ? selectedUrl(project, posterCell) : null;
                // Only shots in the script follow one another; those no longer in it come after them.
                const follows = index > 0 && row.shot && board.shots[index - 1].shot;
                return (
                  <Fragment key={row.id}>
                    {follows && (
                      <CutRow
                        projectId={project.id}
                        scene={scene}
                        busy={busy}
                        shot={row.id}
                        cut={editing.cuts[row.id]}
                        columns={board.shotSteps.length + 1}
                        maxSeconds={maxTransitionSeconds}
                      />
                    )}
                    <tr>
                      <th scope="row">
                        <ShotInfo
                          project={project}
                          row={row}
                          cost={shotCosts[row.id] ?? null}
                          labels={labels}
                          waitsFor={shotWaitsFor(board, row)}
                        />
                      </th>
                      {board.shotSteps.map((step) => (
                        <td key={step.name} data-label={step.label}>
                          {step.scope === "effect" ? (
                            <EffectList cells={row.cells[step.name] ?? []} shot={row.shot} labels={labels} />
                          ) : row.cells[step.name] ? (
                            row.cells[step.name].map((cell) => (
                              <CellView
                                key={cell.key}
                                project={project}
                                cell={cell}
                                step={step}
                                states={states}
                                poster={poster}
                              />
                            ))
                          ) : (
                            // A still the shot doesn't have: an end frame it doesn't end on, a keyframe it goes without, or the
                            // plate of one that isn't staged.
                            row.shot && (step.frame || step.name === plates) && <p className={styles.notUsed}>Not used</p>
                          )}
                        </td>
                      ))}
                    </tr>
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

/** The scene's own outputs after its shots: its ambience, music and captions. */
export function SceneSound({
  project,
  cells,
  steps,
  states,
  scene = "scene",
}: {
  project: Project;
  cells: Cell[];
  steps: StepInfo[];
  states: StateInfo[];
  // What the workflow calls a scene.
  scene?: string;
}) {
  if (!cells.length) return null;
  return (
    <section className={styles.board} aria-labelledby="scene-sound">
      <h2 id="scene-sound" className={styles.boardTitle}>
        Under the whole {scene}
      </h2>
      <ul className={styles.sceneCells}>
        {cells.map((cell) => {
          const step = steps.find((each) => each.name === cell.status.step)!;
          return (
            <li key={cell.key}>
              <p className={styles.cellTitle}>{step.label}</p>
              <CellView project={project} cell={cell} step={step} states={states} />
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/**
 * The reference images the scene's outputs use, each opening its takes. Running the scene doesn't make them: they're
 * made from beside "Run scene", or from their own takes, and checked before the shots that use them.
 */
export function ReferenceStrip({ project, cells, steps }: { project: Project; cells: Cell[]; steps: StepInfo[] }) {
  // A location's set is named as one, after its location.
  const named = (cell: Cell) => {
    const name = <ReferenceName {...referenceParts(project, cell.status.target)} />;
    if (cell.status.step === REFERENCE_STEP) return name;
    return (
      <>
        {name} · {steps.find((step) => step.name === cell.status.step)?.label ?? cell.status.step}
      </>
    );
  };
  if (!cells.length) return null;
  return (
    <section className={styles.references} aria-labelledby="scene-references">
      <h2 id="scene-references" className={styles.boardTitle}>
        Who and what is in it
      </h2>
      <ul>
        {cells.map((cell) => {
          const url = selectedUrl(project, cell);
          return (
            <li key={cell.key}>
              <Link href={`?output=${cell.key}`} scroll={false} className={styles.reference} data-state={cell.state}>
                {url ? (
                  // eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it
                  <img src={url} alt="" />
                ) : (
                  <span className={styles.noImage}>
                    <Icon name="image" size={18} />
                  </span>
                )}
                <span className={styles.referenceName}>{named(cell)}</span>
                <StateBadge state={cell.state} compact />
                {/* What the user has to do first: upload a must-match prop's image. */}
                {cell.status.needs && <span className={styles.referenceNeeds}>Upload a photo</span>}
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
