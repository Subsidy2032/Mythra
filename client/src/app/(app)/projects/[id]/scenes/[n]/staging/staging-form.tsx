"use client";

import { unstable_rethrow } from "next/navigation";
import {
  startTransition,
  useActionState,
  useEffect,
  useEffectEvent,
  useReducer,
  useRef,
  useState,
  type FormEvent,
} from "react";

import { ActionBar } from "@/components/action-bar";
import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { LeaveLink } from "@/components/leave-link";
import { useLeaveWarning } from "@/components/leave-warning";
import { useNames } from "@/components/names";
import { useNumbering, useSceneLabels } from "@/components/numbering";
import type { Job, ProjectRules, SceneCosts, ShotStaging, Staging, StagingCamera, StagingCheck, StagingParts, StepInfo } from "@/lib/api";
import { costsByOutput, runCost, totalNote } from "@/lib/costs";
import type { Refusal } from "@/lib/live-jobs";
import { scenePlace } from "@/lib/numbering";
import { sameValue } from "@/lib/same-value";
import { outOfDateNotice, outOfDateWith, outputKey, stagingWaits } from "@/lib/scene-board";
import type { Viewpoint } from "@/lib/stage-room";
import { heightSet, OFF_WALL, settled } from "@/lib/staging";
import { history, historyOf } from "@/lib/timeline";
import { capitalized } from "@/lib/workflow";

import { RefusedSession } from "../../../refused-session";
import { RoomView } from "../../../room-view";
import { sessionRefusal, useLiveJobs } from "../../../use-live-jobs";
import { checkSceneStaging, type StagingSaved } from "./actions";
import { Plan } from "./plan";
import { ShotView } from "./shot-view";
import styles from "./staging.module.css";

/** How long after the last change what saving would do is asked, in milliseconds. */
const CHECK_AFTER = 400;

/** A staging, and what there is to draw of it. */
type Saved = { staging: Staging; parts: StagingParts };

/**
 * A staged scene's cameras, a shot at a time: what the shot's camera sees, as it's moved; a plan of the set, where the
 * camera and the point it looks at are dragged, or in its place the room itself, which is only looked round; sliders
 * for their heights and for how much the camera sees; and what each of the shot's characters is doing, in the words the
 * image model is told. Saving makes a new take of the staging, and says first what that puts out of date. shots: those
 * with a camera, in the script's order, with what the script says each shows; first: the one shown first. saved: the
 * staging in use, which a job, or another tab, can put another in place of while this is open: an untouched form goes
 * on from that one, and one with changes says so and offers it (as ScriptForm does with a script). Where no job tells
 * of it, asking what saving does finds it out, and a save before that is refused, so nothing is saved over a staging
 * that wasn't told of; it's loaded only once the person opens it, since the page may then have other shots, or lead
 * back to the scene. limits: how much a camera can see. jobs: the project's unfinished ones: saving waits while one
 * makes this staging or a script.
 */
export function StagingForm({
  projectId,
  projectTitle,
  scene,
  aspect,
  shots,
  first,
  saved,
  steps,
  limits,
  costs,
  jobs,
  action,
}: {
  projectId: string;
  projectTitle: string;
  scene: number;
  aspect: number;
  shots: { id: string; visual: string }[];
  first: string;
  saved: Saved;
  steps: StepInfo[];
  limits: ProjectRules["staging"];
  costs: SceneCosts;
  jobs: Job[];
  action: (state: StagingSaved, sent: { staging: Staging; take: number }) => Promise<StagingSaved>;
}) {
  const names = useNames();
  const labels = useSceneLabels();
  const numbering = useNumbering();
  const place = scenePlace(numbering, scene);
  const { refusal, turnAway } = useLiveJobs(projectId, jobs, true);
  // Whatever goes wrong is said here: an action that fails would otherwise take the page away, with what's been moved.
  const [state, dispatch, pending] = useActionState(async (last: StagingSaved, sent: { staging: Staging; take: number }) => {
    let refused: Refusal | null;
    try {
      const saved = await action(last, sent);
      if (!saved || !("refusal" in saved)) return saved;
      refused = saved.refusal;
    } catch (error) {
      // Saved, it goes back to the scene.
      unstable_rethrow(error);
      refused = await sessionRefusal(projectId);
    }
    if (!refused) return { error: "Mythra didn't answer, so this may not be saved. Try again in a moment." };
    turnAway(refused);
  }, undefined);
  const busy = stagingWaits(jobs, scene);

  // The staging it started from, to tell what's changed since: as the page opened with it, or a newer one opened since.
  const [started, setStarted] = useState(saved);
  const [edits, edit] = useReducer(history<Staging>, saved.staging, historyOf<Staging>);
  const staging = edits.present;
  const unsaved = !sameValue(started.staging, staging);
  // Loading the page anew for the newer staging, which the person gave up what's here for.
  const [opening, setOpening] = useState(false);
  useLeaveWarning(unsaved && !opening, { saving: pending });
  useEffect(() => {
    if (!opening) return;
    window.location.reload();
    // Still here, the person may have stopped the load: everything's as it was then.
    const timer = setTimeout(() => setOpening(false), 1000);
    return () => clearTimeout(timer);
  }, [opening]);
  const differs = !sameValue(started.staging, saved.staging);
  // The take in use, when it isn't the one this page was loaded with: what the last check said.
  const [lastTold, setLastTold] = useState<{ page: Saved; take: number } | null>(null);
  const elsewhere = lastTold?.page === saved && lastTold.take !== saved.parts.take ? lastTold.take : null;
  const newer = differs || elsewhere !== null;
  function open(next: Saved) {
    setStarted(next);
    edit({ type: "reset", draft: next.staging });
  }
  const openNewer = () => (elsewhere === null ? open(saved) : setOpening(true));
  // Only as one arrives, so taking back the last change later doesn't put another staging in place.
  const [loaded, setLoaded] = useState(saved);
  if (saved !== loaded) {
    setLoaded(saved);
    if (differs && !unsaved) open(saved);
    // The same staging in another set, or with other pictures on its walls.
    else if (!differs && !sameValue(started.parts, saved.parts)) setStarted({ ...started, parts: saved.parts });
  }

  // The shot that's shown, once one is chosen; until then the first, as the page opened with it, whatever it's loaded with
  // since. One the script has no more, once it's written again while this is open, gives way to the script's first.
  const [chosen, choose] = useState<string | null>(null);
  const [openedAt] = useState(first);
  const shot =
    shots.find((each) => each.id === (chosen ?? openedAt) && staging.shots[each.id]) ??
    shots.find((each) => staging.shots[each.id]);
  const changed = (id: string) => !sameValue(started.staging.shots[id], staging.shots[id]);
  // In the address too, so the page opened again shows it; also after each load, which puts back the address the page was
  // opened at. With the history's state as it is, Next leaves the change alone: one it knows of while the page is being
  // loaded again has it open the whole page anew, without what isn't saved.
  useEffect(() => {
    if (chosen === null) return;
    window.history.replaceState(window.history.state, "", `?${new URLSearchParams({ shot: chosen })}`);
  }, [chosen, saved]);

  // The plan or the room, and where the room was last seen from: the same for every shot, and in a newer staging.
  const [round, setRound] = useState(false);
  const seenFrom = useRef<Viewpoint | null>(null);

  // What saving would do, asked once the changes have stopped for a moment, and one question at a time: the actions of a
  // page run one after another, so "Save" would wait for every one asked. Only the answer about what's here now is told,
  // and about the scene as the page has it: it's asked again once the page is loaded again (saved is then a new object),
  // since what's out of date already has changed, and after a save that was refused (state), which may say why.
  const [checked, setChecked] = useState<{ of: Staging; page: Saved; after: StagingSaved; found: StagingCheck | null } | null>(null);
  const [asking, setAsking] = useState(false);
  const known = checked?.of === staging && checked.page === saved && checked.after === state;
  const ask = useEffectEvent(async () => {
    setAsking(true);
    const answer = await checkSceneStaging(projectId, scene, staging).catch(() => null);
    const refused = answer ? "refusal" in answer && answer.refusal : await sessionRefusal(projectId);
    setAsking(false);
    if (refused) return turnAway(refused);
    const found = answer && "problems" in answer ? answer : null;
    setChecked({ of: staging, page: saved, after: state, found });
    if (typeof found?.take === "number") setLastTold({ page: saved, take: found.take });
  });
  useEffect(() => {
    if (!unsaved || known || asking || refusal !== null) return;
    const timer = setTimeout(() => void ask(), CHECK_AFTER);
    return () => clearTimeout(timer);
  }, [staging, saved, unsaved, known, asking, refusal]);
  const found = unsaved && known ? checked.found : null;
  // Nothing of one that doesn't fit, which says why instead, or while the session is refused.
  const saving = !unsaved || refusal !== null ? null : !known ? "Finding out what saving puts out of date…" : told(found);
  function told(check: StagingCheck | null): string | null {
    if (!check) return "What saving puts out of date couldn't be found out.";
    if (check.problems.length) return null;
    const outOfDate = outOfDateWith(check.out_of_date, steps, numbering);
    if (!outOfDate) return "Saving puts nothing more out of date.";
    const price = totalNote(runCost(costsByOutput(costs), check.out_of_date.map(outputKey)), costs.currency);
    return [outOfDateNotice("Saving can put out of date", outOfDate), price].filter(Boolean).join(" ");
  }

  // What the last save said is about what it sent.
  const [sent, setSent] = useState<Staging | null>(null);
  const refused = sent === staging && !pending && state && "error" in state ? state.error : undefined;
  function submit(event: FormEvent) {
    event.preventDefault();
    if (pending) return;
    setSent(staging);
    // Over the take in use as far as this page knows, which it says so of when that isn't the one it started from (newer).
    startTransition(() => dispatch({ staging, take: elsewhere ?? saved.parts.take }));
  }

  /** Takes the last change back, or makes it again, in the shot it's of. */
  function step(type: "undo" | "redo") {
    const next = type === "undo" ? edits.past.at(-1) : edits.future[0];
    if (!next) return;
    edit({ type });
    const of = shots.find((each) => !sameValue(next.shots[each.id], staging.shots[each.id]));
    if (of && of.id !== shot?.id) choose(of.id);
  }
  // From anywhere on the page but a field, which undoes its own typing.
  const shortcut = useEffectEvent((event: KeyboardEvent) => {
    const typing = (event.target as Element).closest?.("textarea, input:not([type=range]), select, dialog");
    if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "z" || typing) return;
    event.preventDefault();
    step(event.shiftKey ? "redo" : "undo");
  });
  useEffect(() => {
    const pressed = (event: KeyboardEvent) => shortcut(event);
    window.addEventListener("keydown", pressed);
    return () => window.removeEventListener("keydown", pressed);
  }, []);

  const back = `/projects/${encodeURIComponent(projectId)}/scenes/${scene}`;
  const room = started.parts.room.size;
  const own = shot && staging.shots[shot.id];
  const camera = own && settled(own.camera, room);
  const label = shot ? labels.shot(shot.id) : "";
  // Copies of the whole record, so what isn't shown here is saved as it came.
  const change = (part: Partial<ShotStaging>, gesture: string) => {
    if (!shot || !own) return;
    const next = { ...staging, shots: { ...staging.shots, [shot.id]: { ...own, ...part } } };
    edit({ type: "change", draft: next, gesture: `${shot.id}-${gesture}` });
  };
  const aim = (next: StagingCamera | null, gesture: string) => next && change({ camera: next }, gesture);
  const people = (shot && started.parts.shots[shot.id]) ?? [];
  const changedShots = shots.filter((each) => changed(each.id)).map((each) => labels.shot(each.id));

  return (
    <main className={styles.page}>
      <form
        onSubmit={submit}
        // Enter in a field, a slider too, would press "Save".
        onKeyDown={(event) => event.key === "Enter" && event.target instanceof HTMLInputElement && event.preventDefault()}
        noValidate
        autoComplete="off"
      >
        <header className={styles.header}>
          <LeaveLink href={back} className={styles.back}>
            ← <bdi>{projectTitle}</bdi>, {names.scene} {place}
          </LeaveLink>
          <p className={controls.eyebrow}>
            {capitalized(names.scene)} {String(place).padStart(2, "0")}
          </p>
          <h1>Move the cameras</h1>
          <p className={controls.hint}>
            Saving makes a new take of the staging; what the changed shots made goes out of date until it&apos;s made
            again.
          </p>
        </header>

        {shot && own && camera && (
          <div className={styles.columns}>
            <div className={styles.shots} role="group" aria-label="Shots">
              {shots.map((each) => (
                <button key={each.id} type="button" aria-pressed={each.id === shot.id} onClick={() => choose(each.id)}>
                  {labels.shot(each.id)}
                  {changed(each.id) && <span className={styles.changed} role="img" aria-label="changed" />}
                </button>
              ))}
            </div>
            <p className={styles.visual} dir="auto">
              {shot.visual}
            </p>
            <ShotView
              projectId={projectId}
              scene={scene}
              shot={shot.id}
              label={label}
              location={started.staging.location}
              parts={started.parts}
              camera={camera}
              aspect={aspect}
            />
            <section className={styles.set} aria-labelledby="room">
              <header>
                <h2 id="room">The room</h2>
                <div className={styles.ways} role="group" aria-label="How the room is shown">
                  <button type="button" aria-pressed={!round} onClick={() => setRound(false)}>
                    From above
                  </button>
                  <button type="button" aria-pressed={round} onClick={() => setRound(true)}>
                    Look round
                  </button>
                </div>
                <div className={styles.steps}>
                  <button type="button" disabled={!edits.past.length} onClick={() => step("undo")}>
                    <Icon name="undo" size={16} />
                    Undo
                  </button>
                  <button type="button" disabled={!edits.future.length} onClick={() => step("redo")}>
                    <Icon name="redo" size={16} />
                    Redo
                  </button>
                </div>
              </header>
              {round ? (
                <RoomView
                  projectId={projectId}
                  location={started.staging.location}
                  parts={started.parts}
                  people={people}
                  camera={camera}
                  aspect={aspect}
                  label={`The room from outside, with ${label}'s camera`}
                  instead="The room can't be drawn in 3D in this browser. From above has everything there is to move."
                  place={seenFrom}
                />
              ) : (
                <Plan
                  // Another shot's handles start afresh.
                  key={shot.id}
                  parts={started.parts}
                  people={people}
                  camera={camera}
                  aspect={aspect}
                  onChange={aim}
                />
              )}
              <p className={controls.hint}>
                {round ? (
                  <>
                    Drag it, or use the arrow keys, to turn it. Two fingers zoom, and so do + and −, and the wheel once
                    you&apos;ve pressed the room. To move the camera over the floor, go back to From above.
                  </>
                ) : (
                  <>
                    Drag the camera, or the ring, which is the point it looks at. The arrow keys move the one chosen,
                    farther with Shift.
                  </>
                )}
              </p>
            </section>
            <div className={styles.fields}>
              <Slider
                label="Camera height"
                value={camera.position[2]}
                range={[OFF_WALL, room[2] - OFF_WALL]}
                step={0.05}
                shown={(value) => `${value.toFixed(2)} m`}
                onChange={(value, gesture) => aim(heightSet(camera, "position", value), gesture)}
              />
              <Slider
                label="Height it looks at"
                value={camera.look_at[2]}
                range={[0, room[2]]}
                step={0.05}
                shown={(value) => `${value.toFixed(2)} m`}
                onChange={(value, gesture) => aim(heightSet(camera, "look_at", value), gesture)}
              />
              <Slider
                label="Angle of view"
                value={camera.vertical_fov}
                range={[limits.min_fov, limits.max_fov]}
                step={1}
                shown={(value) => `${Math.round(value)}°`}
                onChange={(value, gesture) => aim({ ...camera, vertical_fov: value }, gesture)}
              />
              <Doing key={shot.id} label={label} people={people} doing={own.doing} onChange={(doing, gesture) => change({ doing }, gesture)} />
            </div>
          </div>
        )}

        <ActionBar
          notice={
            (refusal !== null || (newer && !pending) || saving !== null) && (
              <>
                {refusal !== null && <RefusedSession refusal={refusal} className={styles.refused} />}
                {/* Not while saving: the newer staging may be the one just saved. */}
                {newer && !pending && (
                  <div className={styles.newer}>
                    <p role="status">
                      The {names.scene}&apos;s staging has changed since this was opened: take {elsewhere ?? saved.parts.take}{" "}
                      is in use. Saving puts yours in use instead; the other stays among its takes.
                    </p>
                    <ConfirmDialog
                      trigger={(ask) => (
                        <button
                          type="button"
                          className={controls.secondary}
                          disabled={opening}
                          onClick={() => (unsaved ? ask() : openNewer())}
                        >
                          Open the new staging
                        </button>
                      )}
                      title="Open the new staging?"
                      confirm="Open it"
                      cancel="Keep editing"
                      onConfirm={openNewer}
                    >
                      Your changes aren&apos;t saved: opening it loses what&apos;s changed here.
                    </ConfirmDialog>
                  </div>
                )}
                {saving !== null && (
                  <p role="status" data-testid="saving-does">
                    {saving}
                  </p>
                )}
              </>
            )
          }
          error={found?.problems.length ? `${found.problems.join("; ")}.` : refused}
          summary={
            (changedShots.length ? `${changedShots.join(", ")} changed` : "Nothing changed yet") +
            (busy ? " · wait until what's being written is done to save" : "")
          }
        >
          <LeaveLink href={back} className={controls.secondary}>
            Cancel
          </LeaveLink>
          <button type="submit" className={controls.primary} disabled={pending || opening || busy || !unsaved || refusal !== null}>
            <Icon name="video" size={16} />
            {pending ? "Saving…" : "Save"}
          </button>
        </ActionBar>
      </form>
    </main>
  );
}

/** A value set by a slider, said beside its name (shown). onChange's gesture is one movement of it, or a run of keys. */
function Slider({
  label,
  value,
  range: [min, max],
  step,
  shown,
  onChange,
}: {
  label: string;
  value: number;
  range: [number, number];
  step: number;
  shown: (value: number) => string;
  onChange: (value: number, gesture: string) => void;
}) {
  const taken = useRef(0);
  return (
    <label className={styles.slider}>
      <span>
        {/* Read out as the slider's value, so it isn't part of its name. */}
        {label} <span aria-hidden="true">{shown(value)}</span>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        aria-valuetext={shown(value)}
        onPointerDown={(event) => (taken.current = event.timeStamp)}
        onFocus={(event) => (taken.current = event.timeStamp)}
        onChange={(event) => onChange(Number(event.target.value), `${label}-${taken.current}`)}
      />
    </label>
  );
}

/** What each of a shot's characters is doing, in the words its image is drawn by; nothing for a shot without any. */
function Doing({
  label,
  people,
  doing,
  onChange,
}: {
  label: string;
  people: StagingParts["shots"][string];
  doing: ShotStaging["doing"];
  onChange: (doing: ShotStaging["doing"], gesture: string) => void;
}) {
  const typed = useRef(0);
  const characters = people.flatMap(({ character, name, colour }) => (character === null ? [] : [{ character, name, colour }]));
  if (!characters.length) return null;
  return (
    <fieldset className={`${styles.doing} ${controls.fields}`}>
      <legend>What they do in {label}</legend>
      <p className={controls.hint}>
        The image model is told these words with the picture. They can say which side of it someone looks towards, which
        a camera moved to their other side turns round.
      </p>
      {characters.map(({ character, name, colour }) => (
        <label key={character}>
          <span>
            <span className={styles.colour} style={{ background: colour }} /> <bdi>{name}</bdi>
          </span>
          <textarea
            dir="auto"
            rows={2}
            value={doing[character] ?? ""}
            onFocus={(event) => (typed.current = event.timeStamp)}
            onChange={({ target }) => {
              // Without words it's as if nothing was ever said of them.
              const rest = Object.fromEntries(Object.entries(doing).filter(([each]) => each !== character));
              onChange(target.value ? { ...rest, [character]: target.value } : rest, `doing-${character}-${typed.current}`);
            }}
          />
        </label>
      ))}
    </fieldset>
  );
}
