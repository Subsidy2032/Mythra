"""Makes images with Dola Seedream 5.5, through ModelArk's image endpoint: from the prompt alone, or with reference
images (as a shot's keyframe is, with the bible's images of what's in it), which the prompt already names in the order
they're sent ("Reference images, in order: 1. Mara").

ModelArk charges an image by the images it makes, at a price set by their size, and by the reference images it's
sent; the answer reports both (usage.generated_images and usage.input_images).
"""

import base64
from typing import Any

from server.clients.byteplus_client import modelark_api
from server.clients.byteplus_client.byteplus_client import BytePlusClient
from server.clients.image_files import image_type
from server.clients.payloads import ImageInput
from server.clients.usage import Size, Usage
from server.constants.ai_platforms import Model, ModelType

# Width and height for each aspect ratio: the documentation's recommended sizes for "1.5K", about 2.4 MP, the largest
# that's still priced as 1K. Sides can be anything from 921,600 to 8,294,400 pixels in all, at 1:16 to 16:1.
SIZES = {
    "16:9": (2048, 1152),
    "9:16": (1152, 2048),
    "1:1": (1536, 1536),
    "4:3": (1792, 1344),
    "3:4": (1344, 1792),
    "3:2": (1872, 1248),
    "2:3": (1248, 1872),
    "21:9": (2352, 1008),
}
DEFAULT_ASPECT_RATIO = "1:1"
# The most reference images Seedream 5.5 takes.
MAX_REFERENCE_IMAGES = 10


class BytePlusImageClient(BytePlusClient[ImageInput, bytes], model_type=ModelType.IMAGE):
    METERS = ("images", "input_images")
    MODELS = (
        Model(
            "byteplus", "dola-seedream-5-5-261028", ModelType.IMAGE, max_reference_images=MAX_REFERENCE_IMAGES,
            aspect_ratios=tuple(SIZES),
            notes="From the API reference and the model's tutorial as ModelArk's console serves them "
            "(https://ai.byteplus.com/ark/region:ap-southeast-1/docs/image-generation-api and .../docs/seedream-5-5, "
            "read 2026-12-23); not yet tried in a call. POST /images/generations, answered with the image (as "
            "b64_json, PNG by default for 5.5). Takes up to 10 reference images (image, as data: URLs, up to 30 MB "
            "and 6000x6000 each, at 1:16 to 16:1), and a size as 1K, 1.5K or 2K or as WIDTHxHEIGHT from 921,600 to "
            "8,294,400 pixels: made at the documentation's 1.5K sizes. Its own options: background (auto, "
            "transparent or opaque; opaque is sent, so a plain background isn't made transparent), a watermark "
            "(on by default, turned off), and layer decomposition, which isn't used. No seed is documented. 50 "
            "images a minute by default. The model has to be activated in the account's console.",
        ),
    )

    def generate(self, input_data: ImageInput, seed: int | None = None) -> bytes:
        answer = modelark_api.generate_image(self.api_key(), request_body(self.model.id, input_data))
        self.usage = billed(answer)
        return output_image(answer)

    def expected_usage(self, size: Size) -> Usage:
        return {"images": 1, "input_images": size.images}


def request_body(model_id: str, input_data: ImageInput) -> dict[str, Any]:
    width, height = SIZES[input_data.aspect_ratio or DEFAULT_ASPECT_RATIO]
    body: dict[str, Any] = {
        "model": model_id,
        "prompt": input_data.prompt,
        "size": f"{width}x{height}",
        "response_format": "b64_json",
        # Image takes are saved as PNG.
        "output_format": "png",
        # Left to the model, a reference "on a plain background" can come back transparent.
        "background": "opaque",
        "watermark": False,
    }
    if input_data.reference_images:
        body["image"] = [
            f"data:{image_type(image)};base64,{base64.b64encode(image).decode()}"
            for image in input_data.reference_images
        ]
    return body


def billed(answer: dict[str, Any]) -> Usage | None:
    """The images the answer says were made and sent, or None if it doesn't say."""
    usage = answer.get("usage")
    if not isinstance(usage, dict) or not isinstance(usage.get("generated_images"), int):
        return None
    return {"images": usage["generated_images"], "input_images": usage.get("input_images") or 0}


def output_image(answer: dict[str, Any]) -> bytes:
    """The image in the API's answer, or an error saying why there's none."""
    for image in answer.get("data") or []:
        if isinstance(image, dict) and image.get("b64_json"):
            return base64.b64decode(image["b64_json"])
    error = answer.get("error") or {}
    code, message = error.get("code"), error.get("message")
    detail = f"BytePlus answered without an image: {message or 'no reason given'} ({code or 'no code'})"
    raise modelark_api.ModelArkApiError(modelark_api.code_kind(code, "failed"), detail, message)
