"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

import { Icon } from "@/components/icon";
import type { StagedPerson, StagingCamera, StagingParts } from "@/lib/api";
import {
  cameraMoved,
  dragged,
  footprints,
  HANDLE,
  handlesAt,
  lookMoved,
  MARGIN,
  nameWidth,
  namesAt,
  onPlan,
  planSize,
  sight,
  type Area,
  type Name,
} from "@/lib/staging";

import styles from "./staging.module.css";

/** How far an arrow key moves a handle, in metres, and with Shift. */
const STEP = 0.1;
const FAR = 0.5;
/** How many pixels a press may slip and still be no drag. */
const SLIP = 3;
/** How large something in the set has to be shown to be named, in square pixels. */
const NAMED = 700;

type End = "position" | "look_at";
/** A handle that's held: by which pointer, from where, and the camera as it was; drags: whether it's been moved yet. */
type Held = {
  end: End;
  pointer: number;
  x: number;
  y: number;
  from: StagingCamera;
  width: number;
  height: number;
  gesture: string;
  drags: boolean;
};

/**
 * A shot on its set's floor, seen from above with the back wall at the top: what's in the set, who's in the shot, what
 * the camera sees, and two handles, which are dragged or moved with the arrow keys: the camera, which goes on looking
 * at the same point, and that point. aspect: the picture's width over its height. onChange: gesture names the drag or
 * the run of keys that moved it, whose changes undo as one.
 */
export function Plan({
  parts,
  people,
  camera,
  aspect,
  onChange,
}: {
  parts: StagingParts;
  people: StagedPerson[];
  camera: StagingCamera;
  aspect: number;
  onChange: (camera: StagingCamera, gesture: string) => void;
}) {
  const plan = useRef<HTMLDivElement>(null);
  const held = useRef<Held | null>(null);
  // When a handle was last taken by the keyboard: its arrow keys from then on undo as one.
  const focused = useRef(0);
  const floor = useId();
  const [shown, setShown] = useState(0);
  useEffect(() => {
    if (!plan.current) return;
    const observer = new ResizeObserver(([{ contentRect }]) => setShown(contentRect.width));
    observer.observe(plan.current);
    return () => observer.disconnect();
  }, []);

  const { size: room } = parts.room;
  const [width, height] = planSize(room);
  // Pixels to a metre; until the plan is measured, what goes by it isn't shown, and the handles are where they belong.
  const scale = shown / width;
  const at = (spot: readonly number[]): [number, number] => onPlan(room, spot);
  const inPixels = (spot: readonly number[]) => at(spot).map((each) => each * scale) as [number, number];
  const size: [number, number] = [shown, height * scale];
  const shapes = footprints(parts.parts);
  const seen = sight(camera, aspect, Math.hypot(room[0], room[1]));
  const handles = handlesAt(inPixels(camera.position), inPixels(camera.look_at), size);
  // People are shown life-size, but never too small to see.
  const radius = Math.max(0.22, scale ? 7 / scale : 0);

  const dot = (person: StagedPerson): Area => [...inPixels(person.position), radius * 2 * scale, radius * 2 * scale];
  const handle = (spot: [number, number]): Area => [...spot, HANDLE - 8, HANDLE - 8];
  const names = namesAt(
    [
      ...people.map((person, index): Name => {
        const [x, y, across] = dot(person);
        const beside = across / 2 + nameWidth(person.name) / 2 + 2;
        // Behind them first, so it isn't over the side they face.
        const behind = (across / 2 + 11) * (Math.cos((person.facing * Math.PI) / 180) < 0 ? -1 : 1);
        const at: Name["at"] = [[x, y + behind], [x, y - behind], [x + beside, y], [x - beside, y]];
        return { key: `person-${index}`, text: person.name, at };
      }),
      ...named(shapes, scale).map((shape): Name => ({ key: shape.name, text: shape.name, at: [inPixels(shape.center)] })),
    ],
    [handle(handles.camera), handle(handles.look), ...people.map(dot)],
    size,
  );

  function take(end: End, event: PointerEvent<HTMLButtonElement>) {
    // One at a time, though two fingers could take both.
    if (!plan.current || event.button !== 0 || held.current) return;
    const { width, height } = plan.current.getBoundingClientRect();
    const gesture = `${end}-${event.timeStamp}`;
    const { pointerId: pointer, clientX: x, clientY: y } = event;
    held.current = { end, pointer, x, y, from: camera, width, height, gesture, drags: false };
    event.currentTarget.setPointerCapture(event.pointerId);
    // Not every browser gives a pressed button the focus, which the arrow keys go by.
    event.currentTarget.focus();
  }

  function follow(event: PointerEvent<HTMLButtonElement>) {
    const hold = held.current;
    if (hold?.pointer !== event.pointerId) return;
    const [dx, dy] = [event.clientX - hold.x, event.clientY - hold.y];
    hold.drags ||= Math.hypot(dx, dy) > SLIP;
    // From where the drag began, so rounding doesn't add up.
    if (hold.drags) move(hold.end, hold.from, dragged(room, dx / hold.width, dy / hold.height), hold.gesture);
  }

  function letGo(event: PointerEvent<HTMLButtonElement>) {
    if (held.current?.pointer === event.pointerId) held.current = null;
  }

  function key(end: End, event: KeyboardEvent<HTMLButtonElement>) {
    const by = event.shiftKey ? FAR : STEP;
    const ways: Record<string, [number, number]> = {
      ArrowLeft: [-by, 0],
      ArrowRight: [by, 0],
      ArrowUp: [0, by],
      ArrowDown: [0, -by],
    };
    const way = ways[event.key];
    if (!way) return;
    event.preventDefault();
    move(end, camera, way, `${end}-keys-${focused.current}`);
  }

  function move(end: End, from: StagingCamera, by: [number, number], gesture: string) {
    const moved = end === "position" ? cameraMoved(from, by, room) : lookMoved(from, by, room);
    if (moved) onChange(moved, gesture);
  }

  const grip = (end: End, label: string, spot: [number, number]) => {
    const [x, y] = at(camera[end]);
    const place = scale ? { left: spot[0], top: spot[1] } : { left: `${(x / width) * 100}%`, top: `${(y / height) * 100}%` };
    return (
      <button
        type="button"
        className={`${styles.handle} ${end === "position" ? styles.camera : styles.look}`}
        style={place}
        aria-label={`${label}, ${metres(camera[end][0])} from the left wall and ${metres(camera[end][1])} from the entrance`}
        onPointerDown={(event) => take(end, event)}
        onPointerMove={follow}
        onPointerUp={letGo}
        onPointerCancel={letGo}
        onFocus={(event) => (focused.current = event.timeStamp)}
        onKeyDown={(event) => key(end, event)}
      >
        <span>{end === "position" && <Icon name="video" size={16} />}</span>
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
  // A line from a handle to where it stands for, seen while the two are apart.
  const tether = (end: End, spot: [number, number]) => {
    const [x, y] = at(camera[end]);
    return scale > 0 && <line x1={x} y1={y} x2={spot[0] / scale} y2={spot[1] / scale} className={styles.tether} />;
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
      >
        <svg viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
          <clipPath id={floor}>
            <rect x={MARGIN} y={MARGIN} width={room[0]} height={room[1]} />
          </clipPath>
          <rect x={MARGIN} y={MARGIN} width={room[0]} height={room[1]} fill={parts.room.floor} stroke={parts.room.walls} className={styles.walls} />
          <g clipPath={`url(#${floor})`}>
            {shapes.map(({ kind, center, size: [across, deep], turn, colour, hangs }, index) => {
              const [x, y] = at(center);
              const look = hangs ? { fill: "none", stroke: colour } : { fill: colour, stroke: parts.look.edges.colour };
              const className = hangs ? styles.hanging : styles.shape;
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
              <g key={index} transform={`translate(${x} ${y}) rotate(${person.facing})`} fill={person.colour} className={styles.person}>
                <path d={`M ${-radius * 0.6} ${-radius * 0.6} L 0 ${-radius * 1.7} L ${radius * 0.6} ${-radius * 0.6} Z`} />
                <circle r={radius} />
              </g>
            );
          })}
          {tether("position", handles.camera)}
          {tether("look_at", handles.look)}
        </svg>
        {people.map((person, index) => nameTag(`person-${index}`, person.name))}
        {named(shapes, scale).map(({ name }) => nameTag(name, name))}
        {grip("look_at", "The point it looks at", handles.look)}
        {grip("position", "The camera", handles.camera)}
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

const metres = (length: number) => `${length.toFixed(2)} m`;
