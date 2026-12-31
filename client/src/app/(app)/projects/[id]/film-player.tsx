import { Fragment, type CSSProperties } from "react";
import Link from "next/link";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { StateBadge } from "@/components/state-badge";
import type { Job, Names, Project, SceneSummary, SlotStatus, StepInfo } from "@/lib/api";
import { takeUrl, type TakeFileOptions } from "@/lib/files";
import { andList } from "@/lib/project-form";
import {
  cellState,
  filmBehind,
  filmStep,
  filmWaitsFor,
  needsWork,
  outputKey,
  problemOf,
  slotOf,
  type CellState,
} from "@/lib/scene-board";
import { capitalized, keyframeStep } from "@/lib/workflow";

import { ActionButton } from "./action-button";
import { makeFilm } from "./actions";
import styles from "./project.module.css";

/** What the player says about the film's video, by where it stands, with what the workflow calls a project and a scene. */
const notes = ({ project, scene }: Names): Record<Exclude<CellState, "done" | "skipped">, string> => ({
  waiting: `Once every ${scene} is put together, they're joined here so you can watch the whole ${project}.`,
  pending: `Every ${scene} is put together: join them to watch the whole ${project}.`,
  stale: `Out of date: a ${scene} has been put together again, moved, added or deleted since the ${project} was made.`,
  failed: `Making the ${project} failed.`,
  queued: "Queued to be made.",
  making: `Making the ${project}…`,
});

/**
 * The whole film: the project's scenes put together in story order as one video, with its captions, for a workflow
 * whose scenes make one story (statuses: its outputs', none otherwise). Until every scene is put together, it names
 * those it waits for; an out-of-date film still plays, with a way to make it again. A scene can need work while the
 * video it was last put together as is what the film shows, so over the downloads it names those (behind), and whether
 * bringing them up to date can cost something; an out-of-date film that has to wait says that it was made before the
 * changes. Its takes open from the badge, and the video and its captions download from links under it, named after the
 * project.
 */
export function FilmPlayer({
  project,
  statuses,
  jobs,
  steps,
  scenes,
  names,
}: {
  project: Project;
  statuses: SlotStatus[];
  jobs: Job[];
  steps: StepInfo[];
  scenes: SceneSummary[];
  names: Names;
}) {
  const videoStep = filmStep(steps);
  const video = statuses.find((each) => each.step === videoStep?.name);
  if (!video || scenes.length === 0) return null;
  const captions = statuses.find((each) => each !== video && each.state !== "skipped");
  const urlOf = (status: SlotStatus | undefined, options?: TakeFileOptions) =>
    status && status.selected !== null ? takeUrl(project.id, slotOf(status.step, status.target), status.selected, options) : null;
  const url = urlOf(video);
  const captionsUrl = urlOf(captions);
  // Shown by its first scene's cover until it plays, as the scene is on its card.
  const first = scenes[0];
  const posterStep = keyframeStep(steps);
  const poster =
    posterStep && first.cover_shot ? takeUrl(project.id, { scene: first.number, step: posterStep.name, shot: first.cover_shot }, null) : null;
  // The scenes it waits for, by their places, each opening its page.
  const places = new Map(scenes.map((scene, index) => [scene.number, index + 1]));
  const waiting = filmWaitsFor(statuses, [...places.keys()]);
  const behind = filmBehind(scenes, waiting);
  // What's to be known of the film before it's downloaded, said over the links or under them.
  const outdated = waiting.length > 0 && video.state === "stale";
  const about = [behind.length > 0 && "film-behind", outdated && "film-waits"].filter(Boolean).join(" ");
  // Making its captions is making the film too, and the video waiting only for them can be made: the film's job makes
  // them first.
  const states = statuses.map((each) => cellState(each, jobs));
  const own = cellState(video, jobs);
  const state = states.includes("making") ? "making" : own === "waiting" && !waiting.length ? video.state : own;
  const queued = state === "queued" || state === "making";
  const needed = statuses.some((each) => needsWork(each.state));
  const note = state === "done" || state === "skipped" || (state === "waiting" && waiting.length) ? null : notes(names)[state];
  const problem = statuses.map(problemOf).find((each) => each !== null);
  const whole = `The whole ${names.project}`;
  return (
    <div className={styles.filmCard}>
      <header className={styles.filmHeader}>
        <p className={controls.hint}>
          {capitalized(names.scenes)} follow each other in order, each fading in and out as it&apos;s set to, and the sound
          is brought to the {names.project}&apos;s loudness over the whole.
        </p>
        {video.takes > 0 && (
          <Link href={`?output=${outputKey(video)}`} scroll={false} className={styles.takesLink}>
            <StateBadge state={state} />
            <span>{video.takes === 1 ? "1 take" : `${video.takes} takes`}</span>
          </Link>
        )}
      </header>
      {url && (
        <video
          key={url}
          className={styles.filmVideo}
          style={{ "--ratio": project.aspect_ratio.replace(":", " / ") } as CSSProperties}
          src={url}
          poster={poster ?? undefined}
          controls
          preload="metadata"
          aria-label={whole}
        >
          {captionsUrl && <track kind="captions" src={captionsUrl} label="Captions" />}
        </video>
      )}
      {behind.length > 0 && (
        <p id="film-behind" className={styles.filmMessage}>
          <ScenePlaces projectId={project.id} scenes={behind.map(({ scene }) => scene)} places={places} names={names} />{" "}
          {behind.length === 1 ? "isn't" : "aren't"} up to date: the {names.project} {needed ? "would show" : "shows"}{" "}
          {behind.length === 1 ? "it as it was" : "them as they were"} last put together. Make what needs work on{" "}
          {behind.length === 1 ? "its page" : "their pages"}, then make the {names.project}
          {url && " again"}. {updateCost(behind, places, names)}
        </p>
      )}
      {url && (
        <div
          className={styles.filmActions}
          role="group"
          aria-label="Download"
          aria-describedby={about || undefined}
        >
          <a href={urlOf(video, { download: true })!} download className={controls.secondary}>
            <Icon name="download" size={16} />
            Video (MP4)
          </a>
          {captionsUrl && (
            <>
              <a href={urlOf(captions, { download: true })!} download className={controls.secondary}>
                <Icon name="download" size={16} />
                Captions (VTT)
              </a>
              <a href={urlOf(captions, { download: true, format: "srt" })!} download className={controls.secondary}>
                <Icon name="download" size={16} />
                Captions (SRT)
              </a>
            </>
          )}
        </div>
      )}
      {waiting.length > 0 && (
        <p id="film-waits" className={styles.filmMessage}>
          {outdated && url && `This ${names.project} was made before the latest changes. `}
          <ScenePlaces projectId={project.id} scenes={waiting} places={places} names={names} />{" "}
          {waiting.length === 1 ? "needs" : "need"} putting together first
          {url ? `, to make the ${names.project} again` : ""}.
        </p>
      )}
      {note && <p className={state === "stale" || state === "failed" ? styles.filmMessage : controls.hint}>{note}</p>}
      {problem && <p className={styles.filmMessage}>{problem}</p>}
      {needed && waiting.length === 0 && (
        <div className={styles.filmActions}>
          <ActionButton
            action={makeFilm.bind(null, project.id)}
            className={controls.primary}
            pendingLabel="Queuing…"
            disabled={queued}
          >
            <Icon name="play" size={16} />
            {video.state === "stale" ? "Make it again" : `Make the ${names.project}`}
          </ActionButton>
        </div>
      )}
    </div>
  );
}

/** Scenes (by number) as a message starts with them, "Scenes 2 and 4": each by its place, which opens its page. */
function ScenePlaces({
  projectId,
  scenes,
  places,
  names,
}: {
  projectId: string;
  scenes: number[];
  places: Map<number, number>;
  names: Names;
}) {
  return (
    <>
      {capitalized(scenes.length === 1 ? names.scene : names.scenes)}{" "}
      {scenes.map((number, index) => (
        <Fragment key={number}>
          {index > 0 && (index === scenes.length - 1 ? " and " : ", ")}
          <Link href={`/projects/${encodeURIComponent(projectId)}/scenes/${number}`}>{places.get(number)}</Link>
        </Fragment>
      ))}
    </>
  );
}

/** Whether bringing these scenes up to date can cost something, and which, when that isn't all of them. */
function updateCost(behind: ReturnType<typeof filmBehind>, places: Map<number, number>, names: Names): string {
  const costly = behind.filter(({ costs }) => costs).map(({ scene }) => String(places.get(scene)));
  if (!costly.length) return "That costs nothing.";
  const [of, says] = costly.length === 1 ? [names.scene, "its page says"] : [names.scenes, "their pages say"];
  const which = costly.length < behind.length ? ` for ${of} ${andList(costly)}` : "";
  return `That can cost something${which}: ${says} how much, as far as that's known, before anything is made.`;
}
