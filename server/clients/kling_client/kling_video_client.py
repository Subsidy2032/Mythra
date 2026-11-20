"""Makes videos with Kling 4.0, through its Omni Video endpoint, which takes a first frame and reference images.

The model always makes a soundtrack, and the API has no setting to leave it out. Mythra makes the voice, music and
sound itself, so the prompt asks for silence and the audio track is dropped from the file.
"""

import base64
from typing import Any

from server.clients.image_files import image_type
from server.clients.kling_client import kling_api
from server.clients.kling_client.kling_client import KlingClient
from server.clients.payloads import VideoInput
from server.clients.video_files import without_audio
from server.constants.ai_platforms import Model, ModelType

SILENCE = "Complete silence: no sound at all, no music, no ambience, no sound effects."
# 1080p costs half as much again (server/model_prices.toml prices 720p); 720p is what the other video models make.
RESOLUTION = "720p"
# The endpoint takes up to 10 images in all, and the first frame is one of them.
MAX_IMAGES = 10
# Kling takes JPEG and PNG images, not WebP.
IMAGE_TYPES = {"image/jpeg", "image/png"}


class KlingVideoClient(KlingClient[VideoInput, bytes], model_type=ModelType.VIDEO):
    MODELS = (
        Model(
            "kling", "kling-4.0", ModelType.VIDEO, max_reference_images=MAX_IMAGES - 1, supports_first_frame=True,
            clip_seconds=tuple(range(3, 31)), aspect_ratios=("16:9", "9:16", "1:1", "21:9"),
            notes="Verified against https://kling.ai/document-api/api/video/4-0/video-omni and "
            "https://kling.ai/document-api/pricing/base/video, and two calls to the API on 2026-10-30 (3 s at "
            "1280x720, 24 fps, in 64 and 85 s). Makes 3 to 30 s, in whole seconds, at 720p or 1080p (made at 720p). "
            "Takes up to 10 JPEG or PNG images: a first frame and reference images. In both calls, a keyframe of a "
            "runner bent over after stopping was the clip's last frame, not its first, with or without the prompt "
            "naming it the first frame. No seed. Always makes a soundtrack; the client asks for silence and drops it.",
        ),
    )

    def generate(self, input_data: VideoInput, seed: int | None = None) -> bytes:
        key = self.api_key()
        task = kling_api.create_task(key, f"/omni-video/{self.model.id}", request_body(input_data))
        task = kling_api.wait_for(key, task)
        return without_audio(kling_api.download(output_url(task)))


def request_body(input_data: VideoInput) -> dict[str, Any]:
    references = [
        {"type": "refer_image", "url": encoded(image), "id": f"image_{number}"}
        for number, image in enumerate(input_data.reference_images, 1)
    ]
    first_frame = (
        [{"type": "first_frame", "url": encoded(input_data.first_frame), "id": "start"}]
        if input_data.first_frame else []
    )
    settings: dict[str, Any] = {"resolution": RESOLUTION, "duration": input_data.duration_seconds}
    if input_data.aspect_ratio:
        settings["aspect_ratio"] = input_data.aspect_ratio
    return {
        "contents": [{"type": "prompt", "text": prompt(input_data)}, *first_frame, *references],
        "settings": settings,
        "options": {"watermark_info": {"enabled": False}},
    }


def encoded(image: bytes) -> str:
    """An image as the API takes it in place of a URL: Base64, without a data: prefix."""
    if image_type(image) not in IMAGE_TYPES:
        raise ValueError("Kling takes JPEG and PNG images; one of the images is neither")
    return base64.b64encode(image).decode()


def prompt(input_data: VideoInput) -> str:
    """The shot's prompt, which lists what the reference images show, numbered from 1 in the order they're sent,
    then which ID names each image: the prompt names an image by its ID (@image_1). Kling's guide also names the
    first frame in the prompt (@start)."""
    lines = [input_data.prompt]
    if input_data.first_frame:
        lines.append("@start is the first frame.")
    if input_data.reference_images:
        lines.append(" ".join(
            f"Reference image {number} is @image_{number}."
            for number in range(1, len(input_data.reference_images) + 1)
        ))
    lines.append(SILENCE)
    return "\n".join(lines)


def output_url(task: dict[str, Any]) -> str:
    """Where a finished task's video is, or an error saying why there's none (such as the content check refusing)."""
    if task["status"] == "succeeded":
        for output in task.get("outputs") or []:
            if output.get("type") == "video" and output.get("url"):
                return output["url"]
    reason = task.get("message") or "no reason given"
    raise kling_api.KlingApiError(f"Kling task {task['id']} {task['status']} without a video: {reason}")
