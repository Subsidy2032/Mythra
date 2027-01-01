import { describe, expect, it } from "vitest";

import type { SlotStatus, Take, Target } from "@/lib/api";

import { setPictures } from "./set-pictures";

const at: Target = { scene: null, shot: null, effect: null, asset_kind: "location", asset_id: "bar", image: null };
const status = (image: string | null, selected: number | null) =>
  ({ step: "reference_image", target: { ...at, image }, selected }) as SlotStatus;
const key = (image?: string) => ["reference_image/location/bar", image].filter(Boolean).join("/");
const set = (inputs: Take["inputs"] = null) =>
  ({
    number: 3,
    content: {
      cameras: [{ image: "main" }, { image: "door" }, { image: "gone" }, { image: "door" }],
      signs: [{ image: "main" }, { image: "wall" }, { image: "main" }],
    },
    inputs,
  }) as unknown as Take;

describe("setPictures", () => {
  it("has each image with a take in use whose camera the set knows, once", () => {
    const statuses = [status(null, 1), status("door", 2), status("gone", null), status("wall", 1)];
    expect(setPictures(set(), at, statuses).map(({ image, key, take }) => [image, key, take])).toEqual([
      ["main", key(), 1],
      ["door", key("door"), 2],
    ]);
    expect(setPictures(undefined, at, statuses)).toEqual([]);
  });

  it("has a version of its own for every take that shows in it: the set's, the image's, and those its signs are cut from", () => {
    const seen = (main: number, door: number, wall: number | null) =>
      setPictures(set(), at, [status(null, main), status("door", door), status("wall", wall)]).map(({ version }) => version);
    expect(seen(1, 2, 1)).toEqual(["3-1-1-1", "3-2-1-1"]);
    // The door's picture shows the sign cut from the main image.
    expect(seen(4, 2, 1)).toEqual(["3-4-4-1", "3-2-4-1"]);
    expect(seen(1, 2, null)).toEqual(["3-1-1-0", "3-2-1-0"]);
  });

  it("says which take of an image the set was made from, when that isn't the one in use", () => {
    const statuses = [status(null, 2), status("door", 1)];
    const made = set([{ output: key(), take: 1 }, { output: key("door"), take: 1 }]);
    expect(setPictures(made, at, statuses).map(({ madeFrom }) => madeFrom)).toEqual([1, null]);
    // One changed by hand doesn't say.
    expect(setPictures(set(), at, statuses).map(({ madeFrom }) => madeFrom)).toEqual([null, null]);
  });
});
