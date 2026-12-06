import { deflateSync } from "node:zlib";

import { expect, test } from "@playwright/test";

import { apiState, openScene, produceScene, project, resetApi } from "./helpers";

test.beforeEach(async ({ request }) => {
  await resetApi(request);
});

/** A PNG of width by height whose left half is opaque orange and whose right half is transparent. */
function halfLogo(width: number, height: number): Buffer {
  const rows = Buffer.alloc((width * 4 + 1) * height);
  for (let y = 0; y < height; y += 1) {
    const row = y * (width * 4 + 1);
    for (let x = 0; x < width / 2; x += 1) rows.set([240, 120, 20, 255], row + 1 + x * 4);
  }
  const chunk = (type: string, data: Buffer) => {
    const length = Buffer.alloc(4);
    length.writeUInt32BE(data.length);
    const body = Buffer.concat([Buffer.from(type), data]);
    const crc = Buffer.alloc(4);
    crc.writeUInt32BE(crc32(body));
    return Buffer.concat([length, body, crc]);
  };
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header.set([8, 6, 0, 0, 0], 8);
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    chunk("IHDR", header),
    chunk("IDAT", deflateSync(rows)),
    chunk("IEND", Buffer.alloc(0)),
  ]);
}

function crc32(data: Buffer): number {
  let crc = 0xffffffff;
  for (const byte of data) {
    crc ^= byte;
    for (let bit = 0; bit < 8; bit += 1) crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
  }
  return (crc ^ 0xffffffff) >>> 0;
}

test("a graphic uploaded to the project ends a scene, over the end of its picture and held after it", async ({ page, request }) => {
  const call = await project(request, { scripted: true });
  await produceScene(call, request);
  await openScene(page);

  // The project's graphics: one uploaded, shown with its size.
  await page.goto("/projects/night-signal");
  const graphics = page.getByRole("region", { name: "Graphics" });
  await expect(graphics).toContainText("No graphics yet");
  await graphics.locator('input[type="file"]').setInputFiles({ name: "fizz-logo.png", mimeType: "image/png", buffer: halfLogo(64, 32) });
  await expect(graphics.getByRole("listitem")).toContainText("fizz logo64 × 32");
  await page.screenshot({ path: "test-results/end-card-graphics.png", fullPage: true });

  // The scene ends on it: a second over the last shot, then held 3 s over white.
  await page.goto("/projects/night-signal/scenes/1?edit=scene");
  const editor = page.getByRole("dialog", { name: "Scene 1", exact: true });
  await editor.getByRole("button", { name: "Add an end card…" }).click();
  const card = editor.getByRole("region", { name: "End card" });
  await card.getByLabel("Graphic").selectOption("fizz_logo");
  await card.getByLabel("Over the picture").fill("1");
  await card.getByLabel("Background").fill("#ffffff");
  await card.getByLabel("Size").fill("50");
  await card.getByRole("radio", { name: "Bottom right" }).check();
  const timeline = editor.getByRole("group", { name: "Timeline" });
  await expect(timeline.getByRole("button", { name: "End card: from 7 s to 11 s" })).toBeVisible();
  await expect(editor.getByLabel("Time", { exact: true })).toHaveText("0:00.0 / 0:11.0");

  // At 9.5 s the preview shows the card over its background.
  const ruler = timeline.getByRole("slider", { name: "Playhead" });
  await ruler.focus();
  await ruler.press("End");
  for (let step = 0; step < 15; step += 1) await ruler.press("ArrowLeft");
  await expect(editor.getByLabel("Time", { exact: true })).toHaveText("0:09.5 / 0:11.0");
  const stage = editor.getByLabel("Picture", { exact: true });
  await expect(stage.locator('[data-card="graphic"]')).toHaveCSS("opacity", "1");
  await expect(stage.locator('[data-card="background"]')).toHaveCSS("opacity", "1");
  await stage.screenshot({ path: "test-results/end-card-preview.png" });
  await page.screenshot({ path: "test-results/end-card-editor.png" });

  // Back to the scene's own values, which now offer the card again.
  await card.getByRole("button", { name: "← How the scene opens and ends" }).click();
  const scene = editor.getByRole("region", { name: "How the scene opens and ends" });
  await expect(scene.getByLabel("Fade out")).toHaveValue("1");
  // Already there, it offers no way back.
  await expect(scene.getByRole("button", { name: "← How the scene opens and ends" })).toHaveCount(0);
  await scene.getByRole("button", { name: "End card…" }).click();
  await expect(card.getByLabel("Over the picture")).toHaveValue("1");

  await editor.getByRole("button", { name: "Save", exact: true }).click();
  await expect(editor).toBeHidden();
  const saved = (await apiState(request)).scenes["night-signal"]["1"].editing.end_card;
  expect(saved).toEqual({
    graphic: "fizz_logo",
    over_seconds: 1,
    after_seconds: 3,
    fade_in_seconds: 0.5,
    fade_out_seconds: 0,
    size: 0.5,
    position: "bottom_right",
    background: "#ffffff",
  });
  await expect(page.getByText("Ends on fizz logo, over the last 1 s and held 3 s after.")).toBeVisible();
});
