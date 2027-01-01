"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type MouseEvent, type PointerEvent } from "react";

import { Icon } from "@/components/icon";
import type { BoxPart, Spot, StagedPerson, StagingCamera, StagingParts } from "@/lib/api";
import { heading } from "@/lib/staged-people";
import { keysOf, propKey } from "@/lib/staged-things";
import {
  beyond,
  cameraMoved,
  dragged,
  footprints,
  HANDLE,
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
  type Name,
  type Thing,
} from "@/lib/staging";

import styles from "./staging.module.css";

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
  camera: StagingCamera;
  spot: Spot;
  handles: [[number, number], [number, number]];
  width: number;
  height: number;
  gesture: string;
  drags: boolean;
};

/**
 * A shot on its set's floor, seen from above with the back wall at the top: what's in the set, the placed props, who's
 * in the shot, and what the camera sees. What's chosen, the camera or one of things, has two handles, which are dragged
 * or moved with the arrow keys: the camera, which goes on looking at the same point, and that point; or the spot of
 * someone or of a prop, and one that turns them. Nothing else has any, since people stand closer together than a finger
 * can tell apart, and the point a camera looks at is often on one of them. A press on something else chooses it, and a
 * mouse can drag it at once; a finger scrolls the page until it's on a handle. aspect: the picture's width over its
 * height. gesture names the drag or the run of keys that moved something, whose changes undo as one.
 */
export function Plan({
  parts,
  people,
  props,
  camera,
  aspect,
  things,
  chosen,
  onChoose,
  onCamera,
  onMove,
  onTurn,
}: {
  parts: StagingParts;
  people: StagedPerson[];
  props: BoxPart[];
  camera: StagingCamera;
  aspect: number;
  things: Thing[];
  chosen: string;
  onChoose: (key: string) => void;
  onCamera: (camera: StagingCamera, gesture: string) => void;
  onMove: (key: string, to: Spot, gesture: string) => void;
  onTurn: (key: string, degrees: number, gesture: string) => void;
}) {
  const plan = useRef<HTMLDivElement>(null);
  const held = useRef<Held | null>(null);
  // The click that's still to come has been dealt with: it ends a drag, or the press has chosen something.
  const spent = useRef(false);
  // The press gave a handle the focus, which its arrow keys go by: it's only about that one.
  const taken = useRef(false);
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
    if (held.current && held.current.key !== chosen) held.current = null;
  }, [chosen]);

  const { size: room } = parts.room;
  const [width, height] = planSize(room);
  // Pixels to a metre; until the plan is measured, what goes by it isn't shown, and the handles are where they belong.
  const scale = shown / width;
  const at = (spot: readonly number[]): [number, number] => onPlan(room, spot);
  const inPixels = (spot: readonly number[]) => at(spot).map((each) => each * scale) as [number, number];
  const size: [number, number] = [shown, height * scale];
  const ownParts = ofSet(parts.parts);
  const shapes = footprints([...ownParts, ...props]);
  const seen = sight(camera, aspect, Math.hypot(room[0], room[1]));
  const thing = things.find((each) => each.key === chosen);
  const [first, second] = thing
    ? handlesAt(inPixels(thing.at), ahead(inPixels(thing.at), thing.turn), size)
    : handlesAt(inPixels(camera.position), inPixels(camera.look_at), size);
  // Where a press means something: people, and then props, before the camera's, which are often right on one. What's
  // chosen is where its handles are shown.
  const places: Place[] = [
    ...things.flatMap((each): Place[] =>
      each === thing
        ? [{ key: each.key, end: "spot", at: first }, { key: each.key, end: "turn", at: second }]
        : [{ key: each.key, end: "spot", at: inPixels(each.at) }],
    ),
    { key: CAMERA, end: "position", at: thing ? inPixels(camera.position) : first },
    { key: CAMERA, end: "look_at", at: thing ? inPixels(camera.look_at) : second },
  ];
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
      square(first, HANDLE - 8),
      square(second, HANDLE - 8),
      ...people.map(dot),
      ...props.map(({ center, size }) => square(inPixels(center), Math.min(size[0], size[1]) * scale)),
      ...(thing ? [square(inPixels(camera.position), MARK), square(inPixels(camera.look_at), MARK)] : []),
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
    held.current = { key, end, pointer, x, y, camera, spot, handles: [first, second], width, height, gesture, drags: false };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function follow(event: PointerEvent) {
    const hold = held.current;
    if (hold?.pointer !== event.pointerId) return;
    const [dx, dy] = [event.clientX - hold.x, event.clientY - hold.y];
    hold.drags ||= Math.hypot(dx, dy) > SLIP;
    if (!hold.drags) return;
    if (hold.end === "turn") {
      const [from, to] = hold.handles;
      return onTurn(hold.key, headingTo(from, [to[0] + dx, to[1] + dy]), hold.gesture);
    }
    // From where the drag began, so rounding doesn't add up.
    move(hold.key, hold.end, hold, dragged(room, dx / hold.width, dy / hold.height), hold.gesture);
  }

  function letGo(event: PointerEvent) {
    if (held.current?.pointer !== event.pointerId) return;
    spent.current ||= held.current.drags;
    held.current = null;
  }

  /** What's under the pointer. */
  function under(event: MouseEvent, chosen: string): Place | null {
    const { left, top } = plan.current!.getBoundingClientRect();
    const press = [event.clientX - left, event.clientY - top];
    const spot = offPlan(room, press.map((each) => each / scale));
    // How far it is from what's drawn of something, which can be larger than a finger.
    const from = ({ at, turn, size }: Thing) =>
      beyond({ kind: size ? "box" : "cylinder", center: at, size: size ?? [radius * 2, radius * 2], turn }, spot) * scale;
    const outlines = new Map(things.map((each) => [each.key, from(each)]));
    const drawn = places.map((each) => (each.end === "spot" ? { ...each, beyond: outlines.get(each.key) } : each));
    return pressedAt(press, drawn, chosen);
  }

  /** A mouse takes hold of what it presses, whatever was chosen. A finger may be about to scroll the page. */
  function press(event: PointerEvent<HTMLDivElement>) {
    spent.current = false;
    // A handle hears it first.
    if (!held.current) taken.current = false;
    if (event.pointerType !== "mouse" || event.button !== 0 || held.current) return;
    const place = under(event, "");
    if (!place) return;
    // By what's drawn of it too, which can be larger than its handle. A click still gets to what's under it.
    if (place.key === chosen) return place.end === "spot" ? hold(place, event) : undefined;
    hold(place, event);
    choose(place);
    spent.current = true;
  }

  function click(event: MouseEvent) {
    // A key's click, on a handle, is nowhere on the plan.
    if (spent.current || taken.current || event.detail === 0) return;
    const place = under(event, chosen);
    if (place && place.key !== chosen) choose(place);
  }

  function choose({ key, end }: Place) {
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
    if (end === "turn") onTurn(chosen, thing!.turn + (way[0] + way[1]) * (event.shiftKey ? FAR_ROUND : TURN), gesture);
    else {
      const by = event.shiftKey ? FAR : STEP;
      move(chosen, end, { camera, spot: thing?.at ?? [0, 0] }, [way[0] * by, way[1] * by], gesture);
    }
  }

  function move(key: string, end: End, from: Pick<Held, "camera" | "spot">, by: [number, number], gesture: string) {
    if (end === "spot") return onMove(key, [from.spot[0] + by[0], from.spot[1] + by[1]], gesture);
    const moved = end === "position" ? cameraMoved(from.camera, by, room) : lookMoved(from.camera, by, room);
    if (moved) onCamera(moved, gesture);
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
            {shapes.map(({ kind, center, size: [across, deep], turn, colour, hangs, prop }, index) => {
              const [x, y] = at(center);
              const look = hangs ? { fill: "none", stroke: colour } : { fill: colour, stroke: parts.look.edges.colour };
              const className = `${hangs ? styles.hanging : styles.shape} ${prop === null ? "" : styles.pressable}`;
              return kind === "cylinder" ? (
                <circle key={index} cx={x} cy={y} r={across / 2} className={className} {...look} />
              ) : (
                <rect
                  key={index}
                  x={x - across / 2}
                  y={y - deep / 2}
                  width={across}
                  height={deep}
                  // The plan is the right way up, so a turn is clockwise on it as it is in the set.
                  transform={`rotate(${turn} ${x} ${y})`}
                  className={className}
                  {...look}
                />
              );
            })}
            {seen && <polygon points={points(seen)} className={styles.sight} />}
          </g>
          {parts.parts.map((part, index) => {
            if (part.kind !== "picture") return null;
            const [along, half] = [part.across, part.size[0] / 2];
            const ends = [-half, half].map((to) => part.center.map((each, axis) => each + to * along[axis]));
            return <polyline key={index} points={points(ends)} className={styles.sign} />;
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
          {thing && mark(camera.look_at, styles.lookMark)}
          {thing && mark(camera.position, styles.cameraMark)}
          {scale > 0 && line(at(thing ? thing.at : camera.position), shownAt(first))}
          {scale > 0 && line(thing ? shownAt(first) : at(camera.look_at), shownAt(second))}
        </svg>
        {people.map((person, index) => nameTag(keys[index], person.name))}
        {props.map((prop, index) => nameTag(propKey(index), prop.name))}
        {furniture.map(({ name }) => nameTag(name, name))}
        {thing ? (
          <>
            {grip("spot", `${thing.name}, ${whereIs(thing.at)}`, first, thing.at)}
            {grip("turn", `The way ${facing(thing)}, ${Math.round(heading(thing.turn))}° clockwise from the back wall`, second, thing.at)}
          </>
        ) : (
          <>
            {grip("look_at", `The point it looks at, ${whereIs(camera.look_at)}`, second, camera.look_at)}
            {grip("position", `The camera, ${whereIs(camera.position)}`, first, camera.position)}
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
