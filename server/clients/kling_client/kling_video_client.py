"""Makes videos with Kling 4.0, through its Omni Video endpoint, which takes a first frame, reference images and
voices.

The model always makes a soundtrack, and the API has no setting to leave it out. Where the workflow makes the sound
on its own, the prompt asks for silence and the audio track is dropped from the file; where it makes sound with the
picture, the prompt describes it (server/clients/video_sound.py) and the track is kept. A line's speaker can be given
one of the platform's voices (preset or custom; https://kling.ai/document-api/api/video/4-0/voice-customization):
at most 3 per request, named in the prompt by their IDs (@voice_1).
"""

import base64
from typing import Any

from server.clients.image_files import image_type
from server.clients.kling_client import kling_api
from server.clients.kling_client.kling_client import KlingClient
from server.clients.payloads import VideoInput, Voice
from server.clients.usage import size_of
from server.clients.video_files import without_audio
from server.clients.video_sound import describe_sound
from server.clients.voices import Voices
from server.constants.ai_platforms import Model, ModelType

# 1080p costs half as much again (server/model_prices.toml prices 720p); 720p is what the other video models make.
RESOLUTION = "720p"
# The endpoint takes up to 10 images in all, and the first frame is one of them.
MAX_IMAGES = 10
# Voices a request can name.
MAX_VOICES = 3
# Where the platform's voices are listed: its presets, and the account's own (custom) voices.
VOICE_LISTS = ("/v1/general/presets-voices", "/v1/general/custom-voices")
# The most voices a page of a list can have: the API refuses more than 500 (code 1200).
PAGE_SIZE = 500
# Kling takes JPEG and PNG images, not WebP.
IMAGE_TYPES = {"image/jpeg", "image/png"}


class KlingVideoClient(KlingClient[VideoInput, bytes], Voices, model_type=ModelType.VIDEO):
    MODELS = (
        Model(
            "kling", "kling-4.0", ModelType.VIDEO, max_reference_images=MAX_IMAGES - 1, supports_first_frame=True,
            clip_seconds=tuple(range(3, 31)), aspect_ratios=("16:9", "9:16", "1:1", "21:9"), supports_sound=True,
            max_voices=MAX_VOICES,
            notes="Verified against https://kling.ai/document-api/api/video/4-0/video-omni and "
            "https://kling.ai/document-api/pricing/base/video, and two calls to the API on 2026-10-30 (3 s at "
            "1280x720, 24 fps, in 64 and 85 s). Makes 3 to 30 s, in whole seconds, at 720p or 1080p (made at 720p). "
            "Takes up to 10 JPEG or PNG images: a first frame and reference images. In both calls, a keyframe of a "
            "runner bent over after stopping was the clip's last frame, not its first, with or without the prompt "
            "naming it the first frame. The endpoint accepts a first frame with reference images, but then treats the "
            "first frame as one more reference: on 2026-12-08, five 4 s clips of The Confession sent a keyframe with 3 "
            "or 4 reference images each opened on another framing than the keyframe's, and one cut halfway to the wide "
            "shot a reference image showed; the same keyframe sent alone opened exactly on it, in one shot. So a clip "
            "that starts from a keyframe is sent it alone (supports_references_with_first_frame off). "
            "No seed. Always makes a soundtrack (settings.audio native), described in the "
            "prompt; the client asks for silence and drops it where the workflow makes sound on its own. Takes at "
            "most 3 voices (contents of type voice, by voice_id), presets or custom ones.",
        ),
    )

    def voices(self) -> list[Voice]:
        """The platform's preset voices, then the account's custom ones, each with the recording Kling plays of it."""
        key = self.api_key()
        found: dict[str, Voice] = {}
        for path in VOICE_LISTS:
            for voice in listed_voices(kling_api.get(key, path, {"pageNum": 1, "pageSize": PAGE_SIZE})):
                found.setdefault(voice.id, voice)
        return list(found.values())

    def generate(self, input_data: VideoInput, seed: int | None = None) -> bytes:
        key = self.api_key()
        task = kling_api.create_task(key, f"/omni-video/{self.model.id}", request_body(input_data))
        task = kling_api.wait_for(key, task)
        url = output_url(task)
        # Made, so it's paid for, even if it can't be downloaded.
        self.usage = self.expected_usage(size_of(input_data))
        video = kling_api.download(url)
        return video if input_data.sound is not None else without_audio(video)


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
    voices = [
        {"type": "voice", "voice_id": voice, "id": tag}
        for voice, tag in voice_tags(input_data).items()
    ]
    return {
        "contents": [{"type": "prompt", "text": prompt(input_data)}, *first_frame, *references, *voices],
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
    tags = voice_tags(input_data)
    lines.append(describe_sound(input_data.sound, voice=lambda voice: f" using @{tags[voice]}"))
    return "\n".join(lines)


def listed_voices(data: Any) -> list[Voice]:
    """The voices in a voice list's answer: a list of tasks, each with its result's voices (or voices themselves)."""
    voices = []
    for item in data if isinstance(data, list) else [data]:
        if not isinstance(item, dict):
            continue
        for voice in (item.get("task_result") or {}).get("voices") or ([item] if "voice_id" in item else []):
            name = voice.get("voice_name") or voice["voice_id"]
            owner = "Preset" if voice.get("owned_by") == "kling" else "Custom voice"
            voices.append(Voice(voice["voice_id"], name, owner, sample_url=voice.get("trial_url")))
    return voices


def voice_tags(input_data: VideoInput) -> dict[str, str]:
    """The ID each voice the lines are said in is named by in the request (voice_1 on), by voice ID; at most
    MAX_VOICES."""
    voices = dict.fromkeys(line.voice for line in input_data.sound.lines if line.voice) if input_data.sound else {}
    if len(voices) > MAX_VOICES:
        raise ValueError(f"Kling takes at most {MAX_VOICES} voices in a clip; this one has {len(voices)}")
    return {voice: f"voice_{number}" for number, voice in enumerate(voices, 1)}


def output_url(task: dict[str, Any]) -> str:
    """Where a finished task's video is, or an error saying why there's none (such as the content check refusing)."""
    if task["status"] == "succeeded":
        for output in task.get("outputs") or []:
            if output.get("type") == "video" and output.get("url"):
                return output["url"]
    reason = task.get("message") or "no reason given"
    detail = f"Kling task {task['id']} {task['status']} without a video: {reason}"
    raise kling_api.KlingApiError("failed", detail, task.get("message"))
