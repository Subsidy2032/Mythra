import { REFERENCE_STEP, type LocationSet, type SlotStatus, type Take, type Target } from "@/lib/api";
import { outputKey } from "@/lib/scene-board";

/** One of a place's reference images that its set is seen beside, from where the image's camera stood. */
export type SetPicture = {
  // By ID, as the set has it: "main" for the main one.
  image: string;
  at: Target;
  // The output it is, as outputKey names it.
  key: string;
  // Its take in use, and the one the set was made from when that's another.
  take: number;
  madeFrom: number | null;
  // What the set looks like from there goes by: the set's take, the image's (for its shape), and those of the images
  // that the signs on the walls are cut out of, which may be others.
  version: string;
};

/** The reference images a set's take says the camera's place of, and that have a take in use (statuses), in its order. */
export function setPictures(take: Take | undefined, target: Target, statuses: SlotStatus[]): SetPicture[] {
  const set = take?.content as Partial<LocationSet> | null | undefined;
  if (!take || !set) return [];
  const imageOf = (image: string) => {
    const at: Target = { ...target, image: image === "main" ? null : image };
    const key = outputKey({ step: REFERENCE_STEP, target: at });
    return { at, key, inUse: statuses.find((each) => outputKey(each) === key)?.selected ?? null };
  };
  const signs = [...new Set(set.signs?.map(({ image }) => image))].map((image) => imageOf(image).inUse ?? 0);
  return [...new Set(set.cameras?.map(({ image }) => image))].flatMap((image) => {
    const { at, key, inUse } = imageOf(image);
    if (inUse === null) return [];
    const madeFrom = take.inputs?.find(({ output }) => output === key)?.take ?? inUse;
    const version = [take.number, inUse, ...signs].join("-");
    return [{ image, at, key, take: inUse, madeFrom: madeFrom === inUse ? null : madeFrom, version }];
  });
}
