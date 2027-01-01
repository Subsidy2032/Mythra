"use client";

import { useMemo, useRef, useState } from "react";

import controls from "@/components/controls.module.css";
import { Icon } from "@/components/icon";
import { LeaveLink } from "@/components/leave-link";
import { useNames } from "@/components/names";
import type { FormSaveState } from "@/lib/action-errors";
import type { Job, LocationParts, LocationSet, Numbering, ProjectRules, SetCheck, StepInfo } from "@/lib/api";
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
  setWith,
  shapeAdded,
  shapesAt,
  shapesCopied,
  shapesRemoved,
  supportUnder,
  touches,
  type Change,
  type Group,
} from "@/lib/set";
import { byFives } from "@/lib/staged-people";
import type { Thing } from "@/lib/staging";

import hand from "../../../hand-edits.module.css";
import { Plan } from "../../../plan";
import { SaveBar, UndoSteps } from "../../../save-bar";
import { focusIfLost, useHandEdits, useUndoKeys, type Sent } from "../../../use-hand-edits";
import { checkLocationSet, locationSetThere } from "./actions";
import styles from "./set.module.css";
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

/** The key of a shape among what can be moved on the plan, by its place in the set's list. */
const keyOf = (index: number) => `shape/${index}`;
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
 * The furniture of a location's set, changed by hand: a plan of its floor, where what's chosen is dragged and turned, or
 * moved with the keyboard, and beside it what else there is to set of it: its name, its exact place and measures, how
 * high it stands, its color, and what's moved with it. Pieces can be copied, added and taken out. Saving makes a new take
 * of the set, which every scene staged there uses, and says first what that puts out of date in each, at what price.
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
  const names = useMemo(() => namesOf(shapes), [shapes]);
  const parts = useMemo(() => ({ ...started.parts, parts: partsOf(set, started.parts) }), [set, started.parts]);

  // What's chosen, by its place in the list, for as long as the page is about the set it was chosen in. fresh: it's new,
  // so it opens on its name.
  const [chosen, setChosen] = useState<{ lead: number; of: LocationSet; fresh: boolean } | null>(null);
  const lead = chosen && chosen.of === started.set && chosen.lead < shapes.length ? chosen.lead : null;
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
  const beside = useMemo(() => (lead === null ? { own: [], near: [] } : around(before, lead)), [before, lead]);
  const group = lead === null ? null : groupOf(lead, beside, ticked);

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
    put(setWith(from, groupOf(index, index === lead ? beside : around(from, index), chosen), done), named, {
      ...{ of: started.set, lead: index, ticked: chosen, from, done, earlier },
    });
  }
  function put(draft: LocationSet, gesture: string | undefined, what: Omit<Doing, "to">) {
    // Back where the gesture began, it's the set there was, so there's nothing to save.
    const base = gesture === undefined ? set : edits.before(gesture);
    const back = sameValue(draft, base);
    edits.change(back ? base : draft, gesture);
    goOn({ ...what, to: back ? base : draft });
    if (!back) about.current.set(draft, { undone: what.lead, redone: what.lead });
  }
  /** A piece of this set with nothing done to it yet. */
  const startOf = (now: LocationSet, lead: number, ticked: Doing["ticked"]): Doing => ({
    ...{ of: started.set, lead, ticked, from: now, to: now, done: [], earlier: [] },
  });
  /** Chooses whether another piece goes along, with what has been done already too. */
  function tick(index: number, on: boolean) {
    if (lead === null) return;
    const choices = { ...ticked, [index]: on };
    if (mine?.to !== set || !mine.done.length) {
      return goOn(startOf(set, lead, choices));
    }
    put(setWith(before, groupOf(lead, beside, choices), mine.done), edits.gesture ?? undefined, { ...mine, ticked: choices });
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
  /** Takes out a piece and what goes along. The button that was pressed goes with it, and the list gets the focus. */
  function remove(group: Group) {
    const draft = shapesRemoved(set, group);
    edits.change(draft);
    about.current.set(draft, { undone: group.lead, redone: null });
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
    const then = left.current.get(next);
    setDoing(then && then.lead === of ? then : null);
    focusIfLost(() => list.current);
  }
  useUndoKeys(step);

  const things: Thing[] = shapes.map(({ kind, center: [x, y], size: [width, depth], turn, colour }, index) => {
    // One that's round and alone is the same whichever way it's turned.
    const turns = kind === "box" || (index === lead && !!group?.with.length);
    return { key: keyOf(index), name: names[index], at: [x, y], turn: turns ? turn : null, colour, size: [width, depth] };
  });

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
              <h2 id="plan">The set from above</h2>
              <select
                ref={list}
                aria-label="Everything in it"
                value={lead ?? ""}
                onChange={({ target }) => choose(target.value === "" ? null : Number(target.value))}
              >
                <option value="">{shapes.length ? `Everything in it (${shapes.length})` : "Nothing in it yet"}</option>
                {names.map((name, index) => (
                  <option key={index} value={index}>
                    {name}
                  </option>
                ))}
              </select>
              <UndoSteps steps={edits.steps} onStep={step} />
            </header>
            <Plan
              parts={parts}
              things={things}
              chosen={lead === null ? "" : keyOf(lead)}
              under={(spot, reach) => shapesAt(shapes, spot, reach).map(keyOf)}
              marked={
                group && {
                  chosen: outlineOf(shapes[group.lead]),
                  along: group.with.map((each) => outlineOf(shapes[each])),
                }
              }
              onChoose={(key) => choose(indexOf(key))}
              onMove={(key, at, gesture) => change(indexOf(key), { at }, gesture)}
              onTurn={(key, degrees, gesture) => change(indexOf(key), { turn: byFives(degrees) }, gesture)}
            />
          </section>
          <div className={styles.fields}>
            <p className={controls.hint}>
              {lead === null ? (
                <>
                  Press something on the plan, or choose it in the list. Pressed again at the same place, it&apos;s what lies
                  under that.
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
                onRemove={() => remove(group)}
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
