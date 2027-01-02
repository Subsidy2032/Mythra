import type { CSSProperties } from "react";
import Link from "next/link";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { StateBadge } from "@/components/state-badge";
import type { BibleEntry, Job, Project, SlotStatus, StepInfo } from "@/lib/api";
import { referenceUrl, setViewUrl } from "@/lib/files";
import { ENTRY_LABELS, type EntryKind } from "@/lib/project-form";
import { cellState, outputKey } from "@/lib/scene-board";
import { setStep } from "@/lib/workflow";

import styles from "./project.module.css";

// The shape each kind's images are drawn in, as in the project form: a portrait, a wide shot, a square.
const RATIOS: Record<EntryKind, string> = { character: "4 / 5", location: "16 / 9", prop: "1 / 1" };
const ICONS = { character: "character", location: "location", prop: "prop" } as const;
// How long a side of a set's picture is here, in pixels: twice what it's shown at, at most.
const SET_SIZE = 320;

/**
 * The bible's reference images, by character, location and prop: each entry's main image and extra ones, with the take
 * in use and where it stands; and after a location's, in a project staged in 3D, its set, seen from above. Each opens
 * its takes (the page's ?output=). steps: the project's.
 */
export function References({
  project,
  references,
  jobs,
  steps,
}: {
  project: Project;
  references: SlotStatus[];
  jobs: Job[];
  steps: StepInfo[];
}) {
  const set = setStep(steps);
  const byKey = new Map(references.map((status) => [outputKey(status), status]));
  const kinds: [EntryKind, BibleEntry[]][] = [
    ["character", project.characters],
    ["location", project.locations],
    ["prop", project.props],
  ];
  if (kinds.every(([, entries]) => !entries.length)) {
    return (
      <p className={styles.emptyPart}>
        No characters, locations or props yet.{" "}
        <Link href={`/projects/${encodeURIComponent(project.id)}/edit`}>Add them to the project</Link>, or let the
        scripts bring them in.
      </p>
    );
  }
  return kinds
    .filter(([, entries]) => entries.length)
    .map(([kind, entries]) => (
      <div key={kind} className={styles.referenceKind}>
        <h3>
          <Icon name={ICONS[kind]} size={16} />
          {ENTRY_LABELS[kind].many}
        </h3>
        <ul className={styles.entries} style={{ "--ratio": RATIOS[kind] } as CSSProperties}>
          {entries.map((entry) => (
            <li key={entry.id} className={styles.entry}>
              <p className={styles.entryName}>
                <bdi>{entry.name}</bdi>
                {entry.must_match && <span className={controls.optional}>Uploaded only</span>}
              </p>
              <div className={styles.images}>
                {[{ id: null, label: "Main" }, ...entry.extra_images].map(({ id, label }) => {
                  const key = outputKey({
                    step: "reference_image",
                    target: { scene: null, shot: null, effect: null, asset_kind: kind, asset_id: entry.id, image: id },
                  });
                  const status = byKey.get(key);
                  return (
                    status && (
                      <Link key={key} href={`?output=${key}`} scroll={false} className={styles.reference}>
                        {status.selected !== null ? (
                          // eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it
                          <img src={referenceUrl(project.id, kind, entry.id, status.selected, id)} alt="" />
                        ) : (
                          <span className={styles.noImage} aria-hidden>
                            <Icon name="image" size={20} />
                          </span>
                        )}
                        <span className={styles.referenceLabel}>
                          <bdi>{label}</bdi>
                          <StateBadge state={cellState(status, jobs)} compact />
                        </span>
                      </Link>
                    )
                  );
                })}
                {set && kind === "location" && (
                  <SetLink project={project} location={entry.id} step={set} byKey={byKey} jobs={jobs} />
                )}
              </div>
            </li>
          ))}
        </ul>
      </div>
    ));
}

/** A location's set among its images: its picture from above, or an icon while it has none, or is turned off. */
function SetLink({
  project,
  location,
  step,
  byKey,
  jobs,
}: {
  project: Project;
  location: string;
  step: StepInfo;
  byKey: Map<string, SlotStatus>;
  jobs: Job[];
}) {
  const target = { scene: null, shot: null, effect: null, asset_kind: "location" as const, asset_id: location, image: null };
  const key = outputKey({ step: step.name, target });
  const status = byKey.get(key);
  if (!status) return null;
  return (
    <Link href={`?output=${key}`} scroll={false} className={styles.reference}>
      {status.selected !== null ? (
        // eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it
        <img
          src={setViewUrl(project.id, location, null, status.selected, { size: SET_SIZE })}
          alt=""
          loading="lazy"
          className={styles.fromAbove}
        />
      ) : (
        <span className={styles.noImage} aria-hidden>
          <Icon name="location" size={20} />
        </span>
      )}
      <span className={styles.referenceLabel}>
        {step.label}
        <StateBadge state={cellState(status, jobs)} compact />
      </span>
    </Link>
  );
}
