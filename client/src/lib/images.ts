import "server-only";

import sharp from "sharp";

/** The upload isn't an image sharp can read. */
export class InvalidImageError extends Error {}

/**
 * The image as PNG, which is how the API keeps images (it would convert a JPEG or WebP itself, but not every format
 * sharp reads). Turned upright first, as phone photos are often stored sideways with an EXIF orientation.
 */
export async function toPng(image: Blob): Promise<Uint8Array> {
  try {
    return await sharp(Buffer.from(await image.arrayBuffer()))
      .rotate()
      .png()
      .toBuffer();
  } catch (error) {
    throw new InvalidImageError(String(error));
  }
}
