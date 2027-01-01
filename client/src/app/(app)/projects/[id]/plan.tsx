"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type MouseEvent, type PointerEvent } from "react";

import { Icon } from "@/components/icon";
import type { BoxPart, LocationParts, Spot, StagedPerson, StagingCamera } from "@/lib/api";
import { heading } from "@/lib/staged-people";
import { keysOf, propKey } from "@/lib/staged-things";
import {
  beyond,
  cameraMoved,
  dragged,
  footprints,
  HANDLE,
  handleAt,
  handlesAt,
  headingTo,
  lookMoved,
  MARGIN,
  nameWidth,
  namesAt,
  offPlan,
  ofSet,
  onPlan,
  planSize,
  pressedAt,
  sight,
  type Area,
  type Footprint,
  type Name,
  type Thing,
} from "@/lib/staging";

import styles from "./plan.module.css";

/** The key of the camera, among those of what can be moved (see Thing). */
export const CAMERA = "camera";
/** How far an arrow key moves a handle, in metres, and with Shift. */
const STEP = 0.1;
const FAR = 0.5;
/** How far one turns someone, in degrees, and with Shift. */
const TURN = 5;
const FAR_ROUND = 45;
/** How many pixels a press may slip and still be no drag. */
const SLIP = 3;
/** How many pixels apart two presses can be and still be at one place. */
const AGAIN = 12;
/** How large something in the set has to be shown to be named, in square pixels. */
const NAMED = 700;
/** How large the marks of the camera and of the point it looks at are, in pixels, while something else is chosen. */
const MARK = 13;

/** The two handles of the camera, and of anything else: its spot, and the one that turns it. */
type End = "position" | "look_at" | "spot" | "turn";
/** A place on the plan that's something's, in pixels, and which of its handles takes hold of it there. */
type Place = { key: string; end: End; at: [number, number] };
/**
 * A handle that's held: whose, by which pointer, from where, and as it was then: the camera, the spot something stood
 * on, and where its two handles were shown; drags: whether it's been moved yet.
 */
type Held = {
  key: string;
  end: End;
  pointer: number;
  x: number;
  y: number;
  camera: StagingCamera | null;
  spot: Spot;
  handles: Handles | null;
  width: number;
  height: number;
  gesture: string;
  drags: boolean;
  // How many things there were: with one more or one fewer, the key can be another's.
  things: number;
};
/** Where the two handles of what's chosen are shown, in pixels; null for the second where there's only one. */
type Handles = [[number, number], [number, number] | null];

/** What an outline is drawn with. */
type Look = { className: string; fill?: string; stroke?: string };

/** Nobody, and nothing, always the same ones. */
const NOBODY: StagedPerson[] = [];
const NOTHING: BoxPart[] = [];

/**
 * The floor of a set, seen from above with the back wall at the top: what's in the set, and for one of a scene's shots,
 * the placed props, who's in it, and what its camera sees. What's chosen, the camera or one of things, has two handles,
 * which are dragged or moved with the arrow keys: the camera, which goes on looking at the same point, and that point; or
 * the spot of someone or of something, and one that turns them. Nothing else has any, since people stand closer together
 * than a finger can tell apart, and the point a camera looks at is often on one of them. A press on something else
 * chooses it, and a mouse can drag it at once; a finger scrolls the page until it's on a handle. aspect: the picture's
 * width over its height. gesture names the drag or the run of keys that moved something, whose changes undo as one.
 *
 * Without a camera it's the set alone, whose furniture lies over and under each other: under then says which of things,
 * by key, a press is on at a spot, as far as so many metres from it, the first to be taken first. Pressed again at the
 * same place, the next of them is. marked: the outline of what's chosen and of what goes along with it, over everything.
 */
export function Plan({
  parts,
  people = NOBODY,
  props = NOTHING,
  camera = null,
  aspect = 1,
  things,
  chosen,
  under,
  marked,
  onChoose,
  onCamera,
  onMove,
  onTurn,
}: {
  parts: LocationParts;
  people?: StagedPerson[];
  props?: BoxPart[];
  camera?: StagingCamera | null;
  aspect?: number;
  things: Thing[];
  chosen: string;
  under?: (spot: Spot, reach: number) => string[];
  marked?: { chosen: Footprint; along: Footprint[] } | null;
  onChoose: (key: string) => void;
  onCamera?: (camera: StagingCamera, gesture: string) => void;
  onMove: (key: string, to: Spot, gesture: string) => void;
  onTurn: (key: string, degrees: number, gesture: string) => void;
}) {
  const plan = useRef<HTMLDivElement>(null);
  const held = useRef<Held | null>(null);
  // What the click that's still to come has been dealt with by: it ends a drag, or the press has chosen something.
  const spent = useRef<"dragged" | "chosen" | null>(null);
  // Where the last click was, in pixels of the window, unless it ended a drag: one there again is on what's under it.
  const last = useRef<[number, number] | null>(null);
  // The press gave a handle the focus, which its arrow keys go by: it's only about that one.
  const taken = useRef(false);
  // The press was on a handle, which is the chosen one's wherever it's shown.
  const gripped = useRef(false);
  // When a handle was last taken by the keyboard: its arrow keys from then on undo as one.
  const focused = useRef(0);
  const grips = useRef<Partial<Record<End, HTMLButtonElement | null>>>({});
  // The handle that gets the focus once what was pressed has its handles.
  const pressed = useRef<End | null>(null);
  const floor = useId();
  const [shown, setShown] = useState(0);
  useEffect(() => {
    if (!plan.current) return;
    const observer = new ResizeObserver(([{ contentRect }]) => setShown(contentRect.width));
    observer.observe(plan.current);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (pressed.current) grips.current[pressed.current]?.focus({ preventScroll: true });
    pressed.current = null;
    // Taken away during a drag, as by Undo, it's let go of: its key can be another's now.
    if (held.current && (held.current.key !== chosen || held.current.things !== things.length)) held.current = null;
  }, [chosen, things.length]);

  const { size: room } = parts.room;
  const [width, height] = planSize(room);
  // Pixels to a metre; until the plan is measured, what goes by it isn't shown, and the handles are where they belong.
  const scale = shown / width;
  const at = (spot: readonly number[]): [number, number] => onPlan(room, spot);
  const inPixels = (spot: readonly number[]) => at(spot).map((each) => each * scale) as [number, number];
  const size: [number, number] = [shown, height * scale];
  const ownParts = ofSet(parts.parts);
  const shapes = footprints([...ownParts, ...props]);
  const seen = camera && sight(camera, aspect, Math.hypot(room[0], room[1]));
  const thing = things.find((each) => each.key === chosen);
  const handles = handlesOf();
  function handlesOf(): Handles | null {
    if (!thing) return camera && handlesAt(inPixels(camera.position), inPixels(camera.look_at), size);
    const spot = inPixels(thing.at);
    return thing.turn === null ? [handleAt(spot, size), null] : handlesAt(spot, ahead(spot, thing.turn), size);
  }
  // Where a press means something: people, and then props, before the camera's, which are often right on one. What's
  // chosen is where its handles are shown.
  const places: Place[] = [
    ...things.flatMap((each) =>
      each === thing ? ends(each.key, "spot", "turn") : [{ key: each.key, end: "spot" as const, at: inPixels(each.at) }],
    ),
    ...(!camera
      ? []
      : thing
        ? [
            { key: CAMERA, end: "position" as const, at: inPixels(camera.position) },
            { key: CAMERA, end: "look_at" as const, at: inPixels(camera.look_at) },
          ]
        : ends(CAMERA, "position", "look_at")),
  ];
  function ends(key: string, one: End, other: End): Place[] {
    return (handles ?? []).flatMap((at, index) => (at ? [{ key, end: index ? other : one, at }] : []));
  }
  // People are shown life-size, but never too small to see.
  const radius = Math.max(0.22, scale ? 7 / scale : 0);

  const keys = keysOf(people);
  const square = (spot: [number, number], side: number): Area => [...spot, side, side];
  const dot = (person: StagedPerson, index: number) =>
    square(inPixels(person.position), Math.max(radius * 2 * scale, keys[index] === thing?.key ? HANDLE - 8 : 0));
  const furniture = named(footprints(ownParts), scale);
  const names = namesAt(
    [
      ...people.map((person, index): Name => {
        const [x, y, across] = dot(person, index);
        // Behind them first, so it isn't over the side they face; then farther off, where there's a handle over them.
        const at = [across / 2, HANDLE / 2].flatMap((off): Name["at"] => {
          const beside = off + nameWidth(person.name) / 2 + 2;
          const behind = (off + 11) * (Math.cos((person.facing * Math.PI) / 180) < 0 ? -1 : 1);
          return [[x, y + behind], [x, y - behind], [x + beside, y], [x - beside, y]];
        });
        return { key: keys[index], text: person.name, at };
      }),
      // A prop's is under it, or over it, since it's too small to have it on it.
      ...props.map(({ name, center, size: [across, deep] }, index): Name => {
        const [x, y] = inPixels(center);
        const off = Math.max((Math.min(across, deep) / 2) * scale, propKey(index) === thing?.key ? HANDLE / 2 : 0) + 11;
        const beside = off + nameWidth(name) / 2;
        return { key: propKey(index), text: name, at: [[x, y + off], [x, y - off], [x + beside, y], [x - beside, y]] };
      }),
      ...furniture.map((shape): Name => ({ key: shape.name, text: shape.name, at: [inPixels(shape.center)] })),
    ],
    [
      ...(handles ?? []).flatMap((at) => (at ? [square(at, HANDLE - 8)] : [])),
      ...people.map(dot),
      ...props.map(({ center, size }) => square(inPixels(center), Math.min(size[0], size[1]) * scale)),
      ...(thing && camera ? [square(inPixels(camera.position), MARK), square(inPixels(camera.look_at), MARK)] : []),
    ],
    size,
  );

  function hold({ key, end }: Pick<Place, "key" | "end">, event: PointerEvent<HTMLElement>) {
    // One at a time, though two fingers could take both.
    if (!plan.current || event.button !== 0 || held.current) return;
    const { width, height } = plan.current.getBoundingClientRect();
    const gesture = `${key}-${end}-${event.timeStamp}`;
    const { pointerId: pointer, clientX: x, clientY: y } = event;
    const spot = things.find((each) => each.key === key)?.at ?? [0, 0];
    held.current = {
      ...{ key, end, pointer, x, y, camera, spot, handles, width, height, gesture, drags: false },
      things: things.length,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function follow(event: PointerEvent) {
    const hold = held.current;
    if (hold?.pointer !== event.pointerId) return;
    const [dx, dy] = [event.clientX - hold.x, event.clientY - hold.y];
    hold.drags ||= Math.hypot(dx, dy) > SLIP;
    if (!hold.drags) return;
    if (hold.end === "turn") {
      const [from, to] = hold.handles ?? [];
      return from && to && onTurn(hold.key, headingTo(from, [to[0] + dx, to[1] + dy]), hold.gesture);
    }
    // From where the drag began, so rounding doesn't add up.
    move(hold.key, hold.end, hold, dragged(room, dx / hold.width, dy / hold.height), hold.gesture);
  }

  function letGo(event: PointerEvent) {
    if (held.current?.pointer !== event.pointerId) return;
    if (held.current.drags) spent.current = "dragged";
    held.current = null;
  }

  /** Where the pointer is, in pixels of the plan and as a spot on the floor. */
  function pointerAt(event: MouseEvent) {
    const { left, top } = plan.current!.getBoundingClientRect();
    const press = [event.clientX - left, event.clientY - top];
    return { press, spot: offPlan(room, press.map((each) => each / scale)) };
  }

  /** What's under the pointer, or with something chosen, pressed once more, what else is. */
  function pressedBy(event: MouseEvent, chosen: string): Place | null {
    const { press, spot } = pointerAt(event);
    if (under) {
      const keys = under(spot, HANDLE / 2 / scale);
      // After the last of them it's the first again.
      const key = keys[(keys.indexOf(chosen) + 1) % keys.length];
      return key === undefined ? null : { key, end: "spot", at: inPixels(spot) };
    }
    // How far it is from what's drawn of something, which can be larger than a finger.
    const from = ({ at: center, turn, size }: Thing) =>
      beyond({ kind: size ? "box" : "cylinder", center, size: size ?? [radius * 2, radius * 2], turn: turn ?? 0 }, spot) * scale;
    const outlines = new Map(things.map((each) => [each.key, from(each)]));
    const drawn = places.map((each) => (each.end === "spot" ? { ...each, beyond: outlines.get(each.key) } : each));
    return pressedAt(press, drawn, chosen);
  }

  /** A mouse takes hold of what it presses, whatever was chosen. A finger may be about to scroll the page. */
  function press(event: PointerEvent<HTMLDivElement>) {
    spent.current = null;
    // A handle hears it first.
    gripped.current = !!held.current;
    if (!held.current) taken.current = false;
    if (event.pointerType !== "mouse" || event.button !== 0 || held.current) return;
    // Of what lies over each other, what an earlier press here came to, if it's still here.
    const still = under && again(event) && under(pointerAt(event).spot, HANDLE / 2 / scale).includes(chosen);
    const place = still ? { key: chosen, end: "spot" as const } : pressedBy(event, "");
    if (!place) return;
    // By what's drawn of it too, which can be larger than its handle. A click still gets to what's under it.
    if (place.key === chosen) return place.end === "spot" ? hold(place, event) : undefined;
    hold(place, event);
    choose(place);
    spent.current = "chosen";
  }

  function click(event: MouseEvent) {
    // A key's click, on a handle, is nowhere on the plan.
    if (event.detail === 0) return;
    const first = under && !again(event);
    last.current = spent.current === "dragged" ? null : [event.clientX, event.clientY];
    if (spent.current || taken.current || (first && gripped.current)) return;
    const place = pressedBy(event, first ? "" : chosen);
    if (place && place.key !== chosen) choose(place);
  }

  /** Whether a press is where the last one was. */
  const again = ({ clientX, clientY }: MouseEvent) =>
    !!last.current && Math.hypot(clientX - last.current[0], clientY - last.current[1]) <= AGAIN;

  function choose({ key, end }: Pick<Place, "key" | "end">) {
    pressed.current = end;
    onChoose(key);
  }

  function key(end: End, event: KeyboardEvent<HTMLButtonElement>) {
    const ways: Record<string, [number, number]> = {
      ArrowLeft: [-1, 0],
      ArrowRight: [1, 0],
      ArrowUp: [0, 1],
      ArrowDown: [0, -1],
    };
    const way = ways[event.key];
    if (!way) return;
    event.preventDefault();
    const gesture = `${chosen}-${end}-keys-${focused.current}`;
    if (end === "turn") onTurn(chosen, thing!.turn! + (way[0] + way[1]) * (event.shiftKey ? FAR_ROUND : TURN), gesture);
    else {
      const by = event.shiftKey ? FAR : STEP;
      move(chosen, end, { camera, spot: thing?.at ?? [0, 0] }, [way[0] * by, way[1] * by], gesture);
    }
  }

  function move(key: string, end: End, from: Pick<Held, "camera" | "spot">, by: [number, number], gesture: string) {
    if (end === "spot") return onMove(key, [from.spot[0] + by[0], from.spot[1] + by[1]], gesture);
    if (!from.camera) return;
    const moved = end === "position" ? cameraMoved(from.camera, by, room) : lookMoved(from.camera, by, room);
    if (moved) onCamera?.(moved, gesture);
  }

  const grip = (end: End, label: string, handle: [number, number], spot: readonly number[]) => {
    const [x, y] = at(spot);
    const place = scale ? { left: handle[0], top: handle[1] } : { left: `${(x / width) * 100}%`, top: `${(y / height) * 100}%` };
    return (
      <button
        key={end}
        ref={(button) => {
          grips.current[end] = button;
        }}
        type="button"
        className={`${styles.handle} ${styles[end]}`}
        style={place}
        aria-label={label}
        onPointerDown={(event) => {
          hold({ key: chosen, end }, event);
          taken.current = event.currentTarget !== event.currentTarget.ownerDocument.activeElement;
          // Not every browser gives a pressed button the focus, which the arrow keys go by.
          event.currentTarget.focus();
        }}
        onFocus={(event) => (focused.current = event.timeStamp)}
        onKeyDown={(event) => key(end, event)}
      >
        <span style={end === "spot" ? { background: thing!.colour } : undefined}>
          {end === "position" && <Icon name="video" size={16} />}
          {end === "turn" && <Icon name="redo" size={14} />}
        </span>
      </button>
    );
  };

  const nameTag = (key: string, text: string) => {
    const spot = names.get(key);
    return (
      spot && (
        <span key={key} className={styles.name} style={{ left: spot[0], top: spot[1] }} aria-hidden="true">
          <bdi>{text}</bdi>
        </span>
      )
    );
  };

  const points = (spots: readonly (readonly number[])[]) => spots.map((spot) => at(spot).join(",")).join(" ");
  // A line from a handle to where it stands for, seen while the two are apart, or to the other handle.
  const line = (from: readonly number[], to: readonly number[]) => (
    <line x1={from[0]} y1={from[1]} x2={to[0]} y2={to[1]} className={styles.tether} />
  );
  const shownAt = (handle: [number, number]) => handle.map((each) => each / scale);
  const mark = (spot: readonly number[], className: string) => {
    const [x, y] = at(spot);
    return scale > 0 && <circle cx={x} cy={y} r={MARK / 2 / scale} className={className} />;
  };
  const outline = ({ kind, center, size: [across, deep], turn }: Footprint, key: number, look: Look) => {
    const [x, y] = at(center);
    return kind === "cylinder" ? (
      <circle key={key} cx={x} cy={y} r={across / 2} {...look} />
    ) : (
      <rect
        key={key}
        x={x - across / 2}
        y={y - deep / 2}
        width={across}
        height={deep}
        // The plan is the right way up, so a turn is clockwise on it as it is in the set.
        transform={`rotate(${turn} ${x} ${y})`}
        {...look}
      />
    );
  };
  return (
    <div className={styles.around}>
      <p className={styles.wall}>Back wall</p>
      <div
        ref={plan}
        className={styles.plan}
        style={{ "--across": width, "--down": height } as React.CSSProperties}
        role="group"
        aria-label="The plan, from above"
        onPointerDown={press}
        onPointerMove={follow}
        onPointerUp={letGo}
        onPointerCancel={letGo}
        // What's pressed gets the focus by hand, and would lose it to the plan.
        onMouseDown={(event) => held.current && event.preventDefault()}
        onClick={click}
      >
        <svg viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
          <clipPath id={floor}>
            <rect x={MARGIN} y={MARGIN} width={room[0]} height={room[1]} />
          </clipPath>
          <rect x={MARGIN} y={MARGIN} width={room[0]} height={room[1]} fill={parts.room.floor} stroke={parts.room.walls} className={styles.walls} />
          <g clipPath={`url(#${floor})`}>
            {shapes.map((shape, index) => {
              const { colour, hangs, prop } = shape;
              const look = hangs ? { fill: "none", stroke: colour } : { fill: colour, stroke: parts.look.edges.colour };
              const pressable = under || prop !== null;
              return outline(shape, index, { ...look, className: `${hangs ? styles.hanging : styles.shape} ${pressable ? styles.pressable : ""}` });
            })}
            {seen && <polygon points={points(seen)} className={styles.sight} />}
          </g>
          {parts.parts.map((part, index) => {
            if (part.kind !== "picture") return null;
            const [along, half] = [part.across, part.size[0] / 2];
            const ends = [-half, half].map((to) => part.center.map((each, axis) => each + to * along[axis]));
            return <polyline key={index} points={points(ends)} className={`${styles.sign} ${under ? styles.pressable : ""}`} />;
          })}
          {people.map((person, index) => {
            const [x, y] = at(person.position);
            return (
              <g
                key={index}
                transform={`translate(${x} ${y}) rotate(${person.facing})`}
                fill={person.colour}
                className={`${styles.person} ${styles.pressable}`}
              >
                <path d={`M ${-radius * 0.6} ${-radius * 0.6} L 0 ${-radius * 1.7} L ${radius * 0.6} ${-radius * 0.6} Z`} />
                <circle r={radius} />
              </g>
            );
          })}
          {marked?.along.map((shape, index) => outline(shape, index, { className: styles.along }))}
          {marked && outline(marked.chosen, -1, { className: styles.chosen })}
          {thing && camera && mark(camera.look_at, styles.lookMark)}
          {thing && camera && mark(camera.position, styles.cameraMark)}
          {scale > 0 && handles && line(at(thing ? thing.at : camera!.position), shownAt(handles[0]))}
          {scale > 0 && handles?.[1] && line(thing ? shownAt(handles[0]) : at(camera!.look_at), shownAt(handles[1]))}
        </svg>
        {people.map((person, index) => nameTag(keys[index], person.name))}
        {props.map((prop, index) => nameTag(propKey(index), prop.name))}
        {furniture.map(({ name }) => nameTag(name, name))}
        {handles && thing && (
          <>
            {grip("spot", `${thing.name}, ${whereIs(thing.at)}`, handles[0], thing.at)}
            {handles[1] && thing.turn !== null &&
              grip("turn", `The way ${facing(thing)}, ${Math.round(heading(thing.turn))}° clockwise from the back wall`, handles[1], thing.at)}
          </>
        )}
        {handles?.[1] && !thing && camera && (
          <>
            {grip("look_at", `The point it looks at, ${whereIs(camera.look_at)}`, handles[1], camera.look_at)}
            {grip("position", `The camera, ${whereIs(camera.position)}`, handles[0], camera.position)}
          </>
        )}
      </div>
      <p className={styles.wall}>Entrance</p>
    </div>
  );
}

/** What of the set is large enough on the plan to be named, the largest first; the same name is said once. */
function named(shapes: ReturnType<typeof footprints>, scale: number) {
  const area = ({ size: [across, deep] }: (typeof shapes)[number]) => across * deep * scale ** 2;
  const large = shapes.filter((shape) => area(shape) >= NAMED).sort((one, other) => area(other) - area(one));
  return large.filter((shape, index) => large.findIndex(({ name }) => name === shape.name) === index);
}

/** A handle's length from a place on the plan, in pixels, the way something there faces. */
function ahead([x, y]: [number, number], turn: number): [number, number] {
  const angle = (turn * Math.PI) / 180;
  return [x + HANDLE * Math.sin(angle), y - HANDLE * Math.cos(angle)];
}

const facing = ({ name, size }: Thing) => `${name} ${size ? "is turned" : "faces"}`;
const whereIs = ([x, y]: readonly number[]) => `${metres(x)} from the left wall and ${metres(y)} from the entrance`;
const metres = (length: number) => `${length.toFixed(2)} m`;
