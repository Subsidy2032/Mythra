"use client";

import { useCallback, useId, useLayoutEffect, useState, type RefObject } from "react";

import type { BoxPart, StagedPerson, StagingCamera, WallPicture } from "@/lib/api";
import { referenceUrl } from "@/lib/files";
import { sameValue } from "@/lib/same-value";
import type { Viewpoint } from "@/lib/stage-room";
import type { StageParts } from "@/lib/stage-scene";

import styles from "./room-view.module.css";
import { useDrawing } from "./use-drawing";

/** Nobody, and nothing, always the same ones, so an empty room isn't drawn again with the page. */
const NOBODY: StagedPerson[] = [];
const NOTHING: BoxPart[] = [];

/**
 * A location's set from outside, turned and zoomed by hand (src/lib/stage-room.ts, loaded as it's shown): the
 * room, with these people and placed props in it and this camera marked, if any (aspect: its picture's width over its
 * height). label: what a screen reader says it is. instead: what's said in its place where it can't be drawn. place:
 * where it's seen from, which the page keeps, so it's seen from there when it's opened again. The parts come anew with
 * every refresh of the page, while something is being made: it's drawn again only once they say something else.
 */
export function RoomView({
  projectId,
  location,
  parts: given,
  people = NOBODY,
  props = NOTHING,
  camera = null,
  aspect = 1,
  label,
  instead,
  place,
}: {
  projectId: string;
  location: string;
  parts: StageParts;
  people?: StagedPerson[];
  props?: BoxPart[];
  camera?: StagingCamera | null;
  aspect?: number;
  label: string;
  instead: string;
  place: RefObject<Viewpoint | null>;
}) {
  const name = useId();
  const [parts, setParts] = useState(given);
  if (!sameValue(parts, given)) setParts(given);
  const load = useCallback(async () => {
    const { openRoom } = await import("@/lib/stage-room");
    const urlOf = (part: WallPicture) => referenceUrl(projectId, "location", location, part.take, part.image);
    return (canvas: HTMLCanvasElement, lost: (lost: boolean) => void) => {
      // What the keyboard goes to, and what a press gives the wheel to.
      canvas.tabIndex = 0;
      canvas.setAttribute("role", "img");
      canvas.setAttribute("aria-labelledby", name);
      return openRoom(canvas, parts, urlOf, { lost, colour: getComputedStyle(canvas).color, place });
    };
  }, [projectId, location, parts, name, place]);
  const { frame, drawing, state } = useDrawing(load);
  // Before it's given its size, which draws it at once.
  useLayoutEffect(() => drawing?.show(people, props), [drawing, people, props]);
  useLayoutEffect(() => drawing?.mark(camera, aspect), [drawing, camera, aspect]);

  return (
    <div className={styles.room} data-theme="dark" data-live={state === "live"} data-testid="room-view">
      <span id={name} hidden>
        {label}
      </span>
      <div ref={frame} className={styles.frame} />
      {state === "live" && (
        <button type="button" onClick={() => drawing?.startAgain()}>
          Start view
        </button>
      )}
      {state === "none" && <p role="status">{instead}</p>}
    </div>
  );
}
