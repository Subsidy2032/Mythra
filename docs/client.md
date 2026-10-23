# Web client

The client (`client/`) is a Next.js app (App Router, TypeScript). For now it has a login page, a page for changing the password, a home page listing the projects, and a form for creating a project (`/projects/new`) or editing one (`/projects/{id}/edit`). It talks to the API (`docs/api.md`) from the Next server only: the browser never calls the API, and the session token stays in an httpOnly cookie.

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

`compose.dev.yaml` runs the client with `next dev` on the mounted `client/` folder, still behind Caddy on the same HTTPS address. Saved changes show up in the browser at once, without rebuilding the image. Turn it on for every `docker compose` command by setting `COMPOSE_FILE=compose.yaml:compose.dev.yaml` in `.env`; remove that line to go back to the production build. For one run only, pass both files: `docker compose -f compose.yaml -f compose.dev.yaml up -d --build`.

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
- **End-to-end tests** build the app, start its standalone server on port 3100, and drive it in Chromium. The app talks to `e2e/fake-api.mts` on port 4010, an in-memory stand-in for the API's `/auth` routes, so no database is needed. Each test sets the fake's users. The real routes are tested with pytest (`server/tests/test_auth.py`); keep the fake's messages and rules in line with them.
- Playwright needs its browser once: `npx playwright install chromium`. A failed run leaves a trace in `test-results/` (`npx playwright show-trace <trace.zip>`) and a report in `playwright-report/`.

## HTTPS

Caddy (`caddy/Caddyfile`) issues the certificate from its own local CA, which is kept in the `caddy-data` volume, for `localhost` (or `MYTHRA_CLIENT_HOSTNAME`) and `127.0.0.1`. Browsers warn until that CA is trusted. Copy its root certificate out and import it into the browser or the system's trust store:

```sh
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./mythra-root.crt
curl --cacert mythra-root.crt -I https://localhost:9743/   # 307 to /login
```

Deleting the `caddy-data` volume makes a new CA, which has to be trusted again. For a real certificate, replace `tls internal` in the Caddyfile with the certificate and key files.

## Home

`/` (`src/app/(app)/page.tsx`) lists the projects from `GET /projects`, newest first, as posters: the title over a color made from the project's ID, the premise, the aspect ratio and the date it was created. Each opens the project's edit page, and "New project" opens the form. With no projects, it says so and offers only that.

## Creating a project

The form lives in `src/app/(app)/projects/_form/` (a private folder: no route), shared by the new-project and edit pages, which each give it the Server Action that saves it. `/projects/new` (`src/app/(app)/projects/new/`) sets the project's title, premise, style and aspect ratio; its characters, locations and props, each with an optional reference image; its music and sounds; and its documents (see `docs/api.md`). Creating a project goes back home.

- **Layout.** Each part of the form is a numbered section card (`section.tsx`, numbered by a CSS counter), listed with its counts in a rail beside the form that marks the one being read (a row of chips on narrow screens). A clapperboard "slate" at the top and the action bar kept at the bottom of the window sum up the project so far. The colors are the tokens in `globals.css` (see Themes above).
- **The API's rules.** The page loads `GET /project-rules` with the models and gives it to the form (`rules.tsx`, read with `useRules()`): the document, track and voice recording limits, the audio formats, the model types to choose and the track kinds with their labels and examples. The Server Action loads it again to check what it receives. Only what's the client's own, such as the image limits and the request size limits, is in `src/lib/project-form.ts`.
- **Aspect ratios** are the ones both default models (image and video) can make, from `GET /models`, because the keyframe and video steps refuse a ratio their model can't produce. When the catalog lists none in common, 16:9, 9:16 and 1:1 are offered.
- **Images** can be PNG, JPEG or WebP, up to 10 MB each and 50 MB in all. The Server Action converts them to PNG with sharp (`src/lib/images.ts`), turned upright from their EXIF orientation, since the API stores every reference image as `.png`. The limits are in `src/lib/project-form.ts`; the request limits in `next.config.ts` (`serverActions.bodySizeLimit` and `proxyClientMaxBodySize`) have to stay above them.
- **Props** marked "Must match exactly" (a product, logo or packaging) need an image, which the form checks, and get no "Suggest image" button: the API never draws one.
- **Music and sounds** are the project's tracks: music, sound effects or ambience, each of the whole project or belonging to one of its characters, locations or props ("Belongs to"). Their audio is uploaded, or made with "Generate audio" by the chosen music or sound model from the track's name, description and length, played in the form, and used or dismissed like a suggestion. The length is capped at the model's `max_seconds`. Removing an entry makes its tracks the whole project's again. Files are sent as they are, up to the API's limit each and 60 MB in all; the form only checks the file's extension against the API's audio formats, and the API reads the file itself.
- **Documents** are typed or pasted, or loaded from a `.txt` or `.md` file into the text box, up to 20,000 characters each and 60,000 in all. Line breaks arrive as CRLF through multipart encoding, so the action turns them back into LF.
- **Names** become IDs the way the API makes them (lowercase, only `a-z` and `0-9`), so the form refuses two names that would clash within one list (characters, locations, props, tracks or documents), and names or titles without a Latin letter or digit.
- **Suggestions.** Each text field has a "Suggest" link (tracks' names and descriptions too), and each character, location and prop a "Suggest image" button. The `suggestField` Server Action sends the form's text as it is (no images) to `POST /suggestions` (see `docs/api.md`) and shows the suggestion under the field to use or dismiss. Suggested images are converted to PNG in the action, like chosen ones, and used as the entry's image.
- **One request per part.** The action creates the project, then each character, location and prop (uploading its image), then each track and document. If any of that fails, it deletes the project again and shows why, and the form keeps everything that was filled in (it's sent without `<form action>`, which would clear the fields and chosen files).

## Editing a project

`/projects/{id}/edit` (`src/app/(app)/projects/[id]/edit/`) is the same form, started from the project as saved (`src/lib/saved-project.ts`), with its title as the heading and "Save changes" to send it. An unknown project is a 404.

- **What's saved shows as saved.** Reference images and voice recordings show the file in use, and tracks their audio, through `/files/...` (`src/app/files/[...path]/route.ts`). The browser can't call the API, so that route loads a project's file from it with the session's token: only reference images, tracks and voice recordings, with range requests passed on so audio can seek. A chosen image replaces the saved one; there's no deleting a saved one.
- **Removing and replacing.** Anything can be removed, saved or not: a saved character, location, prop or extra image is deleted with its reference images when the form is saved, and a deleted entry's tracks become the whole project's. A saved track can change kind and get new audio, uploaded or generated, which keeps its ID; its saved audio plays until a file replaces it.
- **Asking first.** The page loads what the scenes' scripts use (`GET /projects/{id}/script-uses`). Removing a saved entry, extra image or track that a script uses asks first, in a dialog (`remove-button.tsx`), naming the scripts ("The scripts of scenes 1 and 3 use Mara"), since saving makes them stale; Keep (or Escape) leaves it. Changing a used track's kind says so under it. What no script uses is removed at once.
- **Models** are chosen per type, like a new project's, though the API keeps one per step: the form starts from the model of each type's first step (`modelsByType` in `src/lib/project-form.ts`), and saving sets the chosen model on each step of the type that uses another (`GET /project-rules`' `model_steps`). A saved model that can't run any more isn't offered, and the type starts from its default instead; a saved aspect ratio stays on offer even if the models can't make it, until another model is chosen.
- **Voices** are per speech platform: each speaker starts with their voice on the chosen model's platform, and choosing another speech model shows their voice on its platform, if they have one. Choosing the default voice for a speaker who has another sets the default's ID, since a voice can't be unset.
- **Saving only what changed.** The `saveProject` action loads the project again and compares. It first deletes what was removed (entries, extra images, tracks and documents), so a new one can take a removed one's name, then patches the fields that differ, adds what's new (uploading the images chosen), replaces the audio of tracks given a file, and sets changed voices and models. Nothing is sent for what didn't change.
- **No rollback.** Each change is its own request, so one that fails leaves those before it saved. The project's `version` tells whether any did, and then the error says so and suggests reloading. Sending the form again can't add anything twice, since the API refuses an ID that's taken.
- **Keys.** The form's list items have keys, from `newKey()` (`keys.ts`) for new ones. The saved ones' keys count down from -1, the same on the server and in the browser, since a track's owner is rendered by its key.

## Sessions

- `src/proxy.ts` sends requests without a session cookie to `/login`. It doesn't check the session, so it's only a shortcut.
- Pages check the session with the API: `requireUser()` (`src/lib/session.ts`) sends a visitor who isn't logged in to `/login`, and a user with a generated password to `/change-password`. Every new page should call it, and go in `src/app/(app)/` unless it's for logged-out visitors.
- The login and change-password forms are Server Actions next to their pages (`actions.ts`), so they also work without JavaScript.
