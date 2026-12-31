"use client";

import { useEffect, useRef, useState, type RefObject } from "react";

/** What's drawn on a canvas, as src/lib/stage-scene.ts and stage-room.ts open it. */
type Drawn = { resize: (width: number, height: number) => void; dispose: () => void };

/**
 * A canvas in the page, as large as what it's in (frame), with a drawing on it for as long as it's there. load gets
 * what opens the drawing, which is loaded only then, and comes from useCallback: another one makes another drawing.
 * What it opens is told when the browser takes the drawing away and when it's back, and is null where there can't be
 * one. state: "none" while there's nothing to see of it. The drawing is given its size after the page's layout effects,
 * and draws at once, so what else it needs is best told to it in those.
 */
export function useDrawing<D extends Drawn>(
  load: () => Promise<(canvas: HTMLCanvasElement, lost: (lost: boolean) => void) => D | null>,
): { frame: RefObject<HTMLDivElement | null>; drawing: D | null; state: "loading" | "live" | "none" } {
  const frame = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"loading" | "live" | "none">("loading");
  // With what loaded it: until the drawing of another is there, nothing is asked of this one.
  const [opened, setOpened] = useState<{ drawing: D; by: typeof load } | null>(null);
  const [size, setSize] = useState<[number, number]>([0, 0]);

  useEffect(() => {
    const around = frame.current;
    if (!around) return;
    let over = false;
    let drawing: D | null = null;
    // Made anew each time: a drawing gives its canvas up for good, and in development React runs every effect twice.
    const canvas = document.createElement("canvas");
    around.append(canvas);
    load()
      .then((open) => {
        if (over) return;
        drawing = open(canvas, (lost) => setState(lost ? "none" : "live"));
        if (drawing) setOpened({ drawing, by: load });
        setState(drawing ? "live" : "none");
      })
      .catch(() => {
        if (!over) setState("none");
      });
    const observer = new ResizeObserver(([{ contentRect }]) => setSize([contentRect.width, contentRect.height]));
    observer.observe(around);
    return () => {
      over = true;
      observer.disconnect();
      drawing?.dispose();
      canvas.remove();
      setOpened(null);
      setState("loading");
    };
  }, [load]);

  const drawing = opened?.by === load ? opened.drawing : null;
  useEffect(() => drawing?.resize(...size), [drawing, size]);
  return { frame, drawing, state };
}
