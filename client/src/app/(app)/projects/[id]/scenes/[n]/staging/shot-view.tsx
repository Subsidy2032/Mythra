"use client";

import { useEffect, useRef, useState } from "react";

import type { StagingCamera, StagingParts, WallPicture } from "@/lib/api";
import { referenceUrl, shotViewUrl } from "@/lib/files";
import type { Stage } from "@/lib/stage-scene";

import styles from "./staging.module.css";

/**
 * What a shot's camera sees, drawn in the browser from the staging's parts (src/lib/stage-scene.ts, loaded here and
 * nowhere else) and again as the camera moves. aspect: the picture's width over its height. Where it can't be drawn (no
 * WebGL, or the browser took the drawing away), it's the server's picture of the staging as it's saved, and says so,
 * until the drawing is back.
 */
export function ShotView({
  projectId,
  scene,
  shot,
  label,
  location,
  parts,
  camera,
  aspect,
}: {
  projectId: string;
  scene: number;
  shot: string;
  label: string;
  location: string;
  parts: StagingParts;
  camera: StagingCamera;
  aspect: number;
}) {
  const frame = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"loading" | "live" | "none">("loading");
  // The stage, with the parts it was opened with: until those of a newer staging are there, nothing is asked of it.
  const [open, setOpen] = useState<{ stage: Stage; parts: StagingParts } | null>(null);
  const [size, setSize] = useState<[number, number]>([0, 0]);

  useEffect(() => {
    const around = frame.current;
    if (!around) return;
    let over = false;
    let stage: Stage | null = null;
    // Made anew each time: a stage gives its canvas up for good, and in development React runs every effect twice.
    const canvas = document.createElement("canvas");
    around.append(canvas);
    const urlOf = (part: WallPicture) => referenceUrl(projectId, "location", location, part.take, part.image);
    import("@/lib/stage-scene")
      .then(({ openStage }) => {
        if (over) return;
        stage = openStage(canvas, parts, urlOf, (lost) => setState(lost ? "none" : "live"));
        if (stage) setOpen({ stage, parts });
        setState(stage ? "live" : "none");
      })
      .catch(() => {
        if (!over) setState("none");
      });
    const observer = new ResizeObserver(([{ contentRect }]) => setSize([contentRect.width, contentRect.height]));
    observer.observe(around);
    return () => {
      over = true;
      observer.disconnect();
      stage?.dispose();
      canvas.remove();
      setOpen(null);
      setState("loading");
    };
  }, [projectId, location, parts]);

  const stage = open?.parts === parts ? open.stage : null;
  useEffect(() => stage?.show(parts.shots[shot] ?? []), [stage, parts, shot]);
  useEffect(() => stage?.aim(camera), [stage, camera]);
  // After the camera is aimed, since it draws at once.
  useEffect(() => stage?.resize(...size), [stage, size]);

  return (
    <div className={styles.view}>
      <div
        className={styles.picture}
        style={{ "--aspect": aspect } as React.CSSProperties}
        role="img"
        aria-label={state === "none" ? `What ${label}'s camera sees, as it's saved` : `What ${label}'s camera sees`}
        data-live={state === "live"}
        data-testid="shot-view"
      >
        <div ref={frame} />
        {state === "none" && (
          // eslint-disable-next-line @next/next/no-img-element -- served by /files; next/image can't optimize it
          <img src={shotViewUrl(projectId, scene, shot, parts.take)} alt="" />
        )}
      </div>
      {state === "none" && (
        <p role="status">
          The live view can&apos;t be drawn in this browser, so this is {label} as it&apos;s saved. What you change here
          shows in it once it&apos;s saved.
        </p>
      )}
    </div>
  );
}
