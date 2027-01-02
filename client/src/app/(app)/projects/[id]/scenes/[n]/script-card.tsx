import Link from "next/link";
import { Fragment } from "react";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { StateBadge } from "@/components/state-badge";
import type { Project, Script } from "@/lib/api";
import { needsWork, outputKey, referenceParts, type Cell } from "@/lib/scene-board";
import { rulesNotKept } from "@/lib/script-change";

import { ActionButton } from "../../action-button";
import { runScene } from "./actions";
import styles from "./scene.module.css";
import { WriteScriptAgain } from "./write-script-again";

/**
 * A cue of the script's music or ambience in words: what's new, or which of the project's tracks it uses. Mostly the
 * app's own words, so what was typed in them (a track's name, the description) is set apart in its own direction.
 */
function cue(
  project: Project,
  { needed, description, track, variation_of }: Script["music"] & { variation_of?: string | null },
  none: string,
) {
  const name = (id: string) => <bdi>{project.tracks.find((each) => each.id === id)?.name ?? id}</bdi>;
  if (!needed) return none;
  if (track) return <>The track “{name(track)}”</>;
  if (variation_of) {
    return (
      <>
        New, based on “{name(variation_of)}”: <bdi>{description}</bdi>
      </>
    );
  }
  return description ? <bdi>{description}</bdi> : "New, as the scene calls for";
}

/**
 * The scene's script: its summary, its music and ambience, and where it stands, with ways to write it (by the text
 * model or by hand), edit it, write another (to about targetSeconds, which writing it again asks first), or have the
 * text model change it (in its takes' panel); its takes open from the badge. A script written before some of the
 * project's rules says so, with a way to apply them, and one written before its place's set, with a way to fit it. price:
 * what writing it costs, in a sentence, or "" for nothing.
 */
export function ScriptCard({
  projectId,
  scene,
  project,
  script,
  cell,
  targetSeconds,
  price,
}: {
  projectId: string;
  scene: number;
  busy: boolean;
  project: Project;
  script: Script | null;
  cell: Cell | null;
  targetSeconds: number | null;
  price: string;
}) {
  const editor = `/projects/${encodeURIComponent(projectId)}/scenes/${scene}/script`;
  const run = runScene.bind(null, projectId, scene, { action: "run", step: "script" });
  const queued = cell?.state === "queued" || cell?.state === "making";
  const notKept = rulesNotKept(script, project.rules);
  const beforeSets = cell?.status.made_before ?? [];
  return (
    <section className={styles.scriptCard} aria-labelledby="script">
      <header className={styles.cardHeader}>
        <h2 id="script">
          <Icon name="document" size={18} />
          Script
        </h2>
        {cell && (
          <Link href="?output=script" scroll={false} className={styles.takesLink}>
            <StateBadge state={cell.state} />
            {cell.status.takes > 0 && <span>{cell.status.takes === 1 ? "1 take" : `${cell.status.takes} takes`}</span>}
          </Link>
        )}
      </header>
      {script ? (
        <>
          <p className={styles.scriptSummary} dir="auto">{script.summary}</p>
          <dl className={styles.cues}>
            <div>
              <dt>Music</dt>
              <dd>{cue(project, script.music, "None")}</dd>
            </div>
            <div>
              <dt>Ambience</dt>
              <dd>{cue(project, script.ambience, "None")}</dd>
            </div>
            <div>
              <dt>Shots</dt>
              <dd>{script.shots.length}</dd>
            </div>
          </dl>
        </>
      ) : (
        <p className={controls.hint}>
          No script yet. The text model writes it from the direction, the project&apos;s bible and the scenes before; or
          write it yourself.
        </p>
      )}
      {cell?.status.message && needsWork(cell.status.state) && <p className={styles.message}>{cell.status.message}</p>}
      {script && notKept.length > 0 && (
        <p className={styles.message} data-testid="script-rules">
          {notKept.length === 1 ? "Written before a rule: " : `Written before ${notKept.length} of the project's rules: `}
          {notKept.map((rule, index) => (
            <Fragment key={rule}>
              {index > 0 && ", "}“<bdi>{rule}</bdi>”
            </Fragment>
          ))}
          .{" "}
          <Link href="?output=script" scroll={false}>
            Apply {notKept.length === 1 ? "it" : "them"}
          </Link>
        </p>
      )}
      {beforeSets.map((set) => (
        <p key={outputKey(set)} className={styles.message} data-testid="script-set">
          Written before{" "}
          <Link href={`?output=${outputKey(set)}`} scroll={false}>
            <bdi>{referenceParts(project, set.target).name}</bdi>&apos;s set
          </Link>{" "}
          as it is now, which the shots there are drawn in, so what the script puts on the left can be on the right.{" "}
          <Link href="?output=script" scroll={false}>
            Fit it to the set
          </Link>
        </p>
      ))}
      <div className={styles.cardActions}>
        {script ? (
          <>
            <Link href={editor} className={controls.secondary}>
              Edit script
            </Link>
            <Link href="?output=script" scroll={false} className={controls.secondary}>
              Ask for a change
            </Link>
            <WriteScriptAgain
              projectId={projectId}
              scene={scene}
              targetSeconds={targetSeconds}
              price={price}
              outdated={cell !== null && needsWork(cell.status.state)}
              queued={queued}
            />
          </>
        ) : (
          <>
            <ActionButton action={run} className={controls.primary} pendingLabel="Queuing…" disabled={queued}>
              <Icon name="play" size={16} />
              {queued ? "Writing…" : "Write script"}
            </ActionButton>
            <Link href={editor} className={controls.secondary}>
              Write it yourself
            </Link>
          </>
        )}
      </div>
      {/* Another take's price is in the question it asks first. */}
      {!script && price && <p className={controls.hint}>{price}</p>}
    </section>
  );
}
