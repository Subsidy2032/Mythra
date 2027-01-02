import Link from "next/link";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { StateBadge } from "@/components/state-badge";
import type { Project, Staging } from "@/lib/api";
import { setViewUrl, shotViewUrl, viewVersion } from "@/lib/files";
import type { SceneLabels } from "@/lib/numbering";
import { EDITS_WAIT, needsWork, placeName, stagedThere, type Cell, type ShotRow } from "@/lib/scene-board";
import { asSentence } from "@/lib/sentences";

import { ActionButton } from "../../action-button";
import { saveSettings } from "../../take-actions";
import { runScene } from "./actions";
import styles from "./scene.module.css";

/** How long the longer side of a view on the card is, in pixels: at least twice what it's shown at. */
const VIEW_SIZE = 480;

/**
 * The scene's staging at one of its places (location), for a project staged in 3D: where everyone is in the place's set
 * as it starts, from above, and each staged shot's view through its camera, with its characters as plain figures in
 * their colours. They're pictures of the 3D layout, drawn before anything is paid for, to check before the plates and
 * keyframes are drawn from them. Each shot's view opens its plate's takes; the staging's takes, and changing it by
 * describing the change, open from the badge and "Ask for a change"; "Move people and cameras" leads to where that's
 * done by hand. What a run changes of it is said over the button that asks for one, and so is that its set has changed
 * under it, though everyone still fits, until the plates are drawn from the new one.
 *
 * A place the scene isn't staged at says why instead, in the API's words, with "Stage it here", which makes nothing by
 * itself: the next run says what it then makes, and what that comes to. waits: why that waits, or null when it can be
 * pressed.
 *
 * several: whether the scene has other places, so each card is named. set: the place's set in use, by its take. rows:
 * the shots there, in the script's order; plates: the step that makes their plates. price: what staging it costs, in a
 * sentence, or "" for nothing.
 */
export function StagingCard({
  projectId,
  scene,
  sceneName,
  busy,
  project,
  cell,
  location,
  several,
  waits,
  staging,
  set,
  rows,
  plates,
  labels,
  price,
}: {
  projectId: string;
  scene: number;
  sceneName: string;
  busy: boolean;
  project: Project;
  cell: Cell;
  location: string;
  several: boolean;
  waits: string | null;
  staging: Staging | null;
  set: number | null;
  rows: ShotRow[];
  plates: string;
  labels: SceneLabels;
  price: string;
}) {
  const { status } = cell;
  const run = (action: "run" | "redo") => runScene.bind(null, projectId, scene, { action, step: "staging", location });
  const queued = cell.state === "queued" || cell.state === "making";
  const version = viewVersion(location, set, status.selected);
  const name = placeName(project, location);
  // The staged shots, in the script's order: those with a camera and a plate to draw.
  const shots = rows.flatMap(({ id, cells }) => {
    const plate = cells[plates]?.[0];
    return staging?.shots[id] && plate ? [{ id, plate }] : [];
  });
  const setChanged = status.made_before.length > 0 && shots.some(({ plate }) => needsWork(plate.status.state));
  const heading = `staging-${location}`;
  const here = `/projects/${encodeURIComponent(projectId)}/scenes/${scene}/staging`;
  const header = (
    <header className={styles.cardHeader}>
      <h2 id={heading}>
        <Icon name="location" size={18} />
        <span>
          Staging{several && <> · <bdi>{name}</bdi></>}
        </span>
      </h2>
      <Link href={`?output=${cell.key}`} scroll={false} className={styles.takesLink}>
        <StateBadge state={cell.state} />
        {status.takes > 0 && <span>{status.takes === 1 ? "1 take" : `${status.takes} takes`}</span>}
      </Link>
    </header>
  );
  if (!stagedThere(status)) {
    return (
      <section className={styles.scriptCard} aria-labelledby={heading}>
        {header}
        <p className={styles.scriptSummary} dir="auto">
          {asSentence(status.message ?? "")}
        </p>
        <p className={controls.hint}>
          Staged here, its keyframes are drawn in its set, one person at a time where they&apos;re placed. Saying so makes
          nothing and costs nothing: the keyframes its shots have are then to be drawn again, and the ones there are stay
          among their takes. The next run of the {sceneName} says what it makes of it, and for how much.
        </p>
        <div className={styles.cardActions}>
          <ActionButton
            action={saveSettings.bind(null, projectId, { step: status.step, target: status.target }, { needed: true })}
            className={controls.secondary}
            pendingLabel="Saving…"
            disabled={busy || waits !== null}
            title={busy ? EDITS_WAIT : (waits ?? undefined)}
          >
            <Icon name="location" size={16} />
            Stage it here
          </ActionButton>
        </div>
      </section>
    );
  }
  return (
    <section className={styles.scriptCard} aria-labelledby={heading}>
      {header}
      {staging ? (
        <>
          <p className={styles.scriptSummary}>
            Where everyone is in <bdi>{name}</bdi>&apos;s set, and each shot&apos;s camera. Check the views: each
            keyframe is drawn one person at a time where their figure stands.
          </p>
          <ul className={styles.views}>
            <li>
              {/* eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it */}
              <img src={setViewUrl(project.id, location, scene, version, { size: VIEW_SIZE })} alt="" loading="lazy" className={styles.above} />
              <span>From above</span>
            </li>
            {shots.map(({ id, plate }) => (
              <li key={id}>
                <Link href={`?output=${plate.key}`} scroll={false} title="Open its plate's takes">
                  {/* eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it */}
                  <img src={shotViewUrl(project.id, scene, id, version, { size: VIEW_SIZE })} alt="" loading="lazy" />
                  <span>{labels.shot(id)}</span>
                </Link>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className={controls.hint}>
          {cell.state === "waiting"
            ? "It waits for its location's set: make the sets, and check each from above, then stage it."
            : "Not staged yet. The text model places everyone in the location's set, and gives each shot a camera."}
        </p>
      )}
      {status.message && needsWork(status.state) && <p className={styles.message}>{asSentence(status.message)}</p>}
      {staging && setChanged && (
        <p className={styles.message} data-testid="staging-set">
          The set has changed since this was staged. Everyone still fits; look at the shots again before their plates are
          drawn.
        </p>
      )}
      {staging && !queued && status.run_changes && (
        <p className={controls.hint} data-testid="staging-changes">
          {status.run_changes}
        </p>
      )}
      <div className={styles.cardActions}>
        {staging && (
          <Link href={`?output=${cell.key}`} scroll={false} className={controls.secondary}>
            Ask for a change
          </Link>
        )}
        {shots.length > 0 && (
          <Link href={several ? `${here}?${new URLSearchParams({ shot: shots[0].id })}` : here} className={controls.secondary}>
            <Icon name="video" size={16} />
            Move people and cameras
          </Link>
        )}
        {needsWork(status.state) || !staging ? (
          <ActionButton
            action={run("run")}
            className={controls.primary}
            pendingLabel="Queuing…"
            disabled={queued || cell.state === "waiting"}
          >
            <Icon name={staging ? "redo" : "play"} size={16} />
            {queued ? "Staging…" : staging ? "Stage it again" : "Stage it"}
          </ActionButton>
        ) : (
          <ActionButton
            action={run("redo")}
            className={controls.secondary}
            pendingLabel="Queuing…"
            title="Writes all of it anew: where everyone is, and every shot's camera"
            disabled={queued}
          >
            <Icon name="redo" size={16} />
            Stage another take
          </ActionButton>
        )}
      </div>
      {/* While it waits for its set there's nothing to press, and how much it asks of the model isn't known. */}
      {price && cell.state !== "waiting" && <p className={controls.hint}>{price}</p>}
    </section>
  );
}
