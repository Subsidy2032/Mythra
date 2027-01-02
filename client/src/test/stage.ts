import { readFileSync } from "node:fs";

import type { BoxPart, LocationSet, Point, SetShape, SetSign, ShotStaging, Staging, StagingCamera, StagingParts } from "@/lib/api";

/** What the server draws of the shared scene from a camera (see server/tests/stage_scene.py). */
export type StageView = {
  name: string;
  shot: string;
  camera: StagingCamera;
  width: number;
  height: number;
  points: { at: Point; falls: [number, number] }[];
  rays: {
    pixel: [number, number];
    sees: string;
    distance: number;
    normal: Point;
    drawn: Point;
    spot?: [number, number];
  }[];
};

/** The staged scene that the server's drawing and the browser's are both held to: its parts, as the API gives them. */
export const STAGE: { inputs: { staging: Staging; set: LocationSet }; parts: StagingParts; views: StageView[] } = JSON.parse(
  // Read rather than imported: it's the server's, outside what the client is built from.
  readFileSync(new URL("../../../server/tests/stage_scene.json", import.meta.url), "utf8"),
);

/** The props placed in the shared scene, as the server draws them. */
export const PLACED: BoxPart[] = STAGE.parts.parts.flatMap((part) => (part.kind === "box" && part.prop !== null ? [part] : []));

/** The shared scene's staging, whole as the API gives it: the file leaves out what's a record's default. */
export const STAGING: Staging = (() => {
  const { staging } = STAGE.inputs;
  const placed = <T extends object>(each: T) => ({ facing: 0, pose: "standing", seat_height: 0, ...each });
  const shots = Object.entries(staging.shots).map(([id, shot]): [string, ShotStaging] => [
    id,
    { ...{ doing: {}, extras: "", add: "" }, ...shot, moved: (shot.moved ?? []).map(placed) },
  ]);
  return { ...staging, cast: staging.cast.map(placed), extras: staging.extras.map(placed), shots: Object.fromEntries(shots) };
})();

/** The shared scene's set, whole as the API gives it. */
export const SET: LocationSet = {
  ...STAGE.inputs.set,
  ...{ cameras: [], look: "" },
  shapes: STAGE.inputs.set.shapes.map((shape): SetShape => ({ ...{ turn: 0, glow: false }, ...shape })),
  signs: STAGE.inputs.set.signs.map((sign): SetSign => ({ ...{ image: "main", glow: false }, ...sign })),
};
