from server.clients.local_client import qwen_image
from server.clients.local_client.local_client import LocalClient
from server.clients.payloads import ImageInput
from server.constants.ai_platforms import ModelType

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
    def generate(self, input_data: ImageInput, seed: int | None = None) -> bytes:
        width, height = SIZES[input_data.aspect_ratio or DEFAULT_ASPECT_RATIO]
        return qwen_image.generate(
            REPOS[self.model.id], input_data.prompt, width, height, input_data.reference_images, seed
        )
