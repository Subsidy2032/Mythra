# Local models

The **Local** platform runs open-weight models on this machine instead of calling a provider. Its clients are in `server/clients/local_client/`, and its models are in the catalog like any other (see `docs/model-catalog.md`). Projects choose them per step, as they choose any other model.

| Model | Type | Runs in | Weights | License |
|---|---|---|---|---|
| `qwen-image-2.1-turbo` | image | the API and workers, on the GPU | [Qwen/Qwen-Image-2.1-Turbo](https://huggingface.co/Qwen/Qwen-Image-2.1-Turbo) | Qwen Research License: **non-commercial use only** |
| `qwen3.5-9b` | text | the `ollama` service, on the GPU | [qwen3.5:9b](https://ollama.com/library/qwen3.5) | Apache 2.0 |
| `kokoro-82m` | speech | the API and workers, on the CPU | [hexgrad/Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) | Apache 2.0 |
| `acestep-v1.5-xl-turbo` | music | the API and workers, on the GPU | [ACE-Step/acestep-v15-xl-turbo-diffusers](https://huggingface.co/ACE-Step/acestep-v15-xl-turbo-diffusers) | MIT |
| `ltx-2.5-distilled` | video | the workers, on the GPU | [Lightricks/LTX-2.5-Diffusers](https://huggingface.co/Lightricks/LTX-2.5-Diffusers) (gated) | LTX-2.x Community License: free under US$10M annual revenue |
| `stable-audio-3-medium` | sound (effects and ambience) | the API and workers, on the GPU | [stabilityai/stable-audio-3-medium](https://huggingface.co/stabilityai/stable-audio-3-medium) (gated) | Stability AI Community License: free under US$1M annual revenue; **commercial use needs registering** with Stability |

They're for trying Mythra out without paying a provider, not for the best results.

Each model's weights come under its own license, which Mythra's MIT License doesn't cover. The License column, and the License note under Stable Audio 3 Medium, are summaries that may have mistakes or be out of date, so check each model's license on its page (the Weights link) before relying on it, above all for commercial use.

## Qwen-Image-2.1-Turbo

Qwen-Image-2.1 led the open-weight models on the Artificial Analysis text-to-image leaderboard in October 2026. Turbo is the same 7B model distilled to 8 steps. It takes a seed and up to 3 reference images (the model takes 10, capped to keep memory down), and makes images of about one megapixel in the ratios listed in the catalog (`SIZES` in `local_image_client.py`).

Unquantized, its weights take about 32 GB. To leave a good part of a 16 GB GPU free, `qwen_image.py`:

- loads the transformer as int8 (torchao) and the text encoder as 4-bit nf4 (bitsandbytes)
- keeps only the component in use on the GPU (model CPU offload)
- reads reference images at about 512×512 (`REFERENCE_RESOLUTION`)

The weights take about 13 GB of RAM while the model is loaded (see One model at a time, below). Measured on an RTX 5080 (16 GB) at about 1 MP:

| | Peak VRAM | Time |
|---|---|---|
| First image in a process (loads the model) | 7.3 GB | 33 s |
| Each later image | 7.3 GB | 11 s |
| With 3 reference images | 9.8 GB | 13 s |

Reference images read at the output's size instead cost about 2.5 GB each: two pushed the peak to 13 GB.

## Qwen3.5-9B

Ollama runs it, as a separate service that the API and workers call over HTTP (`ollama_text.py`, at `MYTHRA_OLLAMA_URL`). Each request gives it 32K tokens of context (enough for a project's documents), passes the seed when there is one, and unloads the model as soon as it answers (`keep_alive` 0), so it doesn't hold VRAM that images need.

Thinking is on for scripts and off for suggestions: callers ask for it with `TextInput.reasoning` (`server/clients/payloads.py`), which the script step sets. Without it, the model wrote well-formed scripts that broke the script's rules: all three test scripts showed a prop in shots without declaring it in `new_props`, so the step rejected them. With it, all three were valid. A suggestion doesn't need it: with thinking, one premise took 5,000 tokens (45 s), against 50 tokens without, for a premise as good. Measured on an RTX 5080, including loading the model each time:

| | Thinking | Time | Valid |
|---|---|---|---|
| A scene's script (3,700-character prompt) | on | 65–78 s | 3 of 3 |
| A suggestion (title, premise, style, voice) | off | 3–4 s | all |

It peaked at 7.9 GB of VRAM. Ollama offers this model only thinking on or off. The first request after the Ollama container starts takes about half a minute longer, while the GPU warms up.

Text clients only get a prompt, not a JSON schema, so the model isn't held to the script's format: it's asked for "only a JSON object", like any text model. A script it gets wrong fails the step, which can be run again with another seed.

Where models are listed and chosen, the server asks Ollama which models it has (`GET /api/tags`). While it isn't answering, or hasn't pulled the model, the model is listed as not installed, saying which, and can't be chosen. The page waits at most 1 second for the answer, which is kept for 10 (`LIST_SECONDS` and `KEPT_SECONDS` in `ollama_text.py`), so a started Ollama or a finished pull shows soon after. Running steps don't go by it: a project that already uses the model keeps it and its cost estimates, and a step calls Ollama whatever the last answer was.

A step, or a suggestion, that finds Ollama gone says to start it, or to correct the address in `MYTHRA_OLLAMA_URL` (without showing the address: the log has it, when it's one that's asked), and one that finds it without the model gives the command that pulls it. What answers there without being Ollama (a wrong path, another server, a redirect, a proxy whose Ollama is down) is told like Ollama being gone, and the log has the HTTP status, without what the other server said. It's known by not giving its reason as Ollama does, an `error` in words, so an answer in that form is taken for Ollama's, except a 404 that doesn't name the model and a 405. A 500 or a 429 without a reason may still be Ollama's, and only says to try again. Ollama answers 403 without a word to a request whose `Host` isn't one it knows, as through a proxy or a tunnel, so that's told like Ollama being gone too: have the proxy send `Host: localhost:11434`. The address must reach Ollama without a redirect: a step's request can't follow one, so the model is listed as not installed.

The address has to be `http://` or `https://`, then a host's name or IP address, then maybe a port and a path, as in `http://gpu-box:11434` or `https://example.com/ollama`. An IPv6 address goes in square brackets, with the `%` before a zone written `%25` (`http://[fe80::1%25eth0]:11434`); a name with letters outside ASCII is written in its `xn--` form; and a path can have letters, digits, `.`, `_`, `~` and `-`. Any other address isn't asked at all, by a step or for the list of models: one with a user name or password before the host (`http://user:password@host:11434`), with a `?key=` or a `#` after it, or with anything else that isn't plainly a host, a port and a path. Python's urllib would take a user name and password for part of the host's name and quote them in what it raises, and a password can't be told from a path by the text, so nothing that could hold one is let through. The model is then listed as not installed, saying that the address isn't one Mythra can ask, and a step or a suggestion tells it like Ollama being gone. When a step or a suggestion calls the model, the log says what's wrong with the address in fixed words (that it has an `@` in it, say) and never shows it, in whole or in part; listing the models logs nothing. An address that is asked is in the log whole, its host's name and its path included, so neither is the place for a secret.

A request that takes over 10 minutes (`TIMEOUT_SECONDS`) is told as `busy`: to try again in a few minutes, and if it keeps happening, that the model may be running on the CPU (`ollama ps` says, while a request runs; see Things to know), or to choose another text model. One that a proxy gave up on (504, or 524) is `busy` as well, and says to check that Ollama is running and that the proxy waits long enough: nothing comes until the whole answer is written, and many proxies wait only a minute (nginx's `proxy_read_timeout`). One whose Ollama stops partway is `busy` too, and only says to try again in a few minutes (see Errors in `docs/api.md`).

## Kokoro-82M

A small text-to-speech model that runs on the CPU, so it never competes with the image model for the GPU (`kokoro_speech.py`). It offers its 28 English voices, American and British, and `af_heart`, its best, is the Local platform's default voice. It can't clone voices and takes no seed: the same line and voice always sound the same. Lines are saved as MP3. A 5-second line takes 1–2 s once the model is loaded (about 5 s for the first line in a process).

Its weights and voices are PyTorch `.pth`/`.pt` files rather than safetensors. Kokoro loads them with `torch.load(weights_only=True)`, which only accepts tensors and plain data, never code.

## ACE-Step 1.5 XL Turbo

ACE-Step 1.5 is the open-weight music model most often recommended in 2026, and one of the few under a license that allows commercial use. XL Turbo is its 4B-parameter DiT distilled to 8 steps; diffusers 0.41.0 runs it as `AceStepPipeline` (`ace_step_music.py`). The repo revision is pinned in `local_music_client.py`.

- **Instrumental.** Every piece is asked for as instrumental (ACE-Step's `[Instrumental]` lyrics), since scores play under dialogue. The prompt is the music step's (or a track's) description.
- **Variations.** A reference track is passed as the pipeline's `reference_audio`, which conditions the timbre and style, so the catalog sets `supports_audio_reference`. Three tracks made from the same prompt measured much closer to the theme in spectrum with the theme as reference than without it. Reference tracks are read with soundfile and resampled to 48 kHz with soxr, so WAV, FLAC, Ogg, Opus and MP3 work, but M4A (which needs ffmpeg) is refused.
- **Seeds.** The same seed and request make the same file, byte for byte.
- **Lengths.** Upstream supports 10 seconds to 10 minutes (`max_seconds` 600). Shorter pieces work too: a 4 s cue came out at full level.
- **Output.** 48 kHz stereo, saved as MP3.

To leave room on a 16 GB GPU, the transformer is stored as int8 (torchao) and model CPU offload keeps only the component in use on the GPU. VAE tiling decodes long pieces in parts. Measured on an RTX 5080:

| | Peak VRAM | Time |
|---|---|---|
| First piece in a process (loads the model) | 4.3 GB | 15 s |
| 30 s of music | 4.5 GB | 3 s |
| 20 s with a reference track | 5.1 GB | 3 s |
| 5 min | 4.9 GB | 13 s |
| 10 min | 5.3 GB | 48 s |

It takes about 10.6 GB of RAM while loaded, and peaked at 16.7 GB while loading. The download is about 11 GB; `silence_latent.pt` in the repo is a pickled file only kept for debugging, so it's excluded.

## Stable Audio 3 Medium

Stability's open-weight text-to-audio model from May 2026 (1.4B), for sound effects and ambience; diffusers 0.41.0 runs it as `StableAudio3Pipeline` (`stable_audio_sound.py`).

- **License.** The Stability AI Community License allows research, non-commercial use, and commercial use by people and organizations under US$1M of annual revenue, who have to register with Stability first. A product or site that uses it has to show "Powered by Stability AI", ship the license with it, and follow Stability's Acceptable Use Policy. The license files are kept with the converted weights.
- **Gated.** The repo's terms have to be accepted on Hugging Face by the account whose `HF_TOKEN` is in `.env` (compose passes it to the API and workers).
- **Converted once.** Stability publishes it in its own format, not diffusers', so `prepare()` downloads the pinned revision and runs diffusers' conversion script on it (pinned to the v0.41.0 tag and checked against its SHA-256 before it runs). The result goes to `$HF_HOME/mythra/stable-audio-3-medium-<revision>`, which the API and workers share, and is moved into place whole. The first use does this by itself, or run it beforehand (below). It takes about 20 s after the 10 GB download, and the converted copy takes another 9.7 GB.
- **Why not small-sfx.** The 433M sound effect checkpoint is lighter and runs on the CPU, but its autoencoder (SAME-Small) doesn't fit diffusers' `AutoencoderSAME`: converting it fails on a decoder layer's shape.
- **Loops.** Ambience asks for a loop, which the model can't make. Its output fades in over about 1.5 s and ends in up to 1 s of silence, so a loop is made 4 s longer: the first 2 s and last 1 s are cut, and the last remaining second is crossfaded into the start (`make_loop` in `local_audio.py`). The level and the samples run on across the seam.
- **Seeds.** The same seed and prompt make the same file, byte for byte.
- **Lengths.** The model makes up to 380 s, but decoding takes memory in proportion to the length, with no tiled decode in diffusers' autoencoder: 3 GB at 20 s, 9 GB at 120 s, and about 21 GB at 380 s by the same rate. `max_seconds` is 120, so it fits a 16 GB GPU; scenes longer than that loop the ambience.
- **Output.** 44.1 kHz stereo, saved as MP3.

Measured on an RTX 5080:

| | Peak VRAM | Time |
|---|---|---|
| First sound in a process (loads the model) | 3.0 GB | 9 s |
| A 3 s effect | 3.0 GB | 1.7 s |
| 20 s of looping ambience | 3.0 GB | 1.7 s |
| 120 s of looping ambience | 9.1 GB | 5.6 s |

It takes about 8.8 GB of RAM while loaded, and peaked at 11.8 GB while loading.

## LTX-2.5 (distilled)

LTX-2.5 animates a shot from its keyframe (`ltx_video.py`), as the image-to-video model of diffusers 0.41.0 (`LTX2ImageToVideoPipeline`), on its distilled checkpoint: 8 steps without guidance. On the Artificial Analysis image-to-video leaderboard in October 2026, LTX-2.5 Fast ranked 19th, against Gemini Omni Flash's 4th, so it's for drafts and trying things out, without a provider's cost or its daily limit. The repo revision is pinned in `local_video_client.py`, and the repo is gated: the Hugging Face account of `HF_TOKEN` has to have accepted its license.

- **Only what it needs is downloaded:** about 66 GB of the repo's 174 GB (`FILES` in `ltx_video.py`), leaving out the prompt enhancer, the full transformer and the weights' second copies.
- **4-bit:** the 19B transformer and the Gemma 4 text encoder are stored as nf4 (bitsandbytes), and model CPU offload keeps only the component in use on the GPU. Both are quantized on the GPU as they load, so each is moved off it before the next loads: together they don't fit.
- **Clips of 3 or 4 s,** at 960×544 (16:9), 544×960 or 736×736, 24 fps. A 5 s clip ran out of GPU memory in the transformer, even with its feed-forward run in slices, so a line longer than 4 s needs its shot split. The model makes 8k + 1 frames, so a clip is made a little longer and cut.
- **Silent:** the model makes a soundtrack with each clip, which is dropped; only the frames are encoded (H.264, `video_files.mp4_from_frames`).
- **Starts from the keyframe** and takes no reference images, so it only animates what the keyframe shows.
- **Seeds repeat:** the same seed gave byte-identical clips.

Measured on an RTX 5080 (16 GB), for a 4 s clip:

| | Peak VRAM | Time |
|---|---|---|
| First clip in a process (loads the model) | 13.7 GB | 104 s |
| Each later clip | 13.7 GB | 76 s |

It takes about 31–36 GB of RAM while loaded (peaking at 38 GB), more than any other local model, so the worker unloads the others first (One model at a time, below). The API doesn't load it: nothing in the API makes videos.

## Running it

The libraries are the server's optional `local` extra. The image is built with the extras `MYTHRA_SERVER_EXTRAS` names in `.env`, so set it to `local`: `compose.gpu.yaml` falls back to it, but a build without that file (such as `docker compose -f compose.yaml -f compose.dev.yaml build`, which leaves `.env`'s `COMPOSE_FILE` out) would otherwise make an image without them, and once the containers were recreated from it the local models would be listed as not installed, and couldn't be chosen. The text model needs none of the libraries, only an Ollama that answers and has it, so it could still be listed as able to run. With Docker Compose, which needs the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html):

```sh
docker compose -f compose.yaml -f compose.gpu.yaml up -d --build
docker compose -f compose.yaml -f compose.gpu.yaml run --rm worker hf download Qwen/Qwen-Image-2.1-Turbo
docker compose -f compose.yaml -f compose.gpu.yaml run --rm worker hf download hexgrad/Kokoro-82M
docker compose -f compose.yaml -f compose.gpu.yaml run --rm worker hf download ACE-Step/acestep-v15-xl-turbo-diffusers --revision 200ba991ae448051e14b0183157e35c2d27c9fb0 --exclude silence_latent.pt
docker compose -f compose.yaml -f compose.gpu.yaml run --rm worker python -m server.clients.local_client.stable_audio_sound
docker compose -f compose.yaml -f compose.gpu.yaml run --rm worker python -m server.clients.local_client.ltx_video
docker compose -f compose.yaml -f compose.gpu.yaml exec ollama ollama pull qwen3.5:9b
```

`COMPOSE_FILE=compose.yaml:compose.gpu.yaml` in `.env` saves passing `-f` every time. The Hugging Face downloads (about 33 GB, 0.3 GB, 11 GB, 10 GB plus its 9.7 GB conversion, and 66 GB) go in the `huggingface` volume and are shared by the API and the workers; Ollama keeps its models (about 7 GB) in the `ollama` volume. Without them, the first generation downloads the weights itself, which can take long enough for the job to fail.

From the venv, with [Ollama](https://ollama.com/download) installed on the host (it listens on `MYTHRA_OLLAMA_URL`'s default):

```sh
.venv/bin/pip install --extra-index-url https://download.pytorch.org/whl/cu130 -e "server[local]"
.venv/bin/hf download Qwen/Qwen-Image-2.1-Turbo
.venv/bin/hf download hexgrad/Kokoro-82M
.venv/bin/hf download ACE-Step/acestep-v15-xl-turbo-diffusers --revision 200ba991ae448051e14b0183157e35c2d27c9fb0 --exclude silence_latent.pt
.venv/bin/python -m server.clients.local_client.stable_audio_sound
.venv/bin/python -m server.clients.local_client.ltx_video
ollama pull qwen3.5:9b
```

The tests don't need the extra: they replace the model, and count every client's libraries as installed (`missing_libraries` in `server/tests/conftest.py`), so they run the same with or without it. They never ask a real Ollama which models it has either: it counts as having them all (`ollama`, in the same file). One test reads the imports in the local clients' source, without importing any of the libraries, to check each client's `LIBRARIES` against what its modules import (`server/tests/test_client_libraries.py`).

## Things to know

- **The GPU is a CDI device.** `compose.gpu.yaml` gives the API, the workers and Ollama `nvidia.com/gpu=all` from the toolkit's CDI spec (`/var/run/cdi/nvidia.yaml`, which its `nvidia-cdi-refresh` service keeps up to date), not `gpus: all`. With Docker's systemd cgroup driver, a `systemctl daemon-reload`, which package upgrades run, took the GPU from containers that got it through `gpus`: `nvidia-smi` in them said `Failed to initialize NVML: Unknown Error`, Ollama logged `no CUDA-capable device is detected` and ran the text model on the CPU (`ollama ps` showed `100% CPU`, at about 7 tokens a second), and the other local models couldn't load. `nvidia-ctk cdi list` shows the devices the spec has. If a container loses the GPU anyway, `docker compose restart ollama api worker` gives it back.
- **One model at a time.** A process keeps at most one of the image, music and sound models loaded (`local_models.py`): using another unloads it first, and one unused for 10 minutes is unloaded too. A scene's run uses each model for a stretch (every keyframe, then every sound effect), so it rarely loads one twice. Measured in one process: 15.9–18.9 GB with the image model loaded, 11.2 GB after switching to music, 9.7 GB with sound, and 2.7 GB once nothing is loaded. Unloading also has glibc give the freed memory back (`malloc_trim`): without it, the process kept about 8 GB it no longer used. Kokoro (speech) is small and stays loaded.
- **Each process loads its own copy.** The API (which runs suggestions) and every worker each load the models they use, so the API and a worker can hold one model each at the same time, about 19 GB apiece at most. Don't scale the workers up with local models: each one takes that much again, and they share one GPU. One worker is enough anyway: it runs several jobs at once. Ollama is shared, so the text model is loaded once at a time.
- **Text, images, video and audio share the GPU.** A text request loads about 8 GB while it runs, an image up to 9.8 GB, a video clip 13.7 GB, music up to 5.3 GB and sound up to 9.1 GB. If two are made at the same time, they can run out of VRAM together; a video clip leaves room for almost nothing else. So jobs make one at a time: the models (text included, since Ollama runs it on the GPU) are the `local-gpu` group in `server/model_limits.toml`, with a limit of 1, across every worker. A suggestion in the API isn't a job, though, and can still overlap one.
- **The first generation in a process is slower**, since it loads and quantizes the weights. Later ones take only the 8 steps.
- **The `.venv` needs space.** The extra adds about 6 GB of libraries; if `/tmp` is small, point pip's temporary files elsewhere with `TMPDIR`.
- **One generation at a time.** Generations wait for each other rather than share the GPU: within a process for the pool (`local_models.py`), and across workers for the `local-gpu` limit. Kokoro runs on the CPU, outside the group, so lines can be spoken while an image is made.
