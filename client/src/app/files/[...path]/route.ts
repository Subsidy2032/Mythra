import { fetchProjectFile } from "@/lib/api";
import { getSessionToken } from "@/lib/session";

// The files of a project the browser shows (src/lib/files.ts makes their URLs), by their path under the API's
// /projects/: only these, so the route can't be used to call the rest of the API.
// IDs are lowercase letters, digits, _ and -; a scene is its number, and a step its name.
const FILES = [
  /^[\w-]+\/assets\/(character|location|prop)\/[\w-]+\/file$/,
  /^[\w-]+\/tracks\/[\w-]+\/file$/,
  /^[\w-]+\/graphics\/[\w-]+\/file$/,
  /^[\w-]+\/(characters\/[\w-]+|narrator)\/voice-sample\/file$/,
  /^[\w-]+\/scenes\/\d+\/slots\/\w+\/file$/,
  // The project's own outputs: the whole film's.
  /^[\w-]+\/slots\/\w+\/file$/,
  // Pictures of a staging: a staged shot's view, and a location's set.
  /^[\w-]+\/scenes\/\d+\/shots\/[\w-]+\/view$/,
  /^[\w-]+\/locations\/[\w-]+\/set\/view$/,
];
// What's passed on to the API: which extra image, shot or sound effect, and which take; whether it's saved rather than
// shown (download), and the format captions are converted to; and the scene whose staging a set is seen with, or the
// image from whose camera (image), and how large (size).
const QUERY = ["image", "shot", "effect", "take", "download", "format", "scene", "size"];
// The API's headers the browser gets; Content-Disposition names a download.
const PASSED_ON = [
  "Content-Type",
  "Content-Length",
  "Content-Range",
  "Accept-Ranges",
  "ETag",
  "Last-Modified",
  "Content-Disposition",
];

/** Loads a project's file from the API with the session's token, and sends it on as the API sent it. */
export async function GET(request: Request, { params }: RouteContext<"/files/[...path]">) {
  const token = await getSessionToken();
  if (!token) return new Response("Not logged in", { status: 401 });
  const path = (await params).path.join("/");
  if (!FILES.some((file) => file.test(path))) return new Response("Not found", { status: 404 });
  const query = new URLSearchParams(
    [...new URL(request.url).searchParams].filter(([name]) => QUERY.includes(name)),
  ).toString();
  const range = request.headers.get("Range");
  const response = await fetchProjectFile(token, query ? `${path}?${query}` : path, range);
  if (!response.ok) return new Response(null, { status: response.status });
  const headers = new Headers({ "Cache-Control": "private, no-cache" });
  for (const name of PASSED_ON) {
    const value = response.headers.get(name);
    if (value) headers.set(name, value);
  }
  // 206 for part of the file, when a range was asked for.
  return new Response(response.body, { status: response.status, headers });
}
