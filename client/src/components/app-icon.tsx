import { ICONS } from "./icon";

// The same in either theme, like any logo.
const TILE = "linear-gradient(135deg, #f5b544, #e0962a)";
const INK = "#1a1206";

/**
 * Mythra's mark: the film strip, dark on an amber tile. It's drawn in the app bar and as the app's icon
 * (app/icon.tsx, app/apple-icon.tsx), so its styles are inline: the icons are rendered without CSS. square: without
 * rounded corners, for platforms that round the icon themselves.
 */
export function AppIcon({ size, square = false }: { size: number; square?: boolean }) {
  return (
    <div
      aria-hidden
      style={{
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        flex: "none",
        width: size,
        height: size,
        background: TILE,
        borderRadius: square ? 0 : size * 0.28,
      }}
    >
      <svg
        width={size * 0.6}
        height={size * 0.6}
        viewBox="0 0 24 24"
        fill="none"
        stroke={INK}
        strokeWidth={2.25}
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d={ICONS.logo} />
      </svg>
    </div>
  );
}
