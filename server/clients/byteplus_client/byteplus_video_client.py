"""Makes videos with Dreamina Seedance 2.5, through ModelArk's video tasks, which take a first frame and reference
images.

The model makes a soundtrack only when asked (generate_audio): where the workflow makes the sound on its own, it isn't
asked, and any audio track is dropped from the file; where it makes sound with the picture, the prompt describes it
(server/clients/video_sound.py) and the track is kept. Seedance speaks the lines quoted in the prompt, in voices of its
own choosing: it takes no voice IDs.

ModelArk charges by the tokens a video is made of, which the finished task reports. A resource pack (a number of
tokens bought ahead, for one model) pays for them first, then the account's balance.
"""

import base64
import math
from typing import Any

from server.clients.byteplus_client import modelark_api
from server.clients.byteplus_client.byteplus_client import BytePlusClient
from server.clients.image_files import image_type
from server.clients.payloads import VideoInput
from server.clients.usage import Size, Usage
from server.clients.video_files import without_audio
from server.clients.video_sound import describe_sound
from server.constants.ai_platforms import Model, ModelType

# 720p is what the other video models make, and the most the Light resource pack covers.
RESOLUTION = "720p"
# The most reference images the model takes.
MAX_IMAGES = 30
# What a second of video is thought to cost, for estimates before a call: ModelArk counts a video's tokens as its
# width times its height times its frames, over 1024, and makes 720p at about 1280x720 pixels (fewer at other ratios)
# and 24 frames a second. The finished task reports what it really used.
TOKENS_PER_SECOND = 1280 * 720 * 24 / 1024


class BytePlusVideoClient(BytePlusClient[VideoInput, bytes], model_type=ModelType.VIDEO):
    METERS = ("tokens",)
    MODELS = (
        Model(
            "byteplus", "dreamina-seedance-2-5-260628", ModelType.VIDEO, max_reference_images=MAX_IMAGES,
            supports_first_frame=True, supports_last_frame=True, clip_seconds=tuple(range(4, 31)),
            aspect_ratios=("16:9", "4:3", "1:1", "3:4", "9:16", "21:9"), supports_sound=True,
            notes="From BytePlus's ComfyUI integration (https://github.com/byteplus-sa/ComfyUI-BytePlus-ModelArk, "
            "2026-11-28) and its node documentation; ModelArk's own pages are drawn in the browser and couldn't be "
            "read. Makes 4 to 30 s, in whole seconds, at 480p, 720p, 1080p or 4K (made at 720p, the most the Light "
            "resource pack covers), in 16:9, 4:3, 1:1, 3:4, 9:16 or 21:9; from a first frame, the clip keeps the "
            "frame's shape. Takes a first frame (role first_frame) or up to 30 reference images (role "
            "reference_image), of 300 to 6000 px a side and a shape of 0.4 to 2.5, but not both: a call on "
            "2026-12-07 was refused with 'first/last frame content cannot be mixed with reference media content'. "
            "With a first frame, it takes a last frame too (role last_frame), never without one. "
            "Refuses images that may show a real person. Takes a seed, but whether it repeats a clip isn't "
            "documented. Makes a soundtrack when asked (generate_audio), speaking "
            "the lines quoted in the prompt; takes no voice IDs.",
        ),
    )

    def expected_usage(self, size: Size) -> Usage:
        return {"tokens": math.ceil(size.seconds * TOKENS_PER_SECOND)}

    def generate(self, input_data: VideoInput, seed: int | None = None) -> bytes:
        key = self.api_key()
        task = modelark_api.wait_for(key, modelark_api.create_task(key, request_body(self.model.id, input_data)))
        self.usage = used(task)
        video = modelark_api.download(video_url(task))
        return video if input_data.sound is not None else without_audio(video)


def request_body(model_id: str, input_data: VideoInput) -> dict[str, Any]:
    # The model takes a first frame or reference images, not both, so the video step never sends both
    # (supports_references_with_first_frame).
    if input_data.first_frame and input_data.reference_images:
        raise ValueError("Seedance takes a first frame or reference images, not both")
    if input_data.last_frame and not input_data.first_frame:
        raise ValueError("Seedance takes a last frame only with a first frame")
    content: list[dict[str, Any]] = [
        {"type": "text", "text": prompt(input_data)},
        *(image(reference, "reference_image") for reference in input_data.reference_images),
    ]
    if input_data.first_frame:
        content.append(image(input_data.first_frame, "first_frame"))
    if input_data.last_frame:
        content.append(image(input_data.last_frame, "last_frame"))
    body: dict[str, Any] = {
        "model": model_id,
        "content": content,
        "resolution": RESOLUTION,
        "duration": input_data.duration_seconds,
        "generate_audio": input_data.sound is not None,
        "watermark": False,
    }
    # From a first frame, the clip takes the frame's shape; BytePlus's own integration sends no ratio with one.
    if input_data.aspect_ratio and not input_data.first_frame:
        body["ratio"] = input_data.aspect_ratio
    return body


def image(data: bytes, role: str) -> dict[str, Any]:
    """An image as ModelArk takes it in place of a link: a data: URL."""
    url = f"data:{image_type(data)};base64,{base64.b64encode(data).decode()}"
    return {"type": "image_url", "image_url": {"url": url}, "role": role}


def prompt(input_data: VideoInput) -> str:
    """The shot's prompt, which lists what the reference images show, numbered from 1 in the order they're sent,
    then how the model names each image (@Image 1), then the soundtrack, when the clip has one."""
    lines = [input_data.prompt]
    if input_data.reference_images:
        lines.append(" ".join(
            f"Reference image {number} is @Image {number}."
            for number in range(1, len(input_data.reference_images) + 1)
        ))
    if input_data.sound is not None:
        lines.append(describe_sound(input_data.sound))
    return "\n".join(lines)


def used(task: dict[str, Any]) -> Usage | None:
    """The tokens a finished task reports it used, or None when it reports none."""
    tokens = (task.get("usage") or {}).get("completion_tokens")
    return {"tokens": tokens} if isinstance(tokens, int | float) else None


def video_url(task: dict[str, Any]) -> str:
    """Where a finished task's video is, or an error saying why there's none (such as the content check refusing)."""
    url = (task.get("content") or {}).get("video_url")
    if task["status"] == "succeeded" and url:
        return url
    error = task.get("error") or {}
    code, message = error.get("code"), error.get("message")
    # A task expires when it waited too long to start.
    kind = modelark_api.code_kind(code, "busy" if task["status"] == "expired" else "failed")
    said = f"{message or 'no reason given'} ({code or 'no code'})"
    detail = f"BytePlus task {task['id']} {task['status']} without a video: {said}"
    raise modelark_api.ModelArkApiError(kind, detail, message)
