# Local models

The **Local** platform runs open-weight models on this machine instead of calling a provider. Its clients are in `server/clients/local_client/`, and its models are in the catalog like any other (see `docs/model-catalog.md`). Projects choose them per step, as they choose any other model.

| Model | Type | Runs in | Weights | License |
|---|---|---|---|---|
| `qwen-image-2.1-turbo` | image | the API and workers, on the GPU | [Qwen/Qwen-Image-2.1-Turbo](https://huggingface.co/Qwen/Qwen-Image-2.1-Turbo) | Qwen Research License: **non-commercial use only** |
| `qwen3.5-9b` | text | the `ollama` service, on the GPU | [qwen3.5:9b](https://ollama.com/library/qwen3.5) | Apache 2.0 |
| `kokoro-82m` | speech | the API and workers, on the CPU | [hexgrad/Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) | Apache 2.0 |

They're for trying Mythra out without paying a provider, not for the best results.

## Qwen-Image-2.1-Turbo

Qwen-Image-2.1 led the open-weight models on the Artificial Analysis text-to-image leaderboard in October 2026. Turbo is the same 7B model distilled to 8 steps. It takes a seed and up to 3 reference images (the model takes 10, capped to keep memory down), and makes images of about one megapixel in the ratios listed in the catalog (`SIZES` in `local_image_client.py`).

Unquantized, its weights take about 32 GB. To leave a good part of a 16 GB GPU free, `qwen_image.py`:

- loads the transformer as int8 (torchao) and the text encoder as 4-bit nf4 (bitsandbytes)
- keeps only the component in use on the GPU (model CPU offload)
- reads reference images at about 512×512 (`REFERENCE_RESOLUTION`)

The weights stay in RAM, about 13 GB, as long as the process runs. Measured on an RTX 5080 (16 GB) at about 1 MP:

| | Peak VRAM | Time |
|---|---|---|
| First image in a process (loads the model) | 7.3 GB | 33 s |
| Each later image | 7.3 GB | 11 s |
| With 3 reference images | 9.8 GB | 13 s |

Reference images read at the output's size instead cost about 2.5 GB each: two pushed the peak to 13 GB.

## Qwen3.5-9B

Ollama runs it, as a separate service that the API and workers call over HTTP (`ollama_text.py`, at `MYTHRA_OLLAMA_URL`). Each request gives it 32K tokens of context (enough for a project's documents), passes the seed when there is one, and unloads the model as soon as it answers (`keep_alive` 0), so it doesn't hold VRAM that images need.

Thinking is on. Without it, the model wrote well-formed scripts that broke the script's rules: all three test scripts showed a prop in shots without declaring it in `new_props`, so the step rejected them. With it, all three were valid. Measured on an RTX 5080, including loading the model each time:

| | Time | Valid |
|---|---|---|
| A scene's script (3,700-character prompt) | 65–78 s | 3 of 3 |
| A suggestion (title, style, voice) | 19–40 s | all |

It peaked at 7.9 GB of VRAM. Without thinking, suggestions took about 3 s, but scripts failed. Ollama offers this model only thinking on or off.

Text clients only get a prompt, not a JSON schema, so the model isn't held to the script's format: it's asked for "only a JSON object", like any text model. A script it gets wrong fails the step, which can be run again with another seed.

## Kokoro-82M

A small text-to-speech model that runs on the CPU, so it never competes with the image model for the GPU (`kokoro_speech.py`). It offers its 28 English voices, American and British, and `af_heart`, its best, is the Local platform's default voice. It can't clone voices and takes no seed: the same line and voice always sound the same. Lines are saved as MP3. A 5-second line takes 1–2 s once the model is loaded (about 5 s for the first line in a process).

Its weights and voices are PyTorch `.pth`/`.pt` files rather than safetensors. Kokoro loads them with `torch.load(weights_only=True)`, which only accepts tensors and plain data, never code.

## Running it

The libraries are the server's optional `local` extra. With Docker Compose, which needs the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html):

```sh
docker compose -f compose.yaml -f compose.gpu.yaml up -d --build
docker compose -f compose.yaml -f compose.gpu.yaml run --rm worker hf download Qwen/Qwen-Image-2.1-Turbo
docker compose -f compose.yaml -f compose.gpu.yaml run --rm worker hf download hexgrad/Kokoro-82M
docker compose -f compose.yaml -f compose.gpu.yaml exec ollama ollama pull qwen3.5:9b
```

`COMPOSE_FILE=compose.yaml:compose.gpu.yaml` in `.env` saves passing `-f` every time. The Hugging Face downloads (about 33 GB and 0.3 GB) go in the `huggingface` volume and are shared by the API and the workers; Ollama keeps its models (about 7 GB) in the `ollama` volume. Without them, the first generation downloads the weights itself, which can take long enough for the job to fail.

From the venv, with [Ollama](https://ollama.com/download) installed on the host (it listens on `MYTHRA_OLLAMA_URL`'s default):

```sh
.venv/bin/pip install --extra-index-url https://download.pytorch.org/whl/cu130 -e "server[local]"
.venv/bin/hf download Qwen/Qwen-Image-2.1-Turbo
.venv/bin/hf download hexgrad/Kokoro-82M
ollama pull qwen3.5:9b
```

The tests don't need the extra: they replace the model.

## Things to know

- **Each process loads its own copy.** The API (which runs suggestions) and every worker load the image and speech models on their first use and keep them. Don't scale the workers up with local models: each one takes another 13 GB of RAM, and they share one GPU. Ollama is shared, so the text model is loaded once at a time.
- **Text and images share the GPU.** A text request loads about 8 GB while it runs. If an image is being made at the same time (a suggestion in the API during a job in the worker, say), the two can run out of VRAM together.
- **The first generation in a process is slower**, since it loads and quantizes the weights. Later ones take only the 8 steps.
- **The `.venv` needs space.** The extra adds about 6 GB of libraries; if `/tmp` is small, point pip's temporary files elsewhere with `TMPDIR`.
- **One generation at a time per process.** Generations wait for each other rather than share the GPU.
