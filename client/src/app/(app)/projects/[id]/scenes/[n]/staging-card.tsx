import Link from "next/link";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { StateBadge } from "@/components/state-badge";
import type { Project, Script, Staging } from "@/lib/api";
import { setViewUrl, shotViewUrl, viewVersion } from "@/lib/files";
import type { SceneLabels } from "@/lib/numbering";
import { needsWork, type Cell } from "@/lib/scene-board";
import { asSentence } from "@/lib/sentences";

import { ActionButton } from "../../action-button";
import { runScene } from "./actions";
import styles from "./scene.module.css";

/**
 * The scene's staging at one of its places (location), for a project staged in 3D: where everyone is in the place's set
 * as it starts, from above, and each staged shot's view through its camera, with its characters as plain figures in
 * their colours. They're pictures of the 3D layout, drawn before anything is paid for, to check before the plates and
 * keyframes are drawn from them. Each shot's view opens its plate's takes; the staging's takes, and changing it by
 * describing the change, open from the badge and "Ask for a change"; "Move people and cameras" leads to where that's
 * done by hand. What a run changes of it is said over the button that asks for one, and so is that its set has changed
 * under it, though everyone still fits, until the plates are drawn from the new one. set: the place's set in use, by
 * its take. plates: the cells of the shots' plates, in the script's order. price: what staging it costs, in a sentence, or
 * "" for nothing.
 */
export function StagingCard({
  projectId,
  scene,
  project,
  script,
  cell,
  location,
  staging,
  set,
  plates,
  labels,
  price,
}: {
  projectId: string;
  scene: number;
  busy: boolean;
  project: Project;
  script: Script | null;
  cell: Cell;
  location: string;
  staging: Staging | null;
  set: number | null;
  plates: Cell[];
  labels: SceneLabels;
  price: string;
}) {
  const run = (action: "run" | "redo") => runScene.bind(null, projectId, scene, { action, step: "staging", location });
  const queued = cell.state === "queued" || cell.state === "making";
  const version = viewVersion(location, set, cell.status.selected);
  const setChanged = cell.status.made_before.length > 0 && plates.some((plate) => needsWork(plate.status.state));
  const place = project.locations.find((each) => each.id === location);
  // The staged shots, in the script's order: those with a camera and a plate to draw. One that has left the place has no
  // plate any more, though the staging still has its camera.
  const shots = (script?.shots ?? []).flatMap(({ id }) => {
    const plate = plates.find((each) => each.status.target.shot === id);
    return id && staging?.shots[id] && plate ? [{ id, plate }] : [];
  });
  return (
    <section className={styles.scriptCard} aria-labelledby="staging">
      <header className={styles.cardHeader}>
        <h2 id="staging">
          <Icon name="location" size={18} />
          Staging
        </h2>
        <Link href={`?output=${cell.key}`} scroll={false} className={styles.takesLink}>
          <StateBadge state={cell.state} />
          {cell.status.takes > 0 && <span>{cell.status.takes === 1 ? "1 take" : `${cell.status.takes} takes`}</span>}
        </Link>
      </header>
      {staging && place ? (
        <>
          <p className={styles.scriptSummary}>
            Where everyone is in <bdi>{place.name}</bdi>&apos;s set, and each shot&apos;s camera. Check the views: each
            keyframe is drawn one person at a time where their figure stands.
          </p>
          <ul className={styles.views}>
            <li>
              {/* eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it */}
              <img src={setViewUrl(project.id, location, scene, version)} alt="" loading="lazy" className={styles.above} />
              <span>From above</span>
            </li>
            {shots.map(({ id, plate }) => (
              <li key={id}>
                <Link href={`?output=${plate.key}`} scroll={false} title="Open its plate's takes">
                  {/* eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it */}
                  <img src={shotViewUrl(project.id, scene, id, version)} alt="" loading="lazy" />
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
      {cell.status.message && needsWork(cell.status.state) && <p className={styles.message}>{asSentence(cell.status.message)}</p>}
      {staging && setChanged && (
        <p className={styles.message} data-testid="staging-set">
          The set has changed since this was staged. Everyone still fits; look at the shots again before their plates are
          drawn.
        </p>
      )}
      {staging && !queued && cell.status.run_changes && (
        <p className={controls.hint} data-testid="staging-changes">
          {cell.status.run_changes}
        </p>
      )}
      <div className={styles.cardActions}>
        {staging && (
          <Link href={`?output=${cell.key}`} scroll={false} className={controls.secondary}>
            Ask for a change
          </Link>
        )}
        {shots.length > 0 && (
          <Link href={`/projects/${encodeURIComponent(projectId)}/scenes/${scene}/staging`} className={controls.secondary}>
            <Icon name="video" size={16} />
            Move people and cameras
          </Link>
        )}
        {needsWork(cell.status.state) || !staging ? (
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
