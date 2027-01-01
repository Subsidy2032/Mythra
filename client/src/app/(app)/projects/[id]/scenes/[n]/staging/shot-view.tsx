"use client";

import { useCallback, useLayoutEffect } from "react";

import type { BoxPart, StagedPerson, StagingCamera, StagingParts, WallPicture } from "@/lib/api";
import { referenceUrl, shotViewUrl, viewVersion } from "@/lib/files";

import { useDrawing } from "../../../use-drawing";
import styles from "./staging.module.css";

/**
 * What a shot's camera sees, drawn in the browser from the staging's parts (src/lib/stage-scene.ts, loaded as it's
 * shown) and again as the camera moves, or someone in the shot (people) or a placed prop (props). aspect: the picture's
 * width over its height. Where it can't be drawn (no WebGL, or the browser took the drawing away), it's the server's
 * picture of the staging as it's saved, and says so, until the drawing is back.
 */
export function ShotView({
  projectId,
  scene,
  shot,
  label,
  location,
  parts,
  people,
  props,
  camera,
  aspect,
}: {
  projectId: string;
  scene: number;
  shot: string;
  label: string;
  location: string;
  parts: StagingParts;
  people: StagedPerson[];
  props: BoxPart[];
  camera: StagingCamera;
  aspect: number;
}) {
  const load = useCallback(async () => {
    const { openStage } = await import("@/lib/stage-scene");
    const urlOf = (part: WallPicture) => referenceUrl(projectId, "location", location, part.take, part.image);
    return (canvas: HTMLCanvasElement, lost: (lost: boolean) => void) => openStage(canvas, parts, urlOf, lost);
  }, [projectId, location, parts]);
  const { frame, drawing, state } = useDrawing(load);
  // Before it's given its size, which draws it at once.
  useLayoutEffect(() => drawing?.show(people, props), [drawing, people, props]);
  useLayoutEffect(() => drawing?.aim(camera), [drawing, camera]);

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
          <img src={shotViewUrl(projectId, scene, shot, viewVersion(location, null, parts.take))} alt="" />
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
