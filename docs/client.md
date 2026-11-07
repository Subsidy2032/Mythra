# Web client

The client (`client/`) is a Next.js app (App Router, TypeScript). It has a login page, a page for changing the password, a home page listing the projects, a form for creating a project (`/projects/new`) or editing one (`/projects/{id}/edit`), and the production pages: a project's page (`/projects/{id}`), a scene's storyboard (`/projects/{id}/scenes/{n}`) and its script editor (`.../script`). It talks to the API (`docs/api.md`) from the Next server only: the browser never calls the API, and the session token stays in an httpOnly cookie.

The logged-in pages are in the `src/app/(app)/` route group (the folder name isn't part of their URLs), whose layout puts the app bar (`src/components/app-bar.tsx`) over them; a page's name in the bar comes from its path there. Login and change-password stay outside it. The app's mark (`src/components/app-icon.tsx`), the film strip from the icon set in `src/components/icon.tsx` on an amber tile, is drawn in the bar and, at build time, as the browser and iOS icons (`src/app/icon.tsx`, `src/app/apple-icon.tsx`). `src/proxy.ts` lets the icons through without a session, so the login page shows them too.

**Themes.** The switch in the app bar (`src/components/theme-switch.tsx`) chooses the light or dark theme, or the system's, which pages follow until the user chooses. A choice is kept for a year in the `mythra_theme` cookie (choosing the system's deletes it), and the root layout renders every page with it as `data-theme` on `<html>`, so there's no flash of the other theme, and the login pages follow it too. The switch shows the choice rather than the theme on screen, so the server renders it as it stays, even though it can't know the system's theme. Each color in `src/app/globals.css` is a `light-dark()` pair, picked by `color-scheme`, which `data-theme` sets.

## Running it

With Docker Compose, the `client` service serves Next on plain HTTP inside compose, and the `caddy` service serves it over HTTPS:

```sh
docker compose up -d --build
docker compose logs api | grep "first user"   # the generated password of the mythra user
```

Open https://localhost:9743 (`MYTHRA_CLIENT_PORT` changes the port), log in as `mythra` with that password, and choose a new one. It's only published on localhost; to reach it from other machines, drop the `127.0.0.1:` from the caddy port in `compose.yaml` and set `MYTHRA_CLIENT_HOSTNAME` to the name they use.

### Dev mode

`compose.dev.yaml` runs the client with `next dev` on the mounted `client/` folder, still behind Caddy on the same HTTPS address. Saved changes show up in the browser at once, without rebuilding the image. It also runs the API, the workers and the migrations from the mounted `server/` folder, so a server change only needs `docker compose restart api worker` (and `docker compose run --rm migrate` first for a new migration or a change to a client's models, see `docs/model-catalog.md`); changing the server's dependencies, including a client's `requirements.txt`, still needs `docker compose up -d --build`. Turn it on for every `docker compose` command by setting `COMPOSE_FILE=compose.yaml:compose.dev.yaml` in `.env`; remove that line to go back to the production build. For one run only, pass both files: `docker compose -f compose.yaml -f compose.dev.yaml up -d --build`.

- **The API and workers** still run from their images. After changing `server/`, rebuild them with `docker compose up -d --build api worker`, or the client calls an API without the change (a new route answers 404 "Not Found").
- **Dependencies** come from the image, not from `client/node_modules`. After changing them, rebuild the image and replace its `node_modules` volume: `docker compose up -d --build --renew-anon-volumes client`.
- **`.next`** is a volume too, so `npm run build` and the tests on the host don't interfere with the running dev server.
- **Other host names.** `next dev` refuses its live-reload connection from host names it doesn't know. `localhost` and `127.0.0.1` are allowed, and so is `MYTHRA_CLIENT_HOSTNAME` (`allowedDevOrigins` in `next.config.ts`). The dev server needs a restart after that changes.

### Without Docker

From the client folder instead, for development (with the API running on http://127.0.0.1:8000, or `MYTHRA_API_URL` set in the environment or `client/.env.local`):

```sh
npm install
npm run dev     # http://localhost:3000, without Caddy
npm run lint
npm run build
```

## Tests

```sh
npm test            # unit tests (Vitest): src/**/*.test.ts
npm run test:e2e    # end-to-end tests (Playwright): e2e/*.spec.ts
```

- **Unit tests** cover `src/lib` and the Server Actions, with Next's `cookies()` and `redirect()` replaced by the fakes in `src/test/next.ts`, and the API calls mocked.
- **End-to-end tests** build the app, start its standalone server on port 3100, and drive it in Chromium. The app talks to `e2e/fake-api.mts` on port 4010, an in-memory stand-in for the API, so no database is needed. Each test sets the fake's users. Its scenes run a pretend pipeline whose jobs wait until a test moves them on (`moveJobs` in `e2e/helpers.ts`: start, finish or fail), so nothing depends on timing. The real routes are tested with pytest (`server/tests/test_auth.py`); keep the fake's messages and rules in line with them.
- Playwright needs its browser once: `npx playwright install chromium`. A failed run leaves a trace in `test-results/` (`npx playwright show-trace <trace.zip>`) and a report in `playwright-report/`.

## HTTPS

Caddy (`caddy/Caddyfile`) issues the certificate from its own local CA, which is kept in the `caddy-data` volume, for `localhost` (or `MYTHRA_CLIENT_HOSTNAME`) and `127.0.0.1`. Browsers warn until that CA is trusted. Copy its root certificate out and import it into the browser or the system's trust store:

```sh
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./mythra-root.crt
curl --cacert mythra-root.crt -I https://localhost:9743/   # 307 to /login
```

Deleting the `caddy-data` volume makes a new CA, which has to be trusted again. For a real certificate, replace `tls internal` in the Caddyfile with the certificate and key files.

## Home

`/` (`src/app/(app)/page.tsx`) lists the projects from `GET /projects`, newest first, as posters: the title over a color made from the project's ID (`src/lib/hue.ts`), the premise, the aspect ratio and the date it was created. Each opens the project's page, and "New project" opens the form. With no projects, it says so and offers only that.

## Creating a project

The form lives in `src/app/(app)/projects/_form/` (a private folder: no route), shared by the new-project and edit pages, which each give it the Server Action that saves it. `/projects/new` (`src/app/(app)/projects/new/`) sets the project's title, premise, style and aspect ratio; its characters, locations and props, each with an optional reference image; its music and sounds; and its documents (see `docs/api.md`). Creating a project opens its page.

- **Layout.** Each part of the form is a numbered section card (`src/components/section.tsx`, numbered by a CSS counter), listed with its counts in a rail beside the form that marks the one being read (`RailLayout` in `src/components/rail.tsx`; a row of chips on narrow screens). A clapperboard "slate" at the top and the action bar kept at the bottom of the window (`src/components/action-bar.tsx`) sum up the project so far. Buttons, fields and dialogs every page shares are in `src/components/controls.module.css`: a form gets `controls.fields` for its labels and inputs. The colors are the tokens in `globals.css` (see Themes above).
- **The API's rules.** The page loads `GET /project-rules` with the models and gives it to the form (`rules.tsx`, read with `useRules()`): the document, track and voice recording limits, the audio formats, the model types to choose and the track kinds with their labels and examples. The Server Action loads it again to check what it receives. Only what's the client's own, such as the image limits and the request size limits, is in `src/lib/project-form.ts`.
- **Aspect ratios** are the ones both default models (image and video) can make, from `GET /models`, because the keyframe and video steps refuse a ratio their model can't produce. When the catalog lists none in common, 16:9, 9:16 and 1:1 are offered.
- **Images** can be PNG, JPEG or WebP, up to 10 MB each and 50 MB in all. The Server Action converts them to PNG with sharp (`src/lib/images.ts`), turned upright from their EXIF orientation, since the API stores every reference image as `.png`. The limits are in `src/lib/project-form.ts`; the request limits in `next.config.ts` (`serverActions.bodySizeLimit` and `proxyClientMaxBodySize`) have to stay above them.
- **Props** marked "Must match exactly" (a product, logo or packaging) need an image, which the form checks, and get no "Suggest image" button: the API never draws one.
- **Music and sounds** are the project's tracks: music, sound effects or ambience, each of the whole project or belonging to one of its characters, locations or props ("Belongs to"). Their audio is uploaded, or made with "Generate audio" by the chosen music or sound model from the track's name, description and length, played in the form, and used or dismissed like a suggestion. The length is capped at the model's `max_seconds`. Removing an entry makes its tracks the whole project's again. Files are sent as they are, up to the API's limit each and 60 MB in all; the form only checks the file's extension against the API's audio formats, and the API reads the file itself.
- **Documents** are typed or pasted, or loaded from a `.txt` or `.md` file into the text box, up to 20,000 characters each and 60,000 in all. Line breaks arrive as CRLF through multipart encoding, so the action turns them back into LF.
- **Names** become IDs the way the API makes them (lowercase, only `a-z` and `0-9`), so the form refuses two names that would clash within one list (characters, locations, props, tracks or documents), and names or titles without a Latin letter or digit.
- **Suggestions.** Each text field has a "Suggest" link (tracks' names and descriptions too), and each character, location and prop a "Suggest image" button. The `suggestField` Server Action sends the form's text as it is (no images) to `POST /suggestions` (see `docs/api.md`) and shows the suggestion under the field to use or dismiss. Suggested images are converted to PNG in the action, like chosen ones, and used as the entry's image.
- **Seeds** (see Seeds in `docs/api.md`). The Models section has a seed for each model type next to its model, which a new project starts with at random (picked by the page, not the form, so the server and the browser render the same ones); empty means a new seed each time. A character's, location's or prop's image seed ("Seed" by its "Suggest image") is saved as the entry's seed, which all its images use. The first suggestion of a field without a seed of its own gets the seed of its model's type (or its entry's, for an image), and "Suggest another" gets a new one. One input, `SeedField` in `suggestions.tsx`, serves the Models section and the suggestions.
- **One request per part.** The action creates the project, then each character, location and prop (uploading its image), then each track and document. If any of that fails, it deletes the project again and shows why, and the form keeps everything that was filled in (it's sent without `<form action>`, which would clear the fields and chosen files).

## Editing a project

`/projects/{id}/edit` (`src/app/(app)/projects/[id]/edit/`) is the same form, started from the project as saved (`src/lib/saved-project.ts`), with its title as the heading and "Save changes" to send it, which goes back to the project's page. An unknown project is a 404.

- **What's saved shows as saved.** Reference images and voice recordings show the file in use, and tracks their audio, through `/files/...` (`src/app/files/[...path]/route.ts`, with URLs from `src/lib/files.ts`). The browser can't call the API, so that route loads a project's file from it with the session's token: only reference images, tracks, voice recordings and scenes' takes, with range requests passed on so audio and video can seek. A chosen image replaces the saved one; there's no deleting a saved one.
- **Removing and replacing.** Anything can be removed, saved or not: a saved character, location, prop or extra image is deleted with its reference images when the form is saved, and a deleted entry's tracks become the whole project's. A saved track can change kind and get new audio, uploaded or generated, which keeps its ID; its saved audio plays until a file replaces it.
- **Asking first.** The page loads what the scenes' scripts use (`GET /projects/{id}/script-uses`). Removing a saved entry, extra image or track that a script uses asks first, in a dialog (`remove-button.tsx`), naming the scripts ("The scripts of scenes 1 and 3 use Mara"), since saving makes them stale; Keep (or Escape) leaves it. Changing a used track's kind says so under it. What no script uses is removed at once.
- **Models** are chosen per type, like a new project's, though the API keeps one per step: the form starts from the model of each type's first step (`modelsByType` in `src/lib/project-form.ts`), and saving sets the chosen model on each step of the type that uses another (`GET /project-rules`' `model_steps`). A saved model that can't run any more isn't offered, and the type starts from its default instead; a saved aspect ratio stays on offer even if the models can't make it, until another model is chosen.
- **Voices** are per speech platform: each speaker starts with their voice on the chosen model's platform, and choosing another speech model shows their voice on its platform, if they have one. Choosing the default voice for a speaker who has another sets the default's ID, since a voice can't be unset.
- **Saving only what changed.** The `saveProject` action loads the project again and compares. It first deletes what was removed (entries, extra images, tracks and documents), so a new one can take a removed one's name, then patches the fields that differ, adds what's new (uploading the images chosen), replaces the audio of tracks given a file, and sets changed voices and models. Nothing is sent for what didn't change.
- **No rollback.** Each change is its own request, so one that fails leaves those before it saved. The project's `version` tells whether any did, and then the error says so and suggests reloading. Sending the form again can't add anything twice, since the API refuses an ID that's taken.
- **Keys.** The form's list items have keys, from `newKey()` (`keys.ts`) for new ones. The saved ones' keys count down from -1, the same on the server and in the browser, since a track's owner is rendered by its key.

## Producing

The production pages are in `src/app/(app)/projects/[id]/`. What the steps are comes from `GET /project-rules`' `steps` (label, scope, media, whether a take can be uploaded), so a new step on the server shows up without a change here. `src/lib/scene-board.ts` lays a scene's status out as a storyboard and says where each output stands.

- **The project's page** (`page.tsx`) has the project's poster with "Edit project", its scenes as cards (the first keyframe as a cover, the script's summary or the direction, and a bar of how many outputs are done, out of date and failed), a card that adds the next scene from its direction and about how long it should run (both optional: without a direction the script carries the story on, and without a length the story decides) and opens it, and the bible's reference images, each with its state.
- **A scene's page** (`scenes/[n]/`) is its storyboard:
  - **The header**: the direction and the target length, which can be changed (that makes the script out of date), and how long the shots run as planned against that target, in the warning color when it's more than a quarter off; "Run scene", which first lists how many of each output it will make, since videos cost money; and deleting the scene, after asking.
  - **The script**: its summary, music and ambience, with "Write script" (or "Write another take") and the editor.
  - **The steps** in the order they run, each with how many of its outputs are done and a ▶ that makes the ones it can now, so a scene can be made a step at a time and checked in between. When some of a step's outputs wait for what they're made from, each of the others is queued on its own, since a run of the whole step would fail.
  - **The whole scene** (`scene-player.tsx`), once the script has shots: the assembled scene (the scene-scope video step) in a player, with the subtitles' take as its captions track and the first shot's keyframe as its poster. Until it's made, it says what it waits for, with "Put the scene together" once it can be; an out-of-date one still plays, with "Put it together again". Its badge opens its takes.
  - **The reference images** the scene's shots use, then **a row per shot** (what it shows and says, then a cell per step: voice, keyframe, video, lip sync and its sound effects), then **the scene's own outputs** (ambience, music, subtitles; the assembled scene is in its player above). Each cell shows the take in use (a video by its shot's keyframe) and where it stands: done, not made yet, waiting (for what it's made from), out of date, failed, queued or making. An output that isn't needed (lip sync for narration, music the script doesn't ask for) is grayed out with the API's reason, and opens nothing; so is a step in the strip none of whose outputs are needed. On a phone each shot is a card.
- **The take panel** (`take-drawer.tsx`, loaded by `output-drawer.tsx`) opens beside the page from any cell, and the URL says which (`?output=video/shot_02`, `?output=reference_image/character/mara/side_view`; `outputKey` in `scene-board.ts`), so a refresh or Back keeps it. It shows the take looked at (an image, a player, the captions or the script's shots), every take with how it was made, the model that made it (choosing another model doesn't make it out of date, so this is how to tell), its seed and date, and what can be done: use another take, make it (or another take), upload one (images are converted to PNG), keep an out-of-date one as it is, pin the seed (for models that take one), and read what the model was asked. "What the model used" lists the takes of other outputs the model was given for the take looked at (a keyframe as a video's first frame, reference images), with their images and take numbers, and what it left out and why ("The model takes only 2 reference images, so it left out: …"); each opens that output's takes when the page shows it. Takes made before this was recorded, and uploaded or edited ones, don't have it. The seed shows the one the next run uses and where it's from (pinned, the entry's, or the project's for the model's type), and "Use take N's seed" pins the seed of the take looked at. The step's model ("Keyframe model") can be changed there for the whole project: it sets that step's model only (`PUT /projects/{id}/models/{step}`), not the other steps of its type, so a keyframe's doesn't change the reference images'. The next take is the new model's, and takes made stay in use unless the new model is asked something else. A model in use that can't run any more is shown but can't be chosen again. A must-match prop's image can only be uploaded. A dialogue shot's lip sync panel shows the shot's keyframe under "Who speaks": a click on the speaker's face marks it with a dot and saves it at once, as the output's `speaker` setting (`PUT .../slots/lipsync/settings`), so lip sync moves that face's mouth. Until it's marked on the keyframe in use, the panel says so (the status's `needs`), the cell waits, and no take can be made, so a scene run stops there. The panel shows a control for each setting the step lists (`settings` in `GET /project-rules`) that the client knows, so it doesn't name lip sync. The panel gets the output's whole status, so a field the API adds to it needs no new prop. A click from the keyboard has no position, so it marks nothing.
- **The script editor** (`scenes/[n]/script/`, `src/lib/script-form.ts`) is a form like the project's: the summary, the music and ambience (none, new, a track as it is, or new music based on a track), and a card per shot (what it shows, the camera, the location, how many seconds it's planned to run, the characters and props in it, which of their images to show, the line and who says it, and its sound effects), which can be added, moved and removed. Only what's in the bible can be chosen. A moved shot keeps its ID, and with it what was made for it. Saving makes a new take of the script, which the API checks, and goes back to the scene.
  - **Reference images.** Each shot says how many reference images it has and how many the keyframe and video models take, and warns what a model leaves out when it takes fewer ("The video takes only 2, so it leaves out Mara (Side view)"). The API works that out (`POST /projects/{id}/shot-references`, through the `shotReferences` server action), asked only about shots whose characters, location, props or chosen images changed. If it can't be asked, the shot says nothing about them.
- **Jobs.** Anything that makes something is a job (see `docs/api.md`). While one of the project's jobs hasn't finished, a bar at the bottom of the project's and scenes' pages (`live-jobs.tsx`) says what's being made (and how many other jobs are running) and how many wait, with "Stop", and says why one failed. When a running job waits to start something (a model's limit, say), a second line says what and why (`describeWaits` in `src/lib/scene-board.ts`). Several jobs, and several outputs of one job, can be making at once; the scene board shows each output a running job is generating as making (`cellState` in `src/lib/scene-board.ts`). It polls `/live/{project}` (`src/app/live/[project]/route.ts`) every 2 seconds and refreshes the page when a job moves on. That's a Route Handler rather than a Server Action because Next runs a page's Server Actions one at a time, so polling would hold up the user's. Edits are disabled while a job runs, since the API refuses them; queuing more isn't.

## Sessions

- `src/proxy.ts` sends requests without a session cookie to `/login`. It doesn't check the session, so it's only a shortcut.
- Pages check the session with the API: `requireUser()` (`src/lib/session.ts`) sends a visitor who isn't logged in to `/login`, and a user with a generated password to `/change-password`. Every new page should call it, and go in `src/app/(app)/` unless it's for logged-out visitors.
- The login and change-password forms are Server Actions next to their pages (`actions.ts`), so they also work without JavaScript.
