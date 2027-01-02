# Mythra

Mythra makes short films and commercials from a premise. It writes a script and makes reference images, voices, music, sound effects and video clips with AI models, then puts them together scene by scene. You can review and edit each step: accept a take or ask for another, rewrite the script, ask for changes to an image or a video, and recut a scene in the editor.

## Running it

You need Docker with Compose 2.24 or later. In a new folder:

```sh
curl -fsSLO https://github.com/Subsidy2032/Mythra/releases/latest/download/compose.yaml
docker compose up -d
docker compose logs api | grep "first user"   # the generated password of the mythra user
```

In Windows PowerShell, type `curl.exe` instead of `curl`, and find the password with `Select-String` instead of `grep`:

```powershell
docker compose logs api | Select-String "first user"
```

Open https://localhost:9743, log in as `mythra` with that password, and choose a new one. The certificate comes from Caddy's own local CA, so the browser warns until you trust it; `docs/client.md` (HTTPS) shows how.

New projects start on the Mock platform, so you can walk through a whole project without any API keys. Add the keys you have on the settings page (the gear in the app bar), which tests each with its provider; their models can then be chosen in a project's form, with nothing to restart. The settings page also chooses the models new projects start with. Keys are kept in the database, encrypted with a secret key that `migrate` makes on the first start in the `secret` volume: back it up with the database, since without it the keys have to be entered again.

Everything is published on localhost only, and `docs/client.md` explains how to reach the client from other machines. `docs/releases.md` covers updating to a newer release, and changing settings.

### From the code

To build the images yourself instead, to change the code or run local models:

```sh
git clone https://github.com/Subsidy2032/Mythra.git
cd Mythra
cp .env.example .env            # change the database password
docker compose up -d --build
```

`.env.example` describes every setting. To run local models, whose libraries the ready-made images don't have, add `compose.gpu.yaml` (it needs the NVIDIA Container Toolkit), and set `MYTHRA_SERVER_EXTRAS=local` in `.env` so every build of the server image has their libraries:

```sh
docker compose -f compose.yaml -f compose.gpu.yaml up -d --build
```

### A public demo

`compose.demo.yaml` runs Mythra as a public website where anyone can try it as a guest, without an account or API keys: only the mock models run, there's no settings page, and each guest sees only their own projects, which are deleted after a day. `docs/demo.md` covers running it and what a guest may use.

## Example

*Lost Property* is about a minute long, in two scenes. Mythra made it from a two-sentence premise: on a rainy night, the clerk in a train station's lost property office tells a little girl that nobody keeps a balloon lost a summer ago, then opens the back room, where lost things wait however long it takes. Some takes were fixed by hand in the app; the rest are as the models made them.

https://github.com/user-attachments/assets/3a844968-016e-45f7-9ebc-4b1d67f6b51e

## In the app

**A scene's storyboard.** Each shot is a row with its voice, keyframe, end frame, video, lip sync and sound effects, each with its state, its takes and what the shot has cost so far. The transitions between shots sit between the rows.

![Scene 2's storyboard](docs/screenshots/storyboard.png)

**A take panel.** Every take of an output, with the model that made it, its seed and its cost. Images, clips and sounds can be compared side by side, with the clips playing in step, to pick the best take. A take can be made again, or changed by describing the change, with the reference images the model gets. This is how scene 1's close-ups of Mira were fixed: they're drawn from the office's "Customer side" image instead of its main one.

![The take panel of a shot's video](docs/screenshots/take-panel.png)

**The editor.** The scene's shots, lines, sound effects, ambience and music on a timeline, to trim, move, mix, and set the transitions between shots.

![Scene 2 in the editor](docs/screenshots/editor.png)

**The production bible.** The characters, locations and props, each with reference images that keep it the same from shot to shot. A location can have more than one image, each with a description of what it shows, such as the office seen from the customer's side.

![The locations in the project's bible](docs/screenshots/bible.png)

## How it works

A project starts from a premise, a style and a bible of its characters, locations and props. Its **workflow** decides which steps make it and in what order. Three come with Mythra (`server/workflows/`):

- **Film**: a film told in scenes, each cut together from shots.
- **Commercial campaign**: a campaign of spots, with the product as a prop that must match exactly, a jingle, and an end card.
- **Single clip**: short clips, each a single shot without cuts.

A film runs these steps for each scene:

1. **Script**: the scene's shots and lines.
2. **Reference images** of the characters, locations and props, so they look the same from shot to shot. Running a scene doesn't make them: they're made and checked first, and the shots that use them wait for them.
3. **Voice**: each line, spoken.
4. **Keyframe** and **end frame**: the first frame of each shot, and its last where the script gives one.
5. **Video**: each shot's clip, from its keyframe and reference images.
6. **Lip sync** for lines said on screen.
7. **Sound effects**, **ambience** and **music**.
8. **Subtitles** and **assembly**: the scene, cut and mixed.

Each step's model is chosen per project. A step's outputs are kept as takes, so you can compare them and pick one, and a change to something an output was made from marks it out of date rather than remaking it.

## Models

Each platform has a client in `server/clients/`, which lists the models it runs. A provider's models can run once its API key is set on the settings page:

| Platform | Needs an API key |
|---|---|
| Anthropic | yes |
| OpenAI | yes |
| Google (Gemini) | yes |
| ElevenLabs | yes |
| Kling | yes |
| sync.so | yes |
| BytePlus ModelArk | yes |
| OpenRouter (Alibaba's HappyWan) | yes |
| Local (open-weight models on your GPU) | no |
| Mock (placeholder media, for trying it out) | no |

Mythra records what each call costs, from the prices in `server/model_prices.toml`, and shows what a scene is expected to cost before you run it.

The **Local** platform runs open-weight models for text, images, speech, music, sound and video on this machine (see `docs/local-models.md`). It needs an NVIDIA GPU; it was measured on one with 16 GB. Some of those models' licenses don't allow commercial use, or only under conditions; the table in that doc lists them.

## Layout

- `server/`: Python. The HTTP API (`api/`, FastAPI), the production pipeline (`production/`: steps, jobs, the worker), one client per model provider (`clients/`), the database (`db/`, SQLAlchemy and Alembic) and costs (`costs/`).
- `client/`: the web client, Next.js and React. It talks to the API from the Next server only.
- `docs/`: how it works.
- `compose.yaml`, `compose.release.yaml`, `compose.dev.yaml`, `compose.gpu.yaml`, `compose.demo.yaml`: PostgreSQL, the API, the workers, the client and Caddy, in Docker.

## Documentation

- [`docs/api.md`](docs/api.md): the HTTP API, jobs, takes, costs and errors.
- [`docs/workflows.md`](docs/workflows.md): workflows, and how to write one.
- [`docs/editor.md`](docs/editor.md): every option in the scene editor, for someone using it.
- [`docs/client.md`](docs/client.md): the web client, and how to run and test it.
- [`docs/model-catalog.md`](docs/model-catalog.md): the model catalog, adding a client, usage limits and prices.
- [`docs/local-models.md`](docs/local-models.md): the Local platform's models, and what they need.
- [`docs/demo.md`](docs/demo.md): running a public demo on the mock models.
- [`docs/releases.md`](docs/releases.md): running a release's ready-made images, and making a release.
- [`docs/backlog.md`](docs/backlog.md): what's deliberately left for later.

## Development

`compose.dev.yaml` runs the client with hot reload, and the API and workers from the mounted `server/` folder:

```sh
docker compose -f compose.yaml -f compose.dev.yaml up -d --build
docker compose restart api worker     # after changing server code; the server doesn't reload by itself
```

The top of `compose.dev.yaml` covers migrations and dependency changes.

**Tests.** The server's checks (Ruff, Pyright and pytest) run in Docker: `scripts/server-tests.sh` (some minutes, split over the machine's cores). The client's run on the host, from `client/`: `npm test`, `npm run lint`, `npm run typecheck`, and `npx playwright test` for the end-to-end tests, which run against a fake API. GitHub Actions runs both on every pull request and every push to `main` (`.github/workflows/checks.yml`), and before a release's images are published, without retrying a failed test.

`CLAUDE.md` has the project's conventions.

## License

Mythra is under the MIT License (see `LICENSE`).

It doesn't cover what Mythra uses, which is under its own terms:
- **The local models.** Their weights are downloaded, not shipped, and each comes under its own license. `docs/local-models.md` lists them: Qwen-Image's is for non-commercial use only, LTX-2.5's and Stable Audio 3's have revenue limits, and Stable Audio 3 asks for "Powered by Stability AI" to be shown. That list is a summary and may have mistakes or be out of date, so check each model's license on its own page before relying on it.
- **FFmpeg.** The server reads and writes video with PyAV, whose wheels include FFmpeg under the LGPL, as a separate, unchanged library. The server image includes them.
- **The face models.** The server image includes OpenCV's YuNet (MIT) and SFace (Apache 2.0), unchanged, from [opencv_zoo](https://github.com/opencv/opencv_zoo).
- **The providers.** What you make with a provider's models is governed by that provider's terms.
