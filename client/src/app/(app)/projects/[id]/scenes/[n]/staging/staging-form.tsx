"use client";

import { unstable_rethrow } from "next/navigation";
import {
  startTransition,
  useActionState,
  useEffect,
  useEffectEvent,
  useId,
  useMemo,
  useReducer,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";

import { ActionBar } from "@/components/action-bar";
import { ConfirmDialog } from "@/components/confirm-dialog";
import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { LeaveLink } from "@/components/leave-link";
import { useLeaveWarning } from "@/components/leave-warning";
import { useNames } from "@/components/names";
import { useNumbering, useSceneLabels } from "@/components/numbering";
import type {
  Job,
  PlacedCharacter,
  Placement,
  ProjectRules,
  SceneCosts,
  ShotStaging,
  Spot,
  Staging,
  StagingCamera,
  StagingCheck,
  StagingParts,
  StepInfo,
} from "@/lib/api";
import { costsByOutput, runCost, totalNote } from "@/lib/costs";
import type { Refusal } from "@/lib/live-jobs";
import { scenePlace } from "@/lib/numbering";
import { sameValue } from "@/lib/same-value";
import { outOfDateNotice, outOfDateWith, outputKey, stagingWaits } from "@/lib/scene-board";
import type { Viewpoint } from "@/lib/stage-room";
import {
  camerasOn,
  peopleIn,
  personKey,
  personMoved,
  personPosed,
  personTurned,
  placedIn,
  shotAs,
  sittingHeights,
  togetherWith,
  withMove,
  type StagedShot,
} from "@/lib/staged-people";
import {
  extraAdded,
  extraKey,
  extraRemoved,
  extraSet,
  keysOf,
  propAdded,
  propKey,
  propMoved,
  propRaised,
  propRemoved,
  propSet,
  propSized,
  propsIn,
  propsLeft,
  propTurned,
  whichOf,
} from "@/lib/staged-things";
import { heightSet, OFF_WALL, settled, type Thing } from "@/lib/staging";
import { history, historyOf } from "@/lib/timeline";
import { capitalized } from "@/lib/workflow";

import { RefusedSession } from "../../../refused-session";
import { RoomView } from "../../../room-view";
import { sessionRefusal, useLiveJobs } from "../../../use-live-jobs";
import { checkSceneStaging, type StagingSaved } from "./actions";
import { PersonFields } from "./person-fields";
import { Picker, type New } from "./picker";
import { CAMERA, Plan } from "./plan";
import { ShotView } from "./shot-view";
import { Slider } from "./slider";
import styles from "./staging.module.css";
import { ExtraFields, PropFields } from "./thing-fields";

/** How long after the last change what saving would do is asked, in milliseconds. */
const CHECK_AFTER = 400;

/**
 * What someone's moves in a shot go for (see withMove): alone, this shot only; along, the cameras on them too. from: the
 * staging before the first of those moves; to: as the last one left it.
 */
type Moving = { shot: string; character: string; alone: boolean; along: boolean; from: Staging; to: Staging };

/** A staging, and what there is to draw of it. */
type Saved = { staging: Staging; parts: StagingParts };

/**
 * A staged scene's people, props and cameras, a shot at a time: what the shot's camera sees, as it's changed; a plan of
 * the set, where what's chosen is dragged, the camera, someone in the shot or a prop, or in its place the room itself,
 * which is only looked round; what else there is to set of what's chosen: the camera's heights and how much it sees,
 * whether the person stands or sits, and in which shots they're moved, or a prop's size and colour; and what each of
 * the shot's characters is doing, what its extras are, and what's added at the end, in the words the image model is
 * told. Extras and props are the scene's, so they can be added and taken out too, for every shot. Saving makes a new
 * take of the staging, and says first what that puts out of date. shots: those with a camera, in the script's order,
 * with what the script says each shows, and who; first: the one shown first. saved: the staging in use, which a job, or
 * another tab, can put another in place of while this is open: an untouched form goes on from that one, and one with
 * changes says so and offers it (as ScriptForm does with a script). Where no job tells of it, asking what saving does
 * finds it out, and a save before that is refused, so nothing is saved over a staging that wasn't told of; it's loaded
 * only once the person opens it, since the page may then have other shots, or lead back to the scene. limits: how much
 * a camera can see, and how much a staging holds. mustMatch: the props, by ID, that must look as their picture. jobs:
 * the project's unfinished ones: saving waits while one makes this staging or a script.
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
  mustMatch,
  costs,
  jobs,
  action,
}: {
  projectId: string;
  projectTitle: string;
  scene: number;
  aspect: number;
  shots: (StagedShot & { visual: string })[];
  first: string;
  saved: Saved;
  steps: StepInfo[];
  limits: ProjectRules["staging"];
  mustMatch: string[];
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
  const busy = stagingWaits(jobs, scene, saved.staging.location);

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
  const replaced = !sameValue(started.staging, saved.staging);
  // The take in use, when it isn't the one this page was loaded with: what the last check said.
  const [lastTold, setLastTold] = useState<{ page: Saved; take: number } | null>(null);
  const otherTake = lastTold?.page === saved && lastTold.take !== saved.parts.take ? lastTold.take : null;
  const newer = replaced || otherTake !== null;
  function open(next: Saved) {
    setStarted(next);
    edit({ type: "reset", draft: next.staging });
  }
  const openNewer = () => (otherTake === null ? open(saved) : setOpening(true));
  // Only as one arrives, so taking back the last change later doesn't put another staging in place.
  const [loaded, setLoaded] = useState(saved);
  if (saved !== loaded) {
    setLoaded(saved);
    if (replaced && !unsaved) open(saved);
    // The same staging in another set, or with other pictures on its walls.
    else if (!replaced && !sameValue(started.parts, saved.parts)) setStarted({ ...started, parts: saved.parts });
  }

  // The shot that's shown, once one is chosen; until then the first, as the page opened with it, whatever it's loaded with
  // since. One the script has no more, once it's written again while this is open, gives way to the script's first.
  const [chosen, choose] = useState<string | null>(null);
  const [openedAt] = useState(first);
  const shot =
    shots.find((each) => each.id === (chosen ?? openedAt) && staging.shots[each.id]) ??
    shots.find((each) => staging.shots[each.id]);
  // Someone moved in the cast is moved in every shot that goes by it.
  const differs = (one: Staging, other: Staging) => (each: StagedShot) =>
    !!one.shots[each.id] && !!other.shots[each.id] && !sameValue(shotAs(one, each), shotAs(other, each));
  const changed = shots.filter(differs(started.staging, staging)).map(({ id }) => id);
  // In the address too, so the page opened again shows it; also after each load, which puts back the address the page was
  // opened at. With the history's state as it is, Next leaves the change alone: one it knows of while the page is being
  // loaded again has it open the whole page anew, without what isn't saved.
  useEffect(() => {
    if (chosen === null) return;
    window.history.replaceState(window.history.state, "", `?${new URLSearchParams({ shot: chosen })}`);
  }, [chosen, saved]);

  // What's moved, by its key: the camera, or someone or something, for as long as it's in the shot that's shown.
  const [taken, setTaken] = useState(CAMERA);
  const [moving, setMoving] = useState<Moving | null>(null);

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
    startTransition(() => dispatch({ staging, take: otherTake ?? saved.parts.take }));
  }

  const cameraButton = useRef<HTMLButtonElement>(null);
  /** Takes the last change back, or makes it again, and goes to a shot it changed, if the one that's shown isn't one. */
  function step(type: "undo" | "redo") {
    const next = type === "undo" ? edits.past.at(-1) : edits.future[0];
    if (!next) return;
    edit({ type });
    // With one more or one fewer of them, what's chosen by its place could be another.
    if (next.extras.length !== staging.extras.length || next.props.length !== staging.props.length) {
      setTaken(CAMERA);
      // What had the focus can go with it.
      requestAnimationFrame(() => {
        if (document.activeElement === document.body) cameraButton.current?.focus({ preventScroll: true });
      });
    }
    const of = shots.filter(differs(next, staging));
    if (of.length && !of.some((each) => each.id === shot?.id)) choose(of[0].id);
  }
  // From anywhere on the page but a field, which undoes its own typing.
  const shortcut = useEffectEvent((event: KeyboardEvent) => {
    const typing = (event.target as Element).closest?.(
      "textarea, input:not([type=range], [type=color], [type=radio], [type=checkbox]), dialog",
    );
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

  // Everyone in the shot and the placed props, where the staging has them now: all of it can be moved.
  const { cast, extras } = staging;
  const moved = own?.moved;
  const people = usePeople(cast, extras, moved, started.parts, shot?.id);
  const props = useMemo(() => propsIn(staging.props, started.parts), [staging.props, started.parts]);
  const keys = keysOf(people);
  const things: Thing[] = [
    ...people.map(({ name, colour, position, facing }, index) => ({
      ...{ key: keys[index], name, at: position, turn: facing, colour, size: null },
    })),
    ...props.map(({ name, colour, center: [x, y], turn, size: [width, depth] }, index): Thing => ({
      ...{ key: propKey(index), name, at: [x, y], turn, colour, size: [width, depth] },
    })),
  ];
  const thing = things.find(({ key }) => key === taken);
  const held = thing ? taken : CAMERA;
  const which = whichOf(held);
  const extra = which?.of === "extra" ? extras[which.index] : null;
  const prop = which?.of === "prop" ? staging.props[which.index] : null;
  const character = people[keys.indexOf(held)]?.character ?? null;

  // What someone's moves in this shot go for: as was chosen for them, and worked out from the staging as it was before
  // the first of them, for as long as nothing else has been changed since or taken back. So the choices, which are made
  // before a move or after it, are about all that has been done to them, and no camera or shot is taken in on the way.
  const mine = moving && moving.shot === shot?.id && moving.character === character ? moving : null;
  const [alone, along] = [mine?.alone ?? false, mine?.along ?? true];
  const before = mine && mine.to === staging ? mine.from : staging;
  const together = shot && character !== null ? togetherWith(before, shots, shot.id, character) : [];
  const looking = shot && character !== null ? camerasOn(before, shots, alone ? [shot.id] : together, character, room) : [];

  /** Places whoever has this key anew, as to makes of where they were when the gesture began. */
  function placeAnew(key: string, gesture: string, to: (from: Placement) => Placement) {
    // Whoever is pressed is chosen as they're dragged.
    const who = people.find((each) => each.character !== null && personKey(each.character) === key)?.character;
    if (!shot || !who) return;
    const named = `${shot.id}-${key}-${gesture}`;
    const began = edits.gesture === named ? edits.past.at(-1)! : staging;
    putAt(who, to(placedIn(began, shot.id, who)!), alone, along, named);
  }
  /** Changes an extra or a prop, which are in every shot, as to makes the staging of the one before the gesture began. */
  function rework(key: string, gesture: string, to: (before: Staging) => Staging) {
    const named = `${key}-${gesture}`;
    const before = edits.gesture === named ? edits.past.at(-1)! : staging;
    const draft = to(before);
    edit({ type: "change", draft: sameValue(draft, before) ? before : draft, gesture: named });
  }
  /** Moves whatever has this key to a spot on the floor. */
  function moveTo(key: string, to: Spot, gesture: string) {
    const by = ([x, y]: readonly number[]): [number, number] => [to[0] - x, to[1] - y];
    const person = (from: Placement) => personMoved(from, by(from.position), started.parts);
    const which = whichOf(key);
    if (!which) return placeAnew(key, gesture, person);
    const { of, index } = which;
    rework(key, gesture, (before) =>
      of === "extra"
        ? extraSet(before, index, person)
        : propMoved(before, index, by(before.props[index].center), started.parts),
    );
  }
  function turnTo(key: string, degrees: number, gesture: string) {
    const person = (from: Placement) => personTurned(from, degrees);
    const which = whichOf(key);
    if (!which) return placeAnew(key, gesture, person);
    const { of, index } = which;
    rework(key, gesture, (before) =>
      of === "extra" ? extraSet(before, index, person) : propSet(before, index, (from) => propTurned(from, degrees)),
    );
  }
  /** Puts someone in the background, or one of the bible's props, in the scene, and chooses it. */
  function add({ prop }: New) {
    const draft = prop === null ? extraAdded(staging, started.parts) : propAdded(staging, prop, started.parts);
    edit({ type: "change", draft });
    // One that comes back does so at its own place in the list.
    setTaken(prop === null ? extraKey(extras.length) : propKey(draft.props.findIndex((each) => !staging.props.includes(each))));
  }
  /** Takes one of them out. The button that was pressed goes with it, and the camera's gets the focus. */
  function remove({ of, index }: NonNullable<typeof which>) {
    edit({ type: "change", draft: (of === "extra" ? extraRemoved : propRemoved)(staging, index) });
    setTaken(CAMERA);
    cameraButton.current?.focus({ preventScroll: true });
  }

  /** Has someone at to in this shot, and in those the choices take in, as the moves since they were chosen come to. */
  function putAt(who: string, to: Placement, only: boolean, cameras: boolean, gesture: string | undefined) {
    if (!shot) return;
    const same = mine?.character === who;
    const from = same ? before : staging;
    const into = only ? [shot.id] : togetherWith(from, shots, shot.id, who);
    const on = cameras ? camerasOn(from, shots, into, who, room) : [];
    const draft = withMove(from, shots, { shot: shot.id, character: who, to, alone: only, cameras: on }, started.parts);
    edit({ type: "change", draft, gesture });
    setMoving({ shot: shot.id, character: who, alone: only, along: cameras, from, to: draft });
  }
  /** Chooses what someone's moves go for, those already made too. */
  function rescope(only: boolean, cameras: boolean) {
    if (!shot || character === null) return;
    if (before !== staging) putAt(character, placedIn(staging, shot.id, character)!, only, cameras, edits.gesture ?? undefined);
    else setMoving({ shot: shot.id, character, alone: only, along: cameras, from: staging, to: staging });
  }
  /** Puts someone where the cast has them, in this shot alone, with its camera if that's on them and goes along. */
  function putBack(character: string, to: Placement, at: number) {
    if (!shot) return;
    const cameras = along ? looking.filter((id) => id === shot.id) : [];
    const draft = withMove(staging, shots, { shot: shot.id, character, to, alone: true, cameras }, started.parts);
    edit({ type: "change", draft, gesture: `${shot.id}-${personKey(character)}-back-${at}` });
    setMoving(null);
  }

  const heights = useMemo(() => sittingHeights(started.parts), [started.parts]);
  const start = cast.find((each) => each.character === character);
  const elsewhere = !!moved?.some((each) => each.character === character && !sameValue(each, start));

  return (
    <main className={styles.page}>
      <form
        onSubmit={submit}
        // Enter in a field, a slider too, would press "Save".
        onKeyDown={(event) => event.key === "Enter" && event.target instanceof HTMLInputElement && event.preventDefault()}
        noValidate
        autoComplete="off"
      >
        <div className={styles.columns}>
          <header className={styles.header}>
            <LeaveLink href={back} className={styles.back}>
              ← <bdi>{projectTitle}</bdi>, {names.scene} {place}
            </LeaveLink>
            <p className={controls.eyebrow}>
              {capitalized(names.scene)} {String(place).padStart(2, "0")}
            </p>
            <h1>Move people and cameras</h1>
            <p className={controls.hint}>
              Saving makes a new take of the staging. What the changed shots made is then out of date.
            </p>
          </header>
          {shot && own && camera && (
            <>
              <div className={styles.shots} role="group" aria-label="Shots">
                {shots.map((each) => (
                  <button key={each.id} type="button" aria-pressed={each.id === shot.id} onClick={() => choose(each.id)}>
                    {labels.shot(each.id)}
                    {changed.includes(each.id) && <span className={styles.changed} role="img" aria-label="changed" />}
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
                people={people}
                props={props}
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
                <Picker
                  things={things}
                  chosen={held}
                  onChoose={setTaken}
                  camera={cameraButton}
                  left={propsLeft(staging.props, started.parts)}
                  full={{ extras: extras.length >= limits.max_placed, props: props.length >= limits.max_placed }}
                  most={limits.max_placed}
                  onAdd={add}
                />
                {round ? (
                  <RoomView
                    projectId={projectId}
                    location={started.staging.location}
                    parts={started.parts}
                    people={people}
                    props={props}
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
                    props={props}
                    camera={camera}
                    aspect={aspect}
                    things={things}
                    chosen={held}
                    onChoose={setTaken}
                    onCamera={aim}
                    onMove={moveTo}
                    onTurn={turnTo}
                  />
                )}
                <p className={controls.hint}>
                  {round ? (
                    <>
                      Drag it, or use the arrow keys, to turn it. Two fingers zoom, and so do + and −, and the
                      wheel once you&apos;ve pressed the room. To move anything over the floor, go back to From above.
                    </>
                  ) : thing ? (
                    <>
                      Drag <bdi>{thing.name}</bdi> to move {prop ? "it" : "them"}, or the arrow to turn {prop ? "it" : "them"}.
                      The arrow keys do both, farther with Shift.
                    </>
                  ) : (
                    <>
                      Drag the camera, or the ring, which is the point it looks at. The arrow keys move the one chosen,
                      farther with Shift.{things.length > 0 && " Press someone, or a prop, to move it."}
                    </>
                  )}
                </p>
              </section>
              <div className={styles.fields}>
                {thing && character !== null ? (
                  <PersonFields
                    name={thing.name}
                    colour={thing.colour}
                    placed={placedIn(staging, shot.id, character)!}
                    heights={heights}
                    shot={label}
                    together={together.length > 1 ? labels.shots(together) : null}
                    only={alone}
                    onOnly={(only) => rescope(only, along)}
                    cameras={looking.length > 0 ? labels.shots(looking) : null}
                    along={along}
                    onAlong={(cameras) => rescope(alone, cameras)}
                    onPose={(pose, at) => placeAnew(held, `pose-${at}`, (from) => personPosed(from, pose, started.parts))}
                    onHeight={(seat_height, at) => placeAnew(held, `seat-${at}`, (from) => ({ ...from, seat_height }))}
                    onBack={start && elsewhere ? (at) => putBack(character, start, at) : null}
                  />
                ) : thing && which && extra ? (
                  <ExtraFields
                    name={thing.name}
                    colour={thing.colour}
                    placed={extra}
                    heights={heights}
                    onPose={(pose, at) =>
                      rework(held, `pose-${at}`, (before) =>
                        extraSet(before, which.index, (from) => personPosed(from, pose, started.parts)),
                      )
                    }
                    onHeight={(seat_height, at) =>
                      rework(held, `seat-${at}`, (before) => extraSet(before, which.index, (from) => ({ ...from, seat_height })))
                    }
                    onRemove={() => remove(which)}
                  />
                ) : thing && which && prop ? (
                  <PropFields
                    // Another prop's fields don't show what was typed in this one's.
                    key={held}
                    name={thing.name}
                    prop={prop}
                    room={room}
                    mustMatch={mustMatch.includes(prop.prop)}
                    onSize={(size, gesture) =>
                      rework(held, gesture, (before) => propSet(before, which.index, (from) => propSized(from, size, room)))
                    }
                    onRaise={(height, gesture) =>
                      rework(held, gesture, (before) => propSet(before, which.index, (from) => propRaised(from, height, room)))
                    }
                    onColour={(colour, gesture) =>
                      rework(held, gesture, (before) => propSet(before, which.index, (from) => ({ ...from, colour })))
                    }
                    onRemove={() => remove(which)}
                  />
                ) : (
                  <>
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
                  </>
                )}
                <Doing key={shot.id} label={label} people={people} doing={own.doing} onChange={(doing, gesture) => change({ doing }, gesture)} />
                {extras.length > 0 && (
                  <Words
                    key={`extras-${shot.id}`}
                    label={`What the extras do in ${label}`}
                    value={own.extras}
                    most={limits.max_text}
                    onChange={(words, typed) => change({ extras: words }, `extras-${typed}`)}
                  >
                    Who they are and what they&apos;re doing. Left empty, they&apos;re ordinary people who would be there.
                    Drawing them is one more image call for each shot.
                  </Words>
                )}
                <Words
                  key={`add-${shot.id}`}
                  label={`What's added at the end in ${label}`}
                  value={own.add}
                  most={limits.max_text}
                  onChange={(words, typed) => change({ add: words }, `add-${typed}`)}
                >
                  Leave it empty unless something is missing from the picture: a finishing pass with nothing to add does
                  harm. It&apos;s one more image call.
                </Words>
              </div>
            </>
          )}
        </div>

        <ActionBar
          notice={
            (refusal !== null || (newer && !pending) || saving !== null) && (
              <>
                {refusal !== null && <RefusedSession refusal={refusal} className={styles.refused} />}
                {/* Not while saving: the newer staging may be the one just saved. */}
                {newer && !pending && (
                  <div className={styles.newer}>
                    <p role="status">
                      The {names.scene}&apos;s staging has changed since this was opened: take {otherTake ?? saved.parts.take}{" "}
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
            (changed.length ? `${labels.shots(changed)} changed` : "Nothing changed yet") +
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

/** Who's in a shot (see peopleIn): the same list until one of them changes, so the pictures aren't drawn again for less. */
function usePeople(
  cast: PlacedCharacter[],
  extras: Staging["extras"],
  moved: PlacedCharacter[] | undefined,
  parts: StagingParts,
  shot: string | undefined,
) {
  return useMemo(
    () => (shot && moved ? peopleIn({ cast, extras }, moved, parts, shot) : []),
    [cast, extras, moved, parts, shot],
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
        a camera moved to their other side turns round, or that someone sits: where they and the plan differ, the words win.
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

/** What a shot says in words of its own, told to the image model, and what it's for (children). */
function Words({
  label,
  value,
  most,
  onChange,
  children,
}: {
  label: string;
  value: string;
  most: number;
  // typed: when the field was gone to, whose typing undoes as one.
  onChange: (words: string, typed: number) => void;
  children: ReactNode;
}) {
  const field = useId();
  const typed = useRef(0);
  return (
    <div className={`${styles.words} ${controls.fields}`}>
      <label htmlFor={field}>{label}</label>
      <p id={`${field}-hint`} className={controls.hint}>
        {children}
      </p>
      <textarea
        id={field}
        dir="auto"
        rows={2}
        maxLength={most}
        value={value}
        aria-describedby={`${field}-hint`}
        onFocus={(event) => (typed.current = event.timeStamp)}
        onChange={(event) => onChange(event.target.value, typed.current)}
      />
    </div>
  );
}
