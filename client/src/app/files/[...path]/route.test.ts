import { beforeEach, expect, it, vi } from "vitest";

import { fetchProjectFile } from "@/lib/api";
import { SESSION_COOKIE } from "@/lib/session-cookie";
import { jar } from "@/test/next";

import { GET } from "./route";

vi.mock("next/headers", async () => (await import("@/test/next")).headersMock);
vi.mock("@/lib/api", () => ({ fetchProjectFile: vi.fn() }));

beforeEach(() => {
  jar.clear();
  jar.set(SESSION_COOKIE, "t1");
  vi.mocked(fetchProjectFile).mockReset();
  vi.mocked(fetchProjectFile).mockResolvedValue(new Response("file", { headers: { "Content-Type": "image/png" } }));
});

/** Asks the route for a URL under /files/, as the browser would. */
function get(url: string, headers: Record<string, string> = {}) {
  const { pathname } = new URL(url, "http://client.test");
  const path = pathname.split("/").slice(2).map(decodeURIComponent);
  return GET(new Request(new URL(url, "http://client.test"), { headers }), {
    params: Promise.resolve({ path }),
  } as Parameters<typeof GET>[1]);
}

it("passes on the files of a project, with IDs that have hyphens", async () => {
  const response = await get("/files/night-signal/assets/character/old-mara/file?take=2&image=side-view");
  expect(response.status).toBe(200);
  expect(await response.text()).toBe("file");
  expect(fetchProjectFile).toHaveBeenCalledWith(
    "t1",
    "night-signal/assets/character/old-mara/file?take=2&image=side-view",
    null,
  );
});

it("passes on a scene's takes, by shot and sound effect, with the range asked for", async () => {
  await get("/files/night-signal/scenes/2/slots/sound_effect/file?shot=shot_01&effect=sfx_02&take=1&other=x", {
    Range: "bytes=0-99",
  });
  expect(fetchProjectFile).toHaveBeenCalledWith(
    "t1",
    "night-signal/scenes/2/slots/sound_effect/file?shot=shot_01&effect=sfx_02&take=1",
    "bytes=0-99",
  );
});

it("passes on how a set is seen: with a scene's staging, or from where an image's camera stood, and how large", async () => {
  await get("/files/night-signal/locations/old-pier/set/view?scene=2&v=3");
  expect(fetchProjectFile).toHaveBeenLastCalledWith("t1", "night-signal/locations/old-pier/set/view?scene=2", null);
  await get("/files/night-signal/locations/old-pier/set/view?image=main&size=320&v=3-1");
  expect(fetchProjectFile).toHaveBeenLastCalledWith("t1", "night-signal/locations/old-pier/set/view?image=main&size=320", null);
});

it("passes on a download, its format and the name to save it under", async () => {
  vi.mocked(fetchProjectFile).mockResolvedValue(
    new Response("1\n", {
      headers: { "Content-Type": "application/x-subrip", "Content-Disposition": 'attachment; filename="night-signal-scene-1.srt"' },
    }),
  );
  const response = await get("/files/night-signal/scenes/1/slots/subtitles/file?take=2&download=true&format=srt");
  expect(fetchProjectFile).toHaveBeenCalledWith(
    "t1",
    "night-signal/scenes/1/slots/subtitles/file?take=2&download=true&format=srt",
    null,
  );
  expect(response.headers.get("Content-Disposition")).toBe('attachment; filename="night-signal-scene-1.srt"');
});

it("passes on the whole film's takes, which belong to the project", async () => {
  await get("/files/night-signal/slots/film_subtitles/file?take=1&download=true&format=srt");
  expect(fetchProjectFile).toHaveBeenCalledWith("t1", "night-signal/slots/film_subtitles/file?take=1&download=true&format=srt", null);
});

it("refuses the rest of the API", async () => {
  const others = ["/files/night-signal/scenes/2/jobs", "/files/night-signal", "/files/night-signal/scenes/x/slots/video/file"];
  for (const url of [...others, "/files/night-signal/film/jobs", "/files/night-signal/slots/film"]) {
    expect((await get(url)).status).toBe(404);
  }
  expect(fetchProjectFile).not.toHaveBeenCalled();
});

it("needs a session", async () => {
  jar.clear();
  expect((await get("/files/night-signal/tracks/theme/file")).status).toBe(401);
});
