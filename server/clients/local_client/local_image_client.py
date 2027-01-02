from server.clients.local_client import qwen_image
from server.clients.local_client.local_client import LocalClient
from server.clients.payloads import ImageInput
from server.constants.ai_platforms import Model, ModelType

# Hugging Face repo of each local image model, by its catalog id.
REPOS = {
    "qwen-image-2.1-turbo": "Qwen/Qwen-Image-2.1-Turbo",
}

# Width and height for each aspect ratio: about one megapixel, a quarter of the model's 2048x2048 presets, to keep
# memory and time down. Sides are multiples of 32, as the pipeline requires.
SIZES = {
    "1:1": (1024, 1024),
    "16:9": (1344, 768),
    "9:16": (768, 1344),
    "4:3": (1184, 896),
    "3:4": (896, 1184),
    "3:2": (1248, 832),
    "2:3": (832, 1248),
}
DEFAULT_ASPECT_RATIO = "1:1"


class LocalImageClient(LocalClient[ImageInput, bytes], model_type=ModelType.IMAGE):
    # What qwen_image.py imports to run its models.
    LIBRARIES = ("torch", "diffusers", "torchao", "transformers", "PIL")
    MODELS = (
        Model(
            "local", "qwen-image-2.1-turbo", ModelType.IMAGE, max_reference_images=3,
            aspect_ratios=("16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3"), supports_seed=True,
            notes="Verified against https://huggingface.co/Qwen/Qwen-Image-2.1-Turbo and diffusers 0.41.0's "
            "QwenImage21Pipeline on 2026-10-19. Qwen Research License: non-commercial use only. Takes up to 10 "
            "reference images; capped at 3 to keep VRAM down. Aspect ratios are the model's presets, made at about "
            "1 MP.",
        ),
    )

    @classmethod
    def still_runs(cls, model_id: str) -> bool:
        # generate() looks the model's repository up by its ID.
        return model_id in REPOS

    def generate(self, input_data: ImageInput, seed: int | None = None) -> bytes:
        width, height = SIZES[input_data.aspect_ratio or DEFAULT_ASPECT_RATIO]
        return qwen_image.generate(
            REPOS[self.model.id], input_data.prompt, width, height, input_data.reference_images, seed
        )
