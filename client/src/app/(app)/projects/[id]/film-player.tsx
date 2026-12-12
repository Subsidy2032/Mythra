import { Fragment, type CSSProperties } from "react";
import Link from "next/link";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { StateBadge } from "@/components/state-badge";
import type { Job, Names, Project, SceneSummary, SlotStatus, StepInfo } from "@/lib/api";
import { takeUrl, type TakeFileOptions } from "@/lib/files";
import {
  cellState,
  filmStep,
  filmWaitsFor,
  needsWork,
  outputKey,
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
  stale: `Out of date: a ${scene} has been put together again, added or deleted since the ${project} was made.`,
  failed: `Making the ${project} failed.`,
  queued: "Queued to be made.",
  making: `Making the ${project}…`,
});

/**
 * The whole film: the project's scenes put together in story order as one video, with its captions, for a workflow
 * whose scenes make one story (statuses: its outputs', none otherwise). Until every scene is put together, it names
 * those it waits for; an out-of-date film still plays, with a way to make it again. Its takes open from the badge, and
 * the video and its captions download from links under it, named after the project.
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
  const waiting = filmWaitsFor(statuses).filter((number) => places.has(number));
  // Making its captions is making the film too, and the video waiting only for them can be made: the film's job makes
  // them first.
  const states = statuses.map((each) => cellState(each, jobs));
  const own = cellState(video, jobs);
  const state = states.includes("making") ? "making" : own === "waiting" && !waiting.length ? video.state : own;
  const queued = state === "queued" || state === "making";
  const needed = statuses.some((each) => needsWork(each.state));
  const note = state === "done" || state === "skipped" || (state === "waiting" && waiting.length) ? null : notes(names)[state];
  const problem = statuses.find((each) => each.state === "failed" && each.message)?.message;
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
      {url && (
        <div className={styles.filmActions} role="group" aria-label="Download">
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
        <p className={styles.filmMessage}>
          {waiting.length === 1 ? capitalized(names.scene) : capitalized(names.scenes)}{" "}
          {waiting.map((number, index) => (
            <Fragment key={number}>
              {index > 0 && (index === waiting.length - 1 ? " and " : ", ")}
              <Link href={`/projects/${encodeURIComponent(project.id)}/scenes/${number}`}>{places.get(number)}</Link>
            </Fragment>
          ))}{" "}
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
