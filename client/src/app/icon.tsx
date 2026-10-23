import { ImageResponse } from "next/og";

import { AppIcon } from "@/components/app-icon";

// The browser tab's icon, drawn once at build time.
export const size = { width: 64, height: 64 };
export const contentType = "image/png";

export default function Icon() {
  return new ImageResponse(<AppIcon size={size.width} />, size);
}
