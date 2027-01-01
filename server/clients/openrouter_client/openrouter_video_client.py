"""Makes videos with Alibaba's HappyWan, through OpenRouter's video jobs, which take a first frame and a last one, or
reference images.

The model makes a soundtrack only when asked (generate_audio): where the workflow makes the sound on its own, it isn't
asked, and any audio track is dropped from the file; where it makes sound with the picture, the prompt describes it
(server/clients/video_sound.py) and the track is kept. HappyWan speaks the lines quoted in the prompt, in voices of its
own choosing: it takes no voice IDs.
"""

import base64
from typing import Any

from server.clients.image_files import image_type
from server.clients.openrouter_client import openrouter_api
from server.clients.openrouter_client.openrouter_client import OpenRouterClient
from server.clients.payloads import VideoInput
from server.clients.usage import size_of
from server.clients.video_files import without_audio
from server.clients.video_sound import describe_sound
from server.constants.ai_platforms import Model, ModelType

# 1080p costs twice as much (server/model_prices.toml prices 720p); 720p is what the other video models make.
RESOLUTION = "720p"
# The most reference images the model takes.
MAX_IMAGES = 50


class OpenRouterVideoClient(OpenRouterClient[VideoInput, bytes], model_type=ModelType.VIDEO):
    MODELS = (
        Model(
            "openrouter", "alibaba/happywan", ModelType.VIDEO, max_reference_images=MAX_IMAGES,
            supports_first_frame=True, supports_last_frame=True, clip_seconds=tuple(range(2, 46)),
            aspect_ratios=("16:9", "4:3", "1:1", "3:4", "9:16", "21:9"), supports_sound=True,
            notes="From https://openrouter.ai/api/v1/videos/models and Alibaba's API reference "
            "(https://www.alibabacloud.com/help/en/model-studio/happywan-video-generation-api-reference), read "
            "2027-01-01; not yet tried in a call. Makes 2 to 45 s, in whole seconds, at 480p, 720p or 1080p (made at "
            "720p), 24 fps, in 16:9, 4:3, 1:1, 3:4, 9:16 or 21:9; from a first frame, the clip keeps the frame's "
            "shape. Takes a first frame, a last frame or both, or up to 50 reference images, of 240 to 8000 px a side, "
            "a shape of at most 8:1 and 30 MB, but not both: Alibaba's reference says first_frame and last_frame "
            "'are mutually exclusive with reference_image'. The prompt names a reference image by its place (Image 1). "
            "OpenRouter lists a seed, but Alibaba's reference has none, so it's left off. Makes a soundtrack when "
            "asked (generate_audio), at the same price; takes no voice IDs. Can change a video (task edit), but only "
            "one at a public link, so that's left off.",
        ),
    )

    def generate(self, input_data: VideoInput, seed: int | None = None) -> bytes:
        key = self.api_key()
        job_id = openrouter_api.create_video(key, request_body(self.model.id, input_data))
        check_completed(job_id, openrouter_api.wait_for(key, job_id))
        # Made, so it's paid for, even if it can't be downloaded.
        self.usage = self.expected_usage(size_of(input_data))
        video = openrouter_api.download(key, openrouter_api.video_url(job_id))
        return video if input_data.sound is not None else without_audio(video)


def request_body(model_id: str, input_data: VideoInput) -> dict[str, Any]:
    # The model takes frames or reference images, not both, so the video step never sends both
    # (supports_references_with_first_frame).
    if input_data.first_frame and input_data.reference_images:
        raise ValueError("HappyWan takes a first frame or reference images, not both")
    if input_data.last_frame and not input_data.first_frame:
        raise ValueError("A last frame is only sent with a first frame")
    body: dict[str, Any] = {
        "model": model_id,
        "prompt": prompt(input_data),
        "resolution": RESOLUTION,
        "duration": input_data.duration_seconds,
        "generate_audio": input_data.sound is not None,
    }
    frames = [
        {**image(frame), "frame_type": kind}
        for kind, frame in (("first_frame", input_data.first_frame), ("last_frame", input_data.last_frame))
        if frame
    ]
    if frames:
        body["frame_images"] = frames
    # From a first frame, the clip takes the frame's shape.
    elif input_data.aspect_ratio:
        body["aspect_ratio"] = input_data.aspect_ratio
    if input_data.reference_images:
        body["input_references"] = [image(reference) for reference in input_data.reference_images]
    return body


def image(data: bytes) -> dict[str, Any]:
    """An image as OpenRouter takes it in place of a link: a data: URL."""
    url = f"data:{image_type(data)};base64,{base64.b64encode(data).decode()}"
    return {"type": "image_url", "image_url": {"url": url}}


def prompt(input_data: VideoInput) -> str:
    """The shot's prompt, which lists what the reference images show, numbered from 1 in the order they're sent,
    then how the model names each image (Image 1), then the soundtrack, when the clip has one."""
    lines = [input_data.prompt]
    if input_data.reference_images:
        lines.append(" ".join(
            f"Reference image {number} is Image {number}."
            for number in range(1, len(input_data.reference_images) + 1)
        ))
    if input_data.sound is not None:
        lines.append(describe_sound(input_data.sound))
    return "\n".join(lines)


def check_completed(job_id: str, job: dict[str, Any]) -> None:
    """Raises an error saying why a job that ended has no video (such as the content check refusing)."""
    if job["status"] == "completed":
        return
    reason = job.get("error")
    detail = f"OpenRouter job {job_id} {job['status']} without a video: {reason or 'no reason given'}"
    raise openrouter_api.OpenRouterApiError(openrouter_api.failed_kind(job), detail, reason)
