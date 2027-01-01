"use client";

import { useMemo, useRef, useState } from "react";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { LeaveLink } from "@/components/leave-link";
import { useNames } from "@/components/names";
import type { FormSaveState } from "@/lib/action-errors";
import type { Job, LocationParts, LocationSet, Numbering, Point, ProjectRules, SetCheck, Spot, StepInfo } from "@/lib/api";
import { totalNote } from "@/lib/costs";
import { scenePlace } from "@/lib/numbering";
import { sameValue } from "@/lib/same-value";
import { outOfDateNotice, outOfDateWith, setWaits } from "@/lib/scene-board";
import {
  doneWith,
  goesWith,
  namesOf,
  outlineOf,
  partsOf,
  roomOf,
  roomPartOf,
  roomSized,
  setWith,
  shapeAdded,
  shapesAt,
  shapesCopied,
  shapesRemoved,
  signChanged,
  signMoved,
  signOutline,
  signRemoved,
  supportUnder,
  touches,
  wallOf,
  type Change,
  type Group,
} from "@/lib/set";
import { byFives } from "@/lib/staged-people";
import type { Viewpoint } from "@/lib/stage-room";
import type { Thing } from "@/lib/staging";

import hand from "../../../hand-edits.module.css";
import { Plan } from "../../../plan";
import { RoomView } from "../../../room-view";
import { SaveBar, UndoSteps } from "../../../save-bar";
import { focusIfLost, useHandEdits, useUndoKeys, type Sent } from "../../../use-hand-edits";
import { checkLocationSet, locationSetThere } from "./actions";
import { RoomFields } from "./room-fields";
import styles from "./set.module.css";
import { SignFields } from "./sign-fields";
import { ThingFields } from "./thing-fields";

/** A set, and what there is to draw of it. */
type Saved = { set: LocationSet; parts: LocationParts };

/**
 * What has been done to one thing (lead) since nothing else was changed: from the set before the first of it, to what
 * the last left. earlier: what had been done before the last gesture. ticked: what the person chose to go along or not,
 * by place in the list, where that isn't what it would do by itself.
 */
type Doing = {
  // The set that the page is about, as what's chosen has it.
  of: LocationSet;
  lead: number;
  ticked: Record<number, boolean>;
  from: LocationSet;
  to: LocationSet;
  done: Change[];
  earlier: Change[];
};

/** The key of something among what can be moved on the plan, by its place in the set: its shapes, and then its signs. */
const keyOf = (index: number) => `thing/${index}`;
const indexOf = (key: string) => Number(key.split("/")[1]);

/** What could go along with a shape, by place in the list: what does by itself (own), and what only touches it. */
const around = (set: LocationSet, lead: number) => ({
  own: goesWith(set.shapes, lead, roomOf(set)),
  near: touches(set.shapes, lead, roomOf(set)),
});

/** A shape and what goes along with it, as the person chose (ticked) among what there is around it. */
function groupOf(lead: number, { own, near }: ReturnType<typeof around>, ticked: Doing["ticked"]): Group {
  return { lead, with: [...own.filter((each) => ticked[each] ?? true), ...near.filter((each) => ticked[each] ?? false)] };
}

/**
 * A location's set, changed by hand: a plan of its floor, where what's chosen is dragged and turned, or moved with the
 * keyboard, or in its place the room itself, turned to look round it, where things are chosen; and beside it what else
 * there is to set of it: its name, its exact place and measures, how high it stands, its color, and what's moved with it.
 * Pieces can be copied, added and taken out, and a sign moved along its wall. With nothing chosen, it's the room that's
 * set: its size, its colors and the words for what the place looks like. Saving makes a new take of the set, which every
 * scene staged there uses, and says first what that puts out of date in each, at what price.
 * saved: the set in use, which another can take the place of while this is open (see useHandEdits). limits: how much a
 * set can hold, and what a new piece is. jobs: the project's unfinished ones: saving waits while one makes this set, or
 * an image of the location, or a script. takes: where the set's takes are, which saving leads to.
 */
export function SetForm({
  projectId,
  projectTitle,
  location,
  saved,
  steps,
  limits,
  numbering,
  jobs,
  takes,
  action,
}: {
  projectId: string;
  projectTitle: string;
  location: { id: string; name: string };
  saved: Saved;
  steps: StepInfo[];
  limits: ProjectRules["staging"];
  numbering: Numbering;
  jobs: Job[];
  takes: string;
  action: (state: FormSaveState, sent: Sent<LocationSet>) => Promise<FormSaveState>;
}) {
  const sceneNames = useNames();
  const edits = useHandEdits({
    ...{ projectId, saved, jobs, action, recordOf: ({ set }: Saved) => set },
    check: (set: LocationSet) => checkLocationSet(projectId, location.id, set),
    there: () => locationSetThere(projectId, location.id),
  });
  const { record: set, started } = edits;
  const { shapes } = set;
  // What's in it is told by its place: the shapes, as the set lists them, and then the signs.
  const names = useMemo(() => [...namesOf(shapes), ...set.signs.map(({ name }) => name)], [shapes, set.signs]);
  const parts = useMemo(
    () => ({ ...started.parts, room: roomPartOf(set), parts: partsOf(set, started.parts, limits.sign_brightness) }),
    [set, started.parts, limits.sign_brightness],
  );
  // The plan, or the room itself, and where that was last seen from.
  const [round, setRound] = useState(false);
  const seenFrom = useRef<Viewpoint | null>(null);

  // What's chosen, by its place in the list, for as long as the page is about the set it was chosen in. fresh: it's new,
  // so it opens on its name.
  const [chosen, setChosen] = useState<{ lead: number; of: LocationSet; fresh: boolean } | null>(null);
  const lead = chosen && chosen.of === started.set && chosen.lead < names.length ? chosen.lead : null;
  const sign = lead === null ? undefined : set.signs[lead - shapes.length];
  const choose = (next: number | null, fresh = false) =>
    setChosen(next === null ? null : { lead: next, of: started.set, fresh });
  const list = useRef<HTMLSelectElement>(null);

  // What goes along with it is worked out from the set as it was before the first thing done to it, for as long as nothing
  // else has been changed since or taken back. So the choices, which can be made before a move or after it, are about all
  // that has been done to it, and nothing it came by on the way is taken in.
  const [doing, setDoing] = useState<Doing | null>(null);
  const here = doing?.of === started.set ? doing : null;
  const mine = here?.lead === lead ? here : null;
  const before = mine?.to === set ? mine.from : set;
  const ticked = mine?.ticked ?? {};
  const shape = lead === null || sign ? null : lead;
  const beside = useMemo(() => (shape === null ? { own: [], near: [] } : around(before, shape)), [before, shape]);
  const group = shape === null ? null : groupOf(shape, beside, ticked);

  // Which piece each change was about, to choose it again as the change is taken back, or made again: null for one that
  // isn't there then.
  const about = useRef(new WeakMap<LocationSet, { undone: number | null; redone: number | null }>());

  // What was being done as each set was left, which goes back with Undo: the same move again then ends where it did.
  const left = useRef(new WeakMap<LocationSet, Doing>());
  function goOn(next: Doing) {
    left.current.set(next.to, next);
    setDoing(next);
  }

  /** Does something to a piece, and to what goes along with it. gesture: what its changes undo as one. */
  function change(index: number, next: Change, gesture: string) {
    const named = `${index}-${gesture}`;
    // Whatever is pressed is chosen as it's dragged.
    const own = here?.lead === index ? here : null;
    const going = own?.to === set ? own : null;
    const from = going?.from ?? set;
    const earlier = !going ? [] : edits.gesture === named ? going.earlier : going.done;
    const done = doneWith(earlier, next);
    const chosen = own?.ticked ?? {};
    const to = put(setWith(from, groupOf(index, index === lead ? beside : around(from, index), chosen), done), named, index);
    goOn({ ...{ of: started.set, lead: index, ticked: chosen, from, done, earlier }, to });
  }
  /** Puts a changed set in place, in which something (lead) is another way, or the room itself (null), and returns it. */
  function put(draft: LocationSet, gesture: string | undefined, lead: number | null): LocationSet {
    // Back where the gesture began, it's the set there was, so there's nothing to save.
    const base = gesture === undefined ? set : edits.before(gesture);
    // Another object than any before, which what it's about is known by.
    const to = sameValue(draft, base) ? base : { ...draft };
    edits.change(to, gesture);
    if (to !== base) about.current.set(to, { undone: lead, redone: lead });
    return to;
  }
  // The set that one whose room was made another size was worked out from, as it was before the first of those changes, with
  // the room's colours and words as they are now: so narrower, and wider again, leaves everything where it was, after Undo
  // too. Once a piece or a sign is changed, what a smaller room pushed in doesn't go back.
  const sizedFrom = useRef(new WeakMap<LocationSet, LocationSet>());
  /** Changes a sign, or the room itself (null), in the set as it was before the gesture. */
  function alter(lead: number | null, gesture: string, to: (from: LocationSet) => LocationSet) {
    const named = `${lead ?? "room"}-${gesture}`;
    const base = edits.before(named);
    const next = put(to(base), named, lead);
    // The room's colours and words change nothing of where things were before it was made another size.
    const from = sizedFrom.current.get(base);
    if (lead === null && from && next !== base) sizedFrom.current.set(next, to(from));
  }
  /** Has something at another spot over the floor: a sign only as far along its wall. high: of a sign, its middle's height. */
  function move(index: number, at: Spot, gesture: string, high?: number) {
    const hung = set.signs[index - shapes.length];
    if (!hung) return change(index, { at }, gesture);
    const along = at[wallOf(hung).along];
    alter(index, gesture, (from) => signMoved(from, index - shapes.length, along, high ?? hung.at[2]));
  }
  function size(room: Point, gesture: string) {
    const from = sizedFrom.current.get(set) ?? set;
    const to = put(roomSized(from, room, limits.max_length), `room-${gesture}`, null);
    if (to !== from) sizedFrom.current.set(to, from);
  }
  /** A piece of this set with nothing done to it yet. */
  const startOf = (now: LocationSet, lead: number, ticked: Doing["ticked"]): Doing => ({
    ...{ of: started.set, lead, ticked, from: now, to: now, done: [], earlier: [] },
  });
  /** Chooses whether another piece goes along, with what has been done already too. */
  function tick(index: number, on: boolean) {
    if (lead === null || sign) return;
    const choices = { ...ticked, [index]: on };
    if (mine?.to !== set || !mine.done.length) {
      return goOn(startOf(set, lead, choices));
    }
    const to = put(setWith(before, groupOf(lead, beside, choices), mine.done), edits.gesture ?? undefined, lead);
    goOn({ ...mine, ticked: choices, to });
  }

  /** Puts a set with other pieces in place, and chooses one of them, which is new. ticked: what goes along with that. */
  function grow(draft: LocationSet, to: number, ticked: Doing["ticked"] = {}) {
    edits.change(draft);
    about.current.set(draft, { undone: null, redone: to });
    goOn(startOf(draft, to, ticked));
    choose(to, true);
  }
  /** Copies a piece with what goes along, which then goes along with the copy as it did, and nothing else does. */
  function copy(group: Group) {
    const copied = shapesCopied(set, group);
    const { lead, with: along } = copied.group;
    const own = around(copied.set, lead).own.map((each) => [each, false]);
    grow(copied.set, lead, Object.fromEntries([...own, ...along.map((each) => [each, true])]));
  }
  /** Takes something (lead) out, draft being the set without it. Its button goes with it, and the list gets the focus. */
  function remove(draft: LocationSet, lead: number) {
    edits.change(draft);
    about.current.set(draft, { undone: lead, redone: null });
    setDoing(null);
    choose(null);
    list.current?.focus({ preventScroll: true });
  }

  /** Takes the last change back, or makes it again, and chooses what it was about. */
  function step(type: "undo" | "redo") {
    const next = edits.step(type);
    if (!next) return;
    const of = type === "undo" ? about.current.get(set)?.undone : about.current.get(next)?.redone;
    choose(of ?? null);
    // Another piece's too, when it's the room, a sign or something else that was changed after it.
    setDoing(left.current.get(next) ?? null);
    focusIfLost(() => list.current);
  }
  useUndoKeys(step);

  const furniture = shapes.map(({ kind, center: [x, y], size: [width, depth], turn, colour }, index): Thing => {
    // One that's round and alone is the same whichever way it's turned.
    const turns = kind === "box" || (index === lead && !!group?.with.length);
    return { key: keyOf(index), name: names[index], at: [x, y], turn: turns ? turn : null, colour, size: [width, depth] };
  });
  const outlines = set.signs.map((each) => signOutline(set, each));
  // A sign's has the color the plan draws signs in.
  const things: Thing[] = [
    ...furniture,
    ...outlines.map(({ name, center, size }, index) => ({
      ...{ key: keyOf(shapes.length + index), name, at: center, turn: null, colour: "var(--accent)", size },
    })),
  ];

  // What's drawn in the room are the shapes and then the signs too, but without a sign whose image isn't made.
  const drawn = useMemo(() => {
    const places = new Map(set.signs.map(({ name }, index) => [name, shapes.length + index]));
    return parts.parts.map((part, index) => (part.kind === "picture" ? places.get(part.name)! : index));
  }, [parts, set.signs, shapes.length]);
  const marks = (lead === null ? [] : [lead, ...(group?.with ?? [])]).map((each) => drawn.indexOf(each)).join();
  const marked = useMemo(() => (marks ? marks.split(",").map(Number) : []), [marks]);
  /** Chooses what's pressed in the room: what's seen there, and pressed again at the same place, what's behind that. */
  function press(pressed: number[], again: boolean) {
    const there = pressed.map((part) => drawn[part]);
    const next = again && lead !== null ? there[(there.indexOf(lead) + 1) % there.length] : there[0];
    if (next !== undefined && next !== lead) choose(next);
  }

  /** What saving does, in every scene staged here, and who or what then no longer fits where. */
  function told({ out_of_date, cost, unknown, currency }: SetCheck): string {
    const outOfDate = outOfDateWith(out_of_date, steps, numbering);
    if (!outOfDate) return "Saving puts nothing more out of date.";
    const why = out_of_date.flatMap(({ target, why }) =>
      why && target.scene !== null ? [`In ${sceneNames.scene} ${scenePlace(numbering, target.scene)}, ${why}.`] : [],
    );
    return [outOfDateNotice("Saving can put out of date", outOfDate), totalNote({ cost, unknown }, currency), ...why]
      .filter(Boolean)
      .join(" ");
  }

  const full = shapes.length >= limits.max_shapes;
  return (
    <main className={hand.page}>
      <form {...edits.form}>
        {/* What's changed while it's saved would be dropped with the page. */}
        <div className={`${hand.columns} ${styles.columns}`} inert={edits.pending}>
          <header className={hand.header}>
            <LeaveLink href={takes} className={hand.back}>
              ← <bdi>{projectTitle}</bdi>
            </LeaveLink>
            <p className={controls.eyebrow}>Set</p>
            <h1>
              <bdi>{location.name}</bdi>
            </h1>
            <p className={controls.hint}>
              Saving makes a new take of the set, which every {sceneNames.scene} staged here is drawn in.
            </p>
          </header>
          <section className={`${hand.set} ${styles.set}`} aria-labelledby="plan">
            <header>
              <h2 id="plan">{round ? "The set from outside" : "The set from above"}</h2>
              <div className={hand.ways} role="group" aria-label="How the set is shown">
                <button type="button" aria-pressed={!round} onClick={() => setRound(false)}>
                  From above
                </button>
                <button type="button" aria-pressed={round} onClick={() => setRound(true)}>
                  Look round
                </button>
              </div>
              <select
                ref={list}
                aria-label="Everything in it"
                value={lead ?? ""}
                onChange={({ target }) => choose(target.value === "" ? null : Number(target.value))}
              >
                <option value="">{names.length ? `Everything in it (${names.length})` : "Nothing in it yet"}</option>
                {names.slice(0, shapes.length).map((name, index) => (
                  <option key={index} value={index}>
                    {name}
                  </option>
                ))}
                {set.signs.length > 0 && (
                  <optgroup label="On the walls">
                    {set.signs.map(({ name }, index) => (
                      <option key={name} value={shapes.length + index}>
                        {name}
                      </option>
                    ))}
                  </optgroup>
                )}
              </select>
              <UndoSteps steps={edits.steps} onStep={step} />
            </header>
            {round ? (
              <RoomView
                projectId={projectId}
                location={location.id}
                parts={started.parts}
                now={parts}
                chosen={marked}
                onPress={press}
                label="The set from outside"
                instead="The room can't be drawn in 3D in this browser. From above has everything there is to change."
                place={seenFrom}
              />
            ) : (
              <Plan
                parts={parts}
                things={things}
                chosen={lead === null ? "" : keyOf(lead)}
                under={(spot, reach) => shapesAt(shapes, spot, reach, outlines).map(keyOf)}
                marked={
                  sign
                    ? { chosen: signOutline(set, sign), along: [] }
                    : group && {
                        chosen: outlineOf(shapes[group.lead]),
                        along: group.with.map((each) => outlineOf(shapes[each])),
                      }
                }
                onChoose={(key) => choose(indexOf(key))}
                onMove={(key, at, gesture) => move(indexOf(key), at, gesture)}
                onTurn={(key, degrees, gesture) => change(indexOf(key), { turn: byFives(degrees) }, gesture)}
              />
            )}
          </section>
          <div className={styles.fields}>
            <p className={controls.hint}>
              {round ? (
                <>
                  Press something in the room, or choose it in the list. Pressed again at the same place, it&apos;s
                  what&apos;s behind that. Drag the room, or use the arrow keys, to turn it; two fingers, + and −, or the
                  wheel once you&apos;ve pressed it, zoom.
                  {lead !== null && (
                    <>
                      {" "}
                      To move <bdi>{names[lead]}</bdi>, use the fields, or go back to From above.
                    </>
                  )}
                </>
              ) : lead === null ? (
                <>
                  Press something on the plan, or choose it in the list. Pressed again at the same place, it&apos;s what lies
                  under that.
                </>
              ) : sign ? (
                <>
                  Drag <bdi>{names[lead]}</bdi> to move it along its wall. The arrow keys do it too, farther with Shift.
                </>
              ) : (
                <>
                  Drag <bdi>{names[lead]}</bdi> to move it{things[lead].turn !== null && ", or the arrow to turn it"}. The
                  arrow keys do it too, farther with Shift.
                </>
              )}
            </p>
            {lead !== null && group && (
              <ThingFields
                // Another piece's fields don't show what was typed in this one's.
                key={lead}
                name={names[lead]}
                shape={shapes[lead]}
                fresh={!!chosen?.fresh}
                mostChars={limits.max_shape_name}
                turns={things[lead].turn !== null}
                support={supportUnder(set, group)}
                along={[...beside.own, ...beside.near].map((index) => ({
                  ...{ index, name: names[index], colour: shapes[index].colour, on: group.with.includes(index) },
                }))}
                copies={shapes.length + 1 + group.with.length > limits.max_shapes ? limits.max_shapes : null}
                onChange={(next, gesture) => change(lead, next, gesture)}
                onTick={tick}
                onCopy={() => copy(group)}
                onRemove={() => remove(shapesRemoved(set, group), lead)}
              />
            )}
            {lead !== null && sign && (
              <SignFields
                key={lead}
                sign={sign}
                drawn={marked[0] >= 0}
                onMove={([x, y, high], gesture) => move(lead, [x, y], gesture, high)}
                onLit={(glow, gesture) => alter(lead, gesture, (from) => signChanged(from, lead - shapes.length, { glow }))}
                onRemove={() => remove(signRemoved(set, lead - shapes.length), lead)}
              />
            )}
            {lead === null && (
              <RoomFields
                // A field that has the focus shows what was typed, so another set has its own.
                key={started.parts.take}
                room={parts.room}
                look={set.look}
                mostChars={limits.max_look}
                onSize={size}
                onColour={(surface, colour, gesture) =>
                  alter(null, gesture, (from) => ({ ...from, surfaces: { ...from.surfaces, [surface]: colour } }))
                }
                onLook={(look, gesture) => alter(null, gesture, (from) => ({ ...from, look }))}
              />
            )}
            <div className={styles.add}>
              {(["box", "cylinder"] as const).map((kind) => (
                <button
                  key={kind}
                  type="button"
                  className={controls.secondary}
                  disabled={full}
                  onClick={() => grow(shapeAdded(set, kind, limits.new_shape), shapes.length)}
                >
                  <Icon name="plus" size={16} />
                  Add a {kind}
                </button>
              ))}
              {full && <small>{limits.max_shapes} at most</small>}
              {lead !== null && (
                <button
                  type="button"
                  className={controls.secondary}
                  onClick={() => {
                    choose(null);
                    focusIfLost(() => list.current);
                  }}
                >
                  The room itself
                </button>
              )}
            </div>
          </div>
        </div>

        <SaveBar
          edits={edits}
          back={takes}
          of={
            <>
              <bdi>{location.name}</bdi>&apos;s set
            </>
          }
          kind="set"
          told={told}
          gone={{
            away: (
              <>
                <bdi>{location.name}</bdi> has no set in use now, so this can&apos;t be saved. In another tab, turn its set
                on again, or use one of its takes, then come back and save.
              </>
            ),
            missing: (
              <>
                <bdi>{location.name}</bdi> isn&apos;t in the project any more, or the project isn&apos;t staged in 3D, so
                this can&apos;t be saved.
              </>
            ),
          }}
          summary={edits.unsaved ? "Not saved yet" : "Nothing changed yet"}
          waits={setWaits(jobs, location.id) ? "wait until what's being made is done to save" : null}
          icon="check"
        />
      </form>
    </main>
  );
}
