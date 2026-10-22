// A stand-in for the Mythra API (server/api) that the client calls, so the end-to-end tests need no database.
// It keeps what the client relies on: status codes, detail messages, the 12-character minimum, ending other
// sessions on a password change, and IDs made from names. The real routes are tested with pytest.
//
// Tests set it up with POST /__reset {"users": [{username, password, must_change_password}], "failUploads"?},
// and read what the client created (and the suggestions it asked for) with GET /__state.
// Run with: PORT=4010 node e2e/fake-api.mts
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";

type User = { id: number; username: string; password: string; must_change_password: boolean };
type Entry = { id: string; name: string; description: string; must_match?: boolean };
type Track = {
  id: string;
  name: string;
  description: string;
  kind: string;
  owner: { kind: string; id: string } | null;
  file: string;
  bytes: number;
};
type Document = { id: string; name: string; text: string };
type DraftEntry = { name: string; description: string; must_match?: boolean };
type DraftTrack = { name: string; description: string; kind: string; seconds: number };
type Draft = { characters: DraftEntry[]; locations: DraftEntry[]; props: DraftEntry[]; tracks: DraftTrack[] };
type Suggestion = {
  field: string;
  draft: Draft;
  entry?: { kind: "character" | "location" | "prop"; index: number };
  track?: number;
  models?: Record<string, { platform: string; model_id: string }>;
  seed?: number;
};
type Project = {
  id: string;
  title: string;
  premise: string;
  style: string;
  aspect_ratio: string;
  characters: Entry[];
  locations: Entry[];
  props: Entry[];
  tracks: Track[];
  documents: Document[];
  // Model type -> the model chosen for it.
  models: Record<string, { platform: string; model_id: string }>;
  // "character/<id>" or "narrator" -> platform -> voice ID.
  voices: Record<string, Record<string, string>>;
  // "character/<id>" or "narrator" -> the recording its voice was cloned from.
  voiceSamples: Record<string, { file: string; bytes: number; consent: boolean }>;
  // "<kind>/<id>" -> its extra images.
  extraImages: Record<string, { id: string; label: string }[]>;
  // "<kind>/<id>", or "<kind>/<id>/<image>" for an extra image -> the uploaded reference image.
  images: Record<string, { bytes: number; png: boolean }>;
};

let users = new Map<string, User>();
// Session token -> username. Tokens count up, so runs are the same every time.
let sessions = new Map<string, string>();
let tokensIssued = 0;
let projects = new Map<string, Project>();
let deletedProjects: string[] = [];
let failUploads = false;
// The bodies of POST /suggestions, in order.
let suggestions: Suggestion[] = [];
// The speech models whose voices were listed, as "<platform>/<id>", in order.
let voiceLists: string[] = [];
// The voices whose sample lines were spoken, as "<platform>/<id>/<voice>", in order.
let spokenSamples: string[] = [];

// The models that can run. Those that aren't the default of their type are there to be chosen instead.
const MODELS = [
  { platform: "fake", id: "fake-image", type: "image", aspect_ratios: ["1:1", "16:9"], is_default: true, supports_seed: true },
  { platform: "fake", id: "fake-image-wide", type: "image", aspect_ratios: ["16:9", "21:9"], is_default: false },
  { platform: "fake", id: "fake-video", type: "video", aspect_ratios: ["16:9", "9:16", "1:1"], is_default: true },
  {
    ...{ platform: "fake", id: "fake-speech", type: "speech", aspect_ratios: [], is_default: true },
    ...{ supports_voice_cloning: true, default_voice: "plain" },
  },
  {
    ...{ platform: "other", id: "basic-speech", type: "speech", aspect_ratios: [], is_default: false },
    ...{ supports_voice_cloning: false, default_voice: null },
  },
  { platform: "fake", id: "fake-music", type: "music", aspect_ratios: [], is_default: true, max_seconds: 120 },
  { platform: "fake", id: "fake-sound", type: "sound", aspect_ratios: [], is_default: true, max_seconds: 30 },
];
// As the real GET /project-rules returns them.
const PROJECT_RULES = {
  max_seed: 2 ** 31 - 1,
  max_document_chars: 20_000,
  max_total_document_chars: 60_000,
  max_track_bytes: 30 * 1024 * 1024,
  max_voice_sample_bytes: 10 * 1024 * 1024,
  audio_extensions: [".mp3", ".wav", ".m4a", ".ogg", ".opus", ".flac"],
  model_types: ["text", "image", "video", "speech", "music", "lipsync", "sound"],
  track_kinds: [
    {
      kind: "music",
      label: "Music",
      phrase: "music",
      model_type: "music",
      default_seconds: 30,
      example_name: "Fizz jingle",
      example_description: "Upbeat whistled melody with ukulele, for the ending",
    },
    {
      kind: "effect",
      label: "Sound effect",
      phrase: "a sound effect",
      model_type: "sound",
      default_seconds: 3,
      example_name: "The whisper",
      example_description: "A dry, rasping whisper that seems to come from right behind you",
    },
    {
      kind: "ambience",
      label: "Ambience",
      phrase: "ambience",
      model_type: "sound",
      default_seconds: 20,
      example_name: "Lighthouse surf",
      example_description: "Waves breaking on rocks, gulls, a distant foghorn",
    },
  ],
};
// What fake-speech offers; "plain" is the platform's default voice.
const VOICES = [
  { id: "plain", name: "Plain", description: "A clear, neutral voice", sample_url: null, is_default: true },
  {
    id: "gravel",
    name: "Gravel",
    description: "A low, rough older voice",
    sample_url: "http://127.0.0.1:9/gravel.mp3",
    is_default: false,
  },
  { id: "warm", name: "Warm", description: "A calm storyteller", sample_url: null, is_default: false },
];
// Each speech model's voices, by "<platform>/<id>". basic-speech's platform has no default voice.
const VOICES_BY_MODEL: Record<string, typeof VOICES> = {
  "fake/fake-speech": VOICES,
  "other/basic-speech": [{ id: "basic", name: "Basic", description: "", sample_url: null, is_default: false }],
};
// 2.5 seconds of silence as a real MP3, a voice's sample line: MPEG-1 Layer III frames whose data is all zero.
const SILENT_MP3 = Buffer.concat(
  Array.from({ length: 96 }, () => Buffer.concat([Buffer.from([0xff, 0xfb, 0x10, 0xc4]), Buffer.alloc(100)])),
).toString("base64");
// A 4x4 PNG, the suggested image.
const SUGGESTED_IMAGE =
  "iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEUlEQVR4nGM4sSoPjhiI4wAAEgEeATuJ/TIAAAAASUVORK5CYII=";
const PNG_SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

const publicUser = ({ id, username, must_change_password }: User) => ({ id, username, must_change_password });
const publicProject = ({ id, title, premise, style, aspect_ratio }: Project) => ({
  id,
  title,
  premise,
  style,
  aspect_ratio,
});

// _slug in server/production/pipeline.py.
function slug(text: string, separator: string): string {
  const id = text.toLowerCase().replace(/[^a-z0-9]+/g, separator).split(separator).filter(Boolean).join(separator);
  if (!id) throw new HttpError(400, `Can't make an ID from '${text}'`);
  return id;
}

// No parameter properties here: Node only strips types, it doesn't compile them.
class HttpError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function readBody(request: IncomingMessage): Promise<Buffer> {
  const chunks: Buffer[] = [];
  for await (const chunk of request) chunks.push(chunk as Buffer);
  return Buffer.concat(chunks);
}

async function readJson(request: IncomingMessage): Promise<Record<string, unknown>> {
  const body = await readBody(request);
  return body.length ? JSON.parse(body.toString()) : {};
}

function send(response: ServerResponse, status: number, body?: unknown): void {
  response.writeHead(status, body === undefined ? {} : { "Content-Type": "application/json" });
  response.end(body === undefined ? undefined : JSON.stringify(body));
}

function tokenOf(request: IncomingMessage): string | undefined {
  return request.headers.authorization?.replace(/^Bearer /, "");
}

function userFor(request: IncomingMessage): User {
  const token = tokenOf(request);
  const username = token ? sessions.get(token) : undefined;
  const user = username ? users.get(username) : undefined;
  if (!user) throw new HttpError(401, "Not logged in, or the session expired");
  return user;
}

function projectOf(id: string): Project {
  const project = projects.get(id);
  if (!project) throw new HttpError(404, `No project '${id}'`);
  return project;
}

type Handler = (request: IncomingMessage, params: string[]) => Promise<[number, unknown?]>;

// Routes after the first that needs no user require one who chose their own password, as in create_app.
const ROUTES: [string, RegExp, Handler, "public" | "user" | "active"][] = [
  ["GET", /^\/__health$/, async () => [200, {}], "public"],
  [
    "GET",
    /^\/__state$/,
    async () => [200, { projects: [...projects.values()], deletedProjects, suggestions, voiceLists, spokenSamples }],
    "public",
  ],
  [
    "POST",
    /^\/__reset$/,
    async (request) => {
      const body = await readJson(request);
      const given = body.users as Omit<User, "id">[];
      users = new Map(given.map((user, index) => [user.username, { id: index + 1, ...user }]));
      sessions = new Map();
      tokensIssued = 0;
      projects = new Map();
      deletedProjects = [];
      suggestions = [];
      voiceLists = [];
      spokenSamples = [];
      failUploads = Boolean(body.failUploads);
      return [204];
    },
    "public",
  ],
  [
    "POST",
    /^\/auth\/login$/,
    async (request) => {
      const { username, password } = await readJson(request);
      if (typeof username !== "string" || typeof password !== "string") return [422, { detail: [{ msg: "Field required" }] }];
      const user = users.get(username);
      if (!user || user.password !== password) throw new HttpError(401, "Wrong username or password");
      const token = `token-${++tokensIssued}`;
      sessions.set(token, username);
      return [200, { token, user: publicUser(user) }];
    },
    "public",
  ],
  ["GET", /^\/auth\/me$/, async (request) => [200, publicUser(userFor(request))], "user"],
  [
    "POST",
    /^\/auth\/password$/,
    async (request) => {
      const user = userFor(request);
      const body = await readJson(request);
      const current = String(body.current_password);
      const next = String(body.new_password);
      if (current !== user.password) throw new HttpError(401, "The current password is wrong");
      if (next.length < 12) throw new HttpError(400, "The new password must be at least 12 characters");
      if (next === current) throw new HttpError(400, "The new password must be different from the current one");
      user.password = next;
      user.must_change_password = false;
      for (const [token, username] of sessions) {
        if (username === user.username && token !== tokenOf(request)) sessions.delete(token);
      }
      return [200, publicUser(user)];
    },
    "user",
  ],
  [
    "POST",
    /^\/auth\/logout$/,
    async (request) => {
      sessions.delete(tokenOf(request)!);
      return [204];
    },
    "user",
  ],
  ["GET", /^\/models\?type=(\w+)$/, async (_request, [type]) => [200, MODELS.filter((model) => model.type === type)], "active"],
  ["GET", /^\/models$/, async () => [200, MODELS], "active"],
  ["GET", /^\/project-rules$/, async () => [200, PROJECT_RULES], "active"],
  [
    "GET",
    /^\/models\/([\w-]+)\/([\w-]+)\/voices$/,
    async (_request, [platform, id]) => {
      const voices = VOICES_BY_MODEL[`${platform}/${id}`];
      if (!voices) throw new HttpError(404, `${platform} has no model '${id}'`);
      voiceLists.push(`${platform}/${id}`);
      return [200, voices];
    },
    "active",
  ],
  [
    "POST",
    /^\/models\/([\w-]+)\/([\w-]+)\/voices\/([\w-]+)\/sample$/,
    async (_request, [platform, id, voice]) => {
      const voices = VOICES_BY_MODEL[`${platform}/${id}`];
      if (!voices) throw new HttpError(404, `${platform} has no model '${id}'`);
      if (!voices.some((known) => known.id === voice)) throw new HttpError(404, `${platform}/${id} has no voice '${voice}'`);
      spokenSamples.push(`${platform}/${id}/${voice}`);
      return [200, { audio_base64: SILENT_MP3, duration_seconds: 2.5 }];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects$/,
    async (request) => {
      const body = await readJson(request);
      const { title, premise, style, aspect_ratio } = body as Record<string, string>;
      const models = (body.models ?? {}) as Project["models"];
      const id = slug(title, "-");
      if (projects.has(id)) throw new HttpError(400, `Project '${id}' already exists`);
      const project = {
        ...{ id, title, premise, style, aspect_ratio, models },
        ...{ characters: [], locations: [], props: [], tracks: [], documents: [], voices: {}, voiceSamples: {}, extraImages: {}, images: {} },
      };
      projects.set(id, project);
      return [201, publicProject(project)];
    },
    "active",
  ],
  [
    "DELETE",
    /^\/projects\/([\w-]+)$/,
    async (_request, [id]) => {
      projectOf(id);
      projects.delete(id);
      deletedProjects.push(id);
      return [204];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/(character|location|prop)s$/,
    async (request, [projectId, kind]) => {
      const project = projectOf(projectId);
      const { name, description, must_match } = (await readJson(request)) as Omit<Entry, "id">;
      const entries = { character: project.characters, location: project.locations, prop: project.props }[kind]!;
      const entry: Entry = { id: slug(name, "_"), name, description };
      if (kind === "prop") entry.must_match = Boolean(must_match);
      if (entries.some((other) => other.id === entry.id)) {
        throw new HttpError(400, `${kind[0].toUpperCase()}${kind.slice(1)} '${entry.id}' already exists`);
      }
      entries.push(entry);
      return [201, entry];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/(characters\/\w+|narrator)\/voices\/([\w-]+)$/,
    async (request, [projectId, speaker, platform]) => {
      const project = projectOf(projectId);
      const characterId = speaker.split("/")[1];
      if (characterId && !project.characters.some((character) => character.id === characterId)) {
        throw new HttpError(404, `No character '${characterId}'`);
      }
      const { voice_id } = (await readJson(request)) as Record<string, string>;
      const key = characterId ? `character/${characterId}` : "narrator";
      project.voices[key] = { ...project.voices[key], [platform]: voice_id };
      return [204];
    },
    "active",
  ],
  [
    "PUT",
    /^\/projects\/([\w-]+)\/(characters\/\w+|narrator)\/voice-sample$/,
    async (request, [projectId, speaker]) => {
      const project = projectOf(projectId);
      const characterId = speaker.split("/")[1];
      if (characterId && !project.characters.some((character) => character.id === characterId)) {
        throw new HttpError(404, `No character '${characterId}'`);
      }
      const form = await new Response(new Uint8Array(await readBody(request)), {
        headers: { "Content-Type": request.headers["content-type"]! },
      }).formData();
      const file = form.get("file");
      if (!(file instanceof File)) return [422, { detail: [{ msg: "Field required" }] }];
      if (form.get("consent") !== "true") {
        throw new HttpError(400, "Confirm that you have the speaker's permission to clone their voice");
      }
      const key = characterId ? `character/${characterId}` : "narrator";
      const voiceId = `clone-of-${file.name}`;
      project.voices[key] = { ...project.voices[key], fake: voiceId };
      project.voiceSamples[key] = { file: file.name, bytes: file.size, consent: true };
      return [200, { platform: "fake", voice_id: voiceId, duration_seconds: 1 }];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/assets\/(character|location|prop)\/(\w+)\/takes(?:\?image=(\w+))?$/,
    async (request, [projectId, kind, assetId, image]) => {
      const project = projectOf(projectId);
      if (failUploads) throw new HttpError(409, "Can't upload reference_image for the asset yet");
      const form = await new Response(new Uint8Array(await readBody(request)), {
        headers: { "Content-Type": request.headers["content-type"]! },
      }).formData();
      const file = form.get("file");
      if (!(file instanceof Blob)) return [422, { detail: [{ msg: "Field required" }] }];
      const data = Buffer.from(await file.arrayBuffer());
      const key = image ? `${kind}/${assetId}/${image}` : `${kind}/${assetId}`;
      project.images[key] = { bytes: data.length, png: data.subarray(0, 8).equals(PNG_SIGNATURE) };
      return [201, {}];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/assets\/(character|location|prop)\/(\w+)\/images$/,
    async (request, [projectId, kind, assetId]) => {
      const project = projectOf(projectId);
      const { label } = (await readJson(request)) as { label: string };
      const image = { id: slug(label, "_"), label };
      const images = (project.extraImages[`${kind}/${assetId}`] ??= []);
      if (image.id === "main" || images.some(({ id }) => id === image.id)) {
        throw new HttpError(400, `It already has an image '${image.id}'`);
      }
      images.push(image);
      return [201, image];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/tracks$/,
    async (request, [projectId]) => {
      const project = projectOf(projectId);
      const form = await new Response(new Uint8Array(await readBody(request)), {
        headers: { "Content-Type": request.headers["content-type"]! },
      }).formData();
      const [name, description, file] = [form.get("name"), form.get("description"), form.get("file")];
      if (typeof name !== "string" || !(file instanceof File)) return [422, { detail: [{ msg: "Field required" }] }];
      const [ownerKind, ownerId] = [form.get("owner_kind"), form.get("owner_id")];
      const owner = typeof ownerKind === "string" ? { kind: ownerKind, id: String(ownerId) } : null;
      // The real API reads the audio; this one only refuses files whose name says they aren't.
      if (!/\.(mp3|wav|m4a|ogg|opus|flac)$/i.test(file.name)) {
        throw new HttpError(400, "The file isn't MP3, WAV, M4A, Ogg or FLAC audio");
      }
      const track = {
        ...{ id: slug(name, "_"), name, description: String(description ?? ""), kind: String(form.get("kind")) },
        ...{ owner, file: file.name, bytes: file.size },
      };
      project.tracks.push(track);
      return [201, { ...track, duration_seconds: 1 }];
    },
    "active",
  ],
  [
    "POST",
    /^\/projects\/([\w-]+)\/documents$/,
    async (request, [projectId]) => {
      const project = projectOf(projectId);
      const { name, text } = (await readJson(request)) as Record<string, string>;
      const document = { id: slug(name, "_"), name, text };
      project.documents.push(document);
      return [201, document];
    },
    "active",
  ],
  [
    "POST",
    /^\/suggestions$/,
    async (request) => {
      const suggestion = (await readJson(request)) as Suggestion;
      suggestions.push(suggestion);
      const { field, draft, entry } = suggestion;
      if (field === "image") {
        const target = { character: draft.characters, location: draft.locations, prop: draft.props }[entry!.kind][
          entry!.index
        ];
        if (target.must_match) {
          throw new HttpError(400, `Upload a reference image of ${target.name}: it must match the real object exactly`);
        }
        if (!target.name.trim() && !target.description.trim()) {
          throw new HttpError(400, `Give the ${entry!.kind} a name or description before suggesting an image`);
        }
        // fake-image takes a seed: the one asked for, or a new one.
        const seed = suggestion.models?.image?.model_id === "fake-image" ? (suggestion.seed ?? 4242) : null;
        return [200, { field, text: null, image_base64: SUGGESTED_IMAGE, seed }];
      }
      if (field === "voice") {
        // A voice of the draft's speech model: on fake-speech, the narrator gets the storyteller.
        const speech = suggestion.models?.speech;
        const voices = VOICES_BY_MODEL[speech ? `${speech.platform}/${speech.model_id}` : "fake/fake-speech"];
        const { id, name, description, sample_url } =
          voices.find((voice) => voice.id === (entry ? "gravel" : "warm")) ?? voices[0];
        return [200, { field, text: id, image_base64: null, voice: { id, name, description, sample_url } }];
      }
      const { track } = suggestion;
      if (field === "audio") {
        const { name, description, seconds } = draft.tracks[track!];
        if (!name.trim() && !description.trim()) {
          throw new HttpError(400, "Give the track a name or description before generating its audio");
        }
        return [200, { field, text: null, image_base64: null, audio_base64: SILENT_MP3, audio_extension: ".mp3",
                       duration_seconds: seconds }];
      }
      if (track !== undefined) {
        return [200, { field, text: `Suggested ${field} of track ${track + 1}`, image_base64: null }];
      }
      const text = entry ? `Suggested ${field} of ${entry.kind} ${entry.index + 1}` : `Suggested ${field}`;
      return [200, { field, text, image_base64: null }];
    },
    "active",
  ],
];

async function handle(request: IncomingMessage, response: ServerResponse): Promise<void> {
  for (const [method, pattern, handler, access] of ROUTES) {
    const match = request.url!.match(pattern);
    if (request.method !== method || !match) continue;
    if (access === "active" && userFor(request).must_change_password) {
      throw new HttpError(403, `${userFor(request).username} has to change their password first`);
    }
    if (access === "user") userFor(request);
    const [status, body] = await handler(request, match.slice(1));
    return send(response, status, body);
  }
  send(response, 404, { detail: `No route ${request.method} ${request.url}` });
}

createServer((request, response) => {
  handle(request, response).catch((error) => {
    if (error instanceof HttpError) send(response, error.status, { detail: error.message });
    else send(response, 500, { detail: String(error) });
  });
}).listen(Number(process.env.PORT), "127.0.0.1");
