# Local models

The **Local** platform runs open-weight models on this machine's GPU instead of calling a provider. Its clients are in `server/clients/local_client/`, and its models are in the catalog like any other (see `docs/model-catalog.md`). Projects choose them per step, as they choose any other model.

| Model | Type | Hugging Face repo | License |
|---|---|---|---|
| `qwen-image-2.1-turbo` | image | [Qwen/Qwen-Image-2.1-Turbo](https://huggingface.co/Qwen/Qwen-Image-2.1-Turbo) | Qwen Research License: **non-commercial use only** |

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

## Running it

The libraries are the server's optional `local` extra. With Docker Compose, which needs the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html):

```sh
docker compose -f compose.yaml -f compose.gpu.yaml up -d --build
docker compose -f compose.yaml -f compose.gpu.yaml run --rm worker hf download Qwen/Qwen-Image-2.1-Turbo
```

`COMPOSE_FILE=compose.yaml:compose.gpu.yaml` in `.env` saves passing `-f` every time. The download (about 33 GB) goes in the `huggingface` volume and is shared by the API and the workers. Without it, the first generation downloads the weights itself, which can take long enough for the job to fail.

From the venv:

```sh
.venv/bin/pip install --extra-index-url https://download.pytorch.org/whl/cu130 -e "server[local]"
.venv/bin/hf download Qwen/Qwen-Image-2.1-Turbo
```

The tests don't need the extra: they replace the model.

## Things to know

- **Each process loads its own copy.** The API (which runs image suggestions) and every worker load the model on its first use and keep it. Don't scale the workers up with local models: each one takes another 13 GB of RAM, and they share one GPU.
- **The first generation in a process is slower**, since it loads and quantizes the weights. Later ones take only the 8 steps.
- **The `.venv` needs space.** The extra adds about 6 GB of libraries; if `/tmp` is small, point pip's temporary files elsewhere with `TMPDIR`.
- **One generation at a time per process.** Generations wait for each other rather than share the GPU.
