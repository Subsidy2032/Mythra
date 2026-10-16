import sharp from "sharp";

/** A tiny, solid-colour image file, made fresh so tests don't depend on binary fixtures. */
export async function imageFile(
  name: string,
  format: "png" | "jpeg" | "webp",
  { width = 4, height = 4 }: { width?: number; height?: number } = {},
): Promise<File> {
  const data = await sharp({ create: { width, height, channels: 3, background: "#c03030" } })
    .toFormat(format)
    .toBuffer();
  return new File([new Uint8Array(data)], name, { type: `image/${format}` });
}

const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];

export function isPng(data: Uint8Array): boolean {
  return PNG_SIGNATURE.every((byte, index) => data[index] === byte);
}
