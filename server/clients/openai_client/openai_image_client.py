"""Makes images with OpenAI's GPT Image 2.5 models: from the prompt alone, or with reference images (as a shot's
keyframe is, with the bible's images of what's in it).

With references, the request goes to the edits endpoint, which takes them as images to work from, in order; the
prompt already says what each one shows, numbered in that order.
"""

import base64
from typing import Any

from server.clients.image_files import image_type
from server.clients.openai_client import openai_api
from server.clients.openai_client.openai_client import OpenAIClient
from server.clients.payloads import ImageInput
from server.constants.ai_platforms import Model, ModelType

# Width and height for each aspect ratio, at about 1.3 MP as in OpenAI's own example (1536x864); the 3:2 and 1:1
# sizes are its standard ones. Sides must be multiples of 16, within 655,360 to 8,294,400 pixels in all.
SIZES = {
    "16:9": (1536, 864),
    "9:16": (864, 1536),
    "1:1": (1024, 1024),
    "4:3": (1344, 1008),
    "3:4": (1008, 1344),
    "3:2": (1536, 1024),
    "2:3": (1024, 1536),
}
DEFAULT_ASPECT_RATIO = "1:1"
# The highest quality every GPT Image model has; the 2.5 models also have xhigh and max, at more output tokens.
QUALITY = "high"
# The API takes up to 16 images to work from.
MAX_REFERENCE_IMAGES = 16

_VERIFIED = (
    "Verified against https://developers.openai.com/api/reference/resources/images/methods/generate, .../edit, "
    "https://developers.openai.com/api/docs/guides/image-generation, the model's page and calls to the API on "
    "2026-10-28 (Sunburst from a prompt at 1536x864 in 32 s, Flare with a reference at 864x1536 in 22 s; both PNG). "
    "Takes up to 16 reference images (edits endpoint), any size with sides in multiples of 16 from 1:3 to 3:1; made "
    "at about 1.3 MP in high quality. No seed. Priced by tokens: $8/1M image input, $30/1M image output. Needs a "
    "verified organization."
)


class OpenAIImageClient(OpenAIClient[ImageInput, bytes], model_type=ModelType.IMAGE):
    MODELS = (
        Model(
            "openai", "gpt-image-2.5-sunburst", ModelType.IMAGE, max_reference_images=MAX_REFERENCE_IMAGES,
            aspect_ratios=tuple(SIZES), notes=f"{_VERIFIED} OpenAI's most capable image model, for precise edits.",
        ),
        Model(
            "openai", "gpt-image-2.5-flare", ModelType.IMAGE, max_reference_images=MAX_REFERENCE_IMAGES,
            aspect_ratios=tuple(SIZES), notes=f"{_VERIFIED} The faster model, for everyday images.",
        ),
    )

    def generate(self, input_data: ImageInput, seed: int | None = None) -> bytes:
        path = "/images/edits" if input_data.reference_images else "/images/generations"
        answer = openai_api.post(path, request_body(self.model.id, input_data), self.api_key())
        return output_image(answer)


def request_body(model_id: str, input_data: ImageInput) -> dict[str, Any]:
    width, height = SIZES[input_data.aspect_ratio or DEFAULT_ASPECT_RATIO]
    body: dict[str, Any] = {
        "model": model_id,
        "prompt": input_data.prompt,
        "size": f"{width}x{height}",
        "quality": QUALITY,
        # Image takes are saved as PNG.
        "output_format": "png",
        "n": 1,
    }
    if input_data.reference_images:
        body["images"] = [
            {"image_url": f"data:{image_type(image)};base64,{base64.b64encode(image).decode()}"}
            for image in input_data.reference_images
        ]
    return body


def output_image(answer: dict[str, Any]) -> bytes:
    """The image in the API's answer, or an error saying it had none."""
    for image in answer.get("data") or []:
        if image.get("b64_json"):
            return base64.b64decode(image["b64_json"])
    raise openai_api.OpenAIApiError("The OpenAI API answered without an image")
