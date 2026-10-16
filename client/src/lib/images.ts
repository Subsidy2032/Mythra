import "server-only";

import sharp from "sharp";

/** The upload isn't an image sharp can read. */
export class InvalidImageError extends Error {}

/**
 * The image as PNG, which is how the API stores reference images (whatever is uploaded is saved as .png).
 * Turned upright first, as phone photos are often stored sideways with an EXIF orientation.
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
