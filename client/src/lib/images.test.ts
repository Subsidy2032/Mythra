import sharp from "sharp";
import { expect, it } from "vitest";

import { InvalidImageError, toPng } from "@/lib/images";
import { imageFile, isPng } from "@/test/images";

it.each(["png", "jpeg", "webp"] as const)("converts %s to PNG, keeping its size", async (format) => {
  const png = await toPng(await imageFile(`photo.${format}`, format, { width: 6, height: 3 }));
  expect(isPng(png)).toBe(true);
  expect(await sharp(png).metadata()).toMatchObject({ format: "png", width: 6, height: 3 });
});

it("turns photos upright using their EXIF orientation", async () => {
  // Orientation 6: stored landscape, shown rotated a quarter turn, so portrait.
  const sideways = await sharp({ create: { width: 6, height: 3, channels: 3, background: "#000" } })
    .jpeg()
    .withMetadata({ orientation: 6 })
    .toBuffer();
  const png = await toPng(new Blob([new Uint8Array(sideways)]));
  expect(await sharp(png).metadata()).toMatchObject({ width: 3, height: 6 });
});

it("refuses files that aren't images", async () => {
  await expect(toPng(new Blob(["not an image"]))).rejects.toBeInstanceOf(InvalidImageError);
});
