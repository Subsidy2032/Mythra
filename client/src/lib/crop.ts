import type { CropBox } from "./api";

/**
 * A cropped shot's keyframe is a piece of the keyframe of the shot it matches: a box at the project's aspect ratio,
 * kept as its left and top edges and its width, as fractions of that keyframe's width and height (CropBox). These say
 * how the box sits on the picture as the user moves it or resizes it, always inside it.
 *
 * picture: the picture's width over its height; aspect: the box's (the project's aspect ratio as a number).
 */

/** An aspect ratio such as "16:9" as a number, its width over its height; 16:9 for one that can't be read. */
export function aspectOf(ratio: string): number {
  const [across, down] = ratio.split(":").map(Number);
  return across > 0 && down > 0 ? across / down : 16 / 9;
}

/** The box's height as a fraction of the picture's height. */
export function heightOf(box: CropBox, picture: number, aspect: number): number {
  return (box.width * picture) / aspect;
}

/** The widest a box can be on the picture: as wide as it, unless that would make it taller than the picture. */
export function widest(picture: number, aspect: number): number {
  return Math.min(1, aspect / picture);
}

/** The box kept inside the picture: no wider than it fits, nor narrower than minWidth, and moved in from the edges. */
export function within(box: CropBox, picture: number, aspect: number, minWidth: number): CropBox {
  const width = clamp(box.width, Math.min(minWidth, widest(picture, aspect)), widest(picture, aspect));
  const height = heightOf({ ...box, width }, picture, aspect);
  return {
    x: round(clamp(box.x, 0, 1 - width)),
    y: round(clamp(box.y, 0, 1 - height)),
    width: round(width),
  };
}

/** The box moved by dx and dy (fractions of the picture's width and height), inside the picture. */
export function moved(box: CropBox, dx: number, dy: number, picture: number, aspect: number, minWidth: number): CropBox {
  return within({ ...box, x: box.x + dx, y: box.y + dy }, picture, aspect, minWidth);
}

/**
 * The box resized by dragging its bottom right corner by dx (a fraction of the picture's width), its top left corner
 * staying where it is: no narrower than minWidth, and only as big as fits below and right of that corner.
 */
export function resized(box: CropBox, dx: number, picture: number, aspect: number, minWidth: number): CropBox {
  const fits = Math.min(1 - box.x, ((1 - box.y) * aspect) / picture, widest(picture, aspect));
  const width = clamp(box.width + dx, Math.min(minWidth, fits), fits);
  return within({ ...box, width }, picture, aspect, minWidth);
}

/** A box where nothing places one: centred, half the picture wide (or as wide as fits). */
export function centred(picture: number, aspect: number): CropBox {
  const width = Math.min(0.5, widest(picture, aspect));
  const height = heightOf({ x: 0, y: 0, width }, picture, aspect);
  return { x: round((1 - width) / 2), y: round((1 - height) / 2), width: round(width) };
}

/** Whether two boxes are the same, to a tenth of a pixel on a 1536-pixel keyframe. */
export function sameBox(one: CropBox | null, other: CropBox | null): boolean {
  if (!one || !other) return one === other;
  return round(one.x) === round(other.x) && round(one.y) === round(other.y) && round(one.width) === round(other.width);
}

function clamp(value: number, low: number, high: number): number {
  return Math.min(Math.max(value, low), Math.max(low, high));
}

function round(value: number): number {
  return Math.round(value * 10_000) / 10_000;
}
