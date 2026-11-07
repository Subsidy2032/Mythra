/** Where a click on an image falls, as fractions of its width and height from its top left. */
export type Point = { x: number; y: number };

/**
 * The point a click at (clientX, clientY) marks on an image shown in box (its getBoundingClientRect()), kept inside
 * the image and rounded to 4 decimals (a tenth of a pixel on a 1536-pixel keyframe).
 */
export function pointIn(box: { left: number; top: number; width: number; height: number }, clientX: number, clientY: number): Point {
  const fraction = (offset: number, size: number) => Math.round(Math.min(Math.max(offset / size, 0), 1) * 10_000) / 10_000;
  return { x: fraction(clientX - box.left, box.width), y: fraction(clientY - box.top, box.height) };
}
