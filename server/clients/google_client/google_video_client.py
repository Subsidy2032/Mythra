"""Makes videos with Gemini Omni Flash, through the Interactions API.

The model always makes a soundtrack, and the API has no setting to leave it out. Where the workflow makes the sound
on its own, the prompt asks for silence (which gives a silent track) and the audio track is dropped from the file;
where it makes sound with the picture, the prompt describes it (server/clients/video_sound.py) and the track is kept.
It takes no voices.

A clip given to change (VideoInput.video) is sent inline with the reference images and the change in words: the model
makes it again with the change, as long as it was. The words name each image, since Google's guide now asks for an
image's part in words rather than tags.
"""

import base64
from typing import Any

from server.clients.google_client import gemini_api
from server.clients.google_client.google_client import GoogleClient
from server.clients.image_files import image_type
from server.clients.payloads import VideoInput
from server.clients.video_files import without_audio
from server.clients.video_sound import describe_sound
from server.constants.ai_platforms import Model, ModelType


class GoogleVideoClient(GoogleClient[VideoInput, bytes], model_type=ModelType.VIDEO):
    MODELS = (
        Model(
            "google", "gemini-omni-1.1-flash", ModelType.VIDEO, max_reference_images=6, supports_first_frame=True,
            supports_references_with_first_frame=True, supports_last_frame=True,
            clip_seconds=tuple(range(3, 11)), max_change_seconds=15, aspect_ratios=("16:9", "9:16"), supports_seed=True,
            supports_sound=True,
            notes="Verified against https://ai.google.dev/gemini-api/docs/omni, "
            "https://ai.google.dev/api/interactions-api and calls to the API on 2026-10-27. Makes 3 to 10 s at 24 fps, "
            "any length in between (4.5 s gave 4.50 s), in 16:9 or 9:16. Takes a first frame and reference images: "
            "Google's guide shows 6, and a first frame with 12 was accepted. Ends on a last frame given as the image "
            "after the first (the guide's interpolation, 3 to 10 s); the guide now asks for each image's part in "
            "words rather than tags, so the last frame's is said in words. The same seed gave nearly the same clip. "
            "Always makes a soundtrack, described in the prompt; the client asks for silence and drops it where the "
            "workflow makes sound on its own. Takes no voices or audio. No free tier. Changes a video of up to 15 s "
            "as described, sent inline (base64) with up to 6 reference images (https://aistudio.google.com/docs/omni, "
            "2026-12-08, for 1.2, which 1.1 requests go to since 2026-12-03); not for uploaded videos in the EEA, "
            "Switzerland or the UK. Whether a change keeps the clip's length, shape and sound is still to be tried.",
        ),
    )

    def generate(self, input_data: VideoInput, seed: int | None = None) -> bytes:
        interaction = gemini_api.create_interaction(request_body(self.model.id, input_data, seed), self.api_key())
        video = output_video(interaction)
        return video if input_data.sound is not None else without_audio(video)


def request_body(model_id: str, input_data: VideoInput, seed: int | None) -> dict[str, Any]:
    if input_data.video is not None:
        return change_body(model_id, input_data, seed)
    frames = [frame for frame in (input_data.first_frame, input_data.last_frame) if frame]
    images = frames + list(input_data.reference_images)
    response_format = {"type": "video", "duration": f"{input_data.duration_seconds}s"}
    if input_data.aspect_ratio:
        response_format["aspect_ratio"] = input_data.aspect_ratio
    return _body(model_id, [*map(_image, images), {"type": "text", "text": prompt(input_data)}], response_format, seed)


def change_body(model_id: str, input_data: VideoInput, seed: int | None) -> dict[str, Any]:
    """A request to change the clip as the prompt says: the clip, then the reference images, then the words, which
    say what each image is for. The change keeps the clip's length, so none is asked for."""
    video = {"type": "video", "data": base64.b64encode(input_data.video or b"").decode(), "mime_type": "video/mp4"}
    contents = [video, *map(_image, input_data.reference_images), {"type": "text", "text": input_data.prompt}]
    return _body(model_id, contents, {"type": "video"}, seed)


def _image(image: bytes) -> dict[str, Any]:
    return {"type": "image", "data": base64.b64encode(image).decode(), "mime_type": image_type(image)}


def _body(
    model_id: str, contents: list[dict[str, Any]], response_format: dict[str, Any], seed: int | None
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": model_id,
        "input": contents,
        "response_format": response_format,
        # The video comes back in the response (a 10 s clip at the default 720p is about 3 MB), and nothing is kept
        # on Google's servers. Above 4 MB, as at 1080p, the API asks for a URI instead, which needs store.
        "store": False,
        "background": False,
        "stream": False,
    }
    if seed is not None:
        body["generation_config"] = {"seed": seed}
    return body


def prompt(input_data: VideoInput) -> str:
    """The shot's prompt, after a header that says what each image is for: Omni Flash names the images by their order
    (Image1 first), the first frame as <FIRST_FRAME> and reference images as <IMAGE_REF_0> on. A last frame, the image
    after the first, is told in words, as Google's guide now asks."""
    header = []
    first_image = 1
    if input_data.first_frame:
        header.append("[# Sources <FIRST_FRAME>@Image1]")
        first_image = 2
        if input_data.last_frame:
            first_image = 3
    references = range(len(input_data.reference_images))
    if references:
        tags = " ".join(f"<IMAGE_REF_{index}>@Image{first_image + index}" for index in references)
        header.append(f"[# References {tags}]")
    lines = [" ".join(header)] if header else []
    lines.append(input_data.prompt)
    if input_data.first_frame and input_data.last_frame:
        lines.append("The clip starts on Image1 and ends on Image2: animate from the first to the second.")
    # The shot's prompt lists what the reference images show, numbered from 1 in the order they're sent.
    if references:
        lines.append(" ".join(f"Reference image {index + 1} is <IMAGE_REF_{index}>." for index in references))
    lines.append(describe_sound(input_data.sound))
    return "\n".join(lines)


def output_video(interaction: dict[str, Any]) -> bytes:
    """The video in a finished interaction, or an error saying what came back instead (such as the model's reason
    for refusing)."""
    texts = []
    for step in interaction.get("steps", []):
        for content in step.get("content", []):
            if content.get("type") == "video" and "data" in content:
                return base64.b64decode(content["data"])
            if content.get("type") == "text":
                texts.append(content.get("text", ""))
    said = " ".join(texts).strip()
    detail = f"{interaction.get('model')} returned no video (status {interaction.get('status')})"
    # What the model says instead of a video is why it won't make it.
    if said:
        raise gemini_api.GeminiApiError("refused", f"{detail}: {said}", said)
    raise gemini_api.GeminiApiError("failed", detail)
