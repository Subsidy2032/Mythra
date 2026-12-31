import Link from "next/link";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { StateBadge } from "@/components/state-badge";
import type { Editing, Names, Project, ProjectRules } from "@/lib/api";
import { needsWork, sceneProblem, unfilmed, type Board, type CellState } from "@/lib/scene-board";
import { endCardLabel } from "@/lib/transitions";
import { keyframeStep } from "@/lib/workflow";

import { ActionButton } from "../../action-button";
import { runScene } from "./actions";
import styles from "./scene.module.css";
import { selectedUrl } from "./storyboard";
import { EdgesForm } from "./transitions";

/** What the player says about the scene's video, by where it stands, with what the workflow calls a scene. */
const notes = ({ scene }: Names): Record<Exclude<CellState, "done" | "skipped">, string> => ({
  waiting: `Once every shot's video and sound is made, they're put together here so you can watch the whole ${scene}.`,
  pending: `Every shot is ready: put them together to watch the whole ${scene}.`,
  stale: `Out of date: a shot or sound has changed since the ${scene} was put together.`,
  failed: `Putting the ${scene} together failed.`,
  queued: "Queued to be put together.",
  making: `Putting the ${scene} together…`,
});

/**
 * The whole scene as one video, with its captions, once its shots are put together; until then, where that stands. An
 * out-of-date one still plays, with a way to put it together again. Its takes open from the badge, the video and its
 * captions download from links under it, and "Edit the scene" opens its editor, which works from the shots' own files,
 * so also before the scene is put together. Until every shot has a video (made by the step picture names) the link is
 * "Preview the scene": the editor plays the keyframes in their place, so the timing can be checked before the videos.
 */
export function ScenePlayer({
  projectId,
  scene,
  project,
  board,
  busy,
  editing,
  rules,
  names,
  picture,
}: {
  projectId: string;
  scene: number;
  project: Project;
  board: Board;
  busy: boolean;
  editing: Editing;
  rules: ProjectRules;
  names: Names;
  picture: string;
}) {
  const video = board.sceneVideo;
  // Before the script, there are no shots to put together.
  if (!video || board.shots.length === 0) return null;
  const { state, status } = video;
  const url = selectedUrl(project, video);
  const captions = board.captions && selectedUrl(project, board.captions);
  // Shown by its first shot's image until it plays, as a shot's video is.
  const posterStep = keyframeStep(board.shotSteps);
  const posterCell = posterStep && board.shots[0].cells[posterStep.name]?.[0];
  const poster = posterCell ? selectedUrl(project, posterCell) : null;
  const queued = state === "queued" || state === "making";
  const note = state === "done" || state === "skipped" ? null : notes(names)[state];
  const problem = queued ? null : sceneProblem(board);
  const whole = `The whole ${names.scene}`;
  const preview = unfilmed(board, picture);
  return (
    <section className={styles.scriptCard} aria-labelledby="scene-video">
      <header className={styles.cardHeader}>
        <h2 id="scene-video">
          <Icon name="video" size={18} />
          {whole}
        </h2>
        {status.takes > 0 && (
          <Link href={`?output=${video.key}`} scroll={false} className={styles.takesLink}>
            <StateBadge state={state} />
            <span>{status.takes === 1 ? "1 take" : `${status.takes} takes`}</span>
          </Link>
        )}
      </header>
      {url && (
        <video key={url} className={styles.sceneVideo} src={url} poster={poster ?? undefined} controls preload="metadata" aria-label={whole}>
          {captions && <track kind="captions" src={captions} label="Captions" />}
        </video>
      )}
      <div className={styles.cardActions}>
        <Link href="?edit=scene" scroll={false} className={controls.secondary}>
          <Icon name={preview ? "play" : "edit"} size={16} />
          {preview ? "Preview" : "Edit"} the {names.scene}
        </Link>
        <span className={controls.hint}>
          {preview
            ? "Plays what's made so far, so you can check the timing before the videos, which cost the most: a shot " +
              `without one is shown by ${posterStep ? "its keyframe, or by " : ""}what the script says happens in it.`
            : "Trim shots, move sounds against the picture, and set the music and the levels."}
        </span>
      </div>
      {url && (
        <div className={styles.cardActions} role="group" aria-label="Download">
          <a href={selectedUrl(project, video, { download: true })!} download className={controls.secondary}>
            <Icon name="download" size={16} />
            Video (MP4)
          </a>
          {board.captions && captions && (
            <>
              <a href={selectedUrl(project, board.captions, { download: true })!} download className={controls.secondary}>
                <Icon name="download" size={16} />
                Captions (VTT)
              </a>
              <a
                href={selectedUrl(project, board.captions, { download: true, format: "srt" })!}
                download
                className={controls.secondary}
              >
                <Icon name="download" size={16} />
                Captions (SRT)
              </a>
            </>
          )}
        </div>
      )}
      {url && captions && (
        <p className={controls.hint}>
          The video carries its captions for players that can show them; some platforms ask for them as a separate VTT or
          SRT file.
        </p>
      )}
      <EdgesForm
        projectId={projectId}
        scene={scene}
        busy={busy}
        editing={editing}
        maxFade={rules.max_transition_seconds}
        maxBlack={rules.max_black_seconds}
      />
      {editing.end_card && (
        <p className={controls.hint}>
          {endCardLabel(editing.end_card, project.graphics.find((each) => each.id === editing.end_card?.graphic)?.name ?? null)}.{" "}
          <Link href="?edit=scene" scroll={false}>
            Change it in the editor
          </Link>
        </p>
      )}
      {note && <p className={state === "stale" || state === "failed" ? styles.message : controls.hint}>{note}</p>}
      {problem && <p className={styles.message}>{problem}</p>}
      {needsWork(status.state) && status.ready && (
        <div className={styles.cardActions}>
          <ActionButton
            action={runScene.bind(null, projectId, scene, { action: "run", step: status.step })}
            className={controls.primary}
            pendingLabel="Queuing…"
            disabled={queued}
          >
            <Icon name="play" size={16} />
            {status.state === "stale" ? "Put it together again" : `Put the ${names.scene} together`}
          </ActionButton>
        </div>
      )}
    </section>
  );
}
