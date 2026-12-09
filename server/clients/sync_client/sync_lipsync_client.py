"""Matches the speaker's mouth in a shot's video to its voice line with sync.so's lip sync models.

The voice line is never longer than the clip (the clip is chosen to fit it, and any silence the step put before it), so
the audio is padded with silence to the clip's length (sync_mode "silence"): the clip keeps its length, and the mouth
rests once the line is said.

With more than one face in the shot, sync.so picks one by itself (the most prominent), not the one speaking, so the
speaker is pointed out (active speaker detection): by their face's box in each frame where the step found them
(bounding_boxes, null where they aren't seen), or, for a mark on a face the step couldn't find, by a point on it in the
first frame (frame_number and coordinates, in the video's pixels). Its face_image (a picture of the speaker's face)
was tried on 2026-12-09 and didn't change which face it picked, with or without auto_detect.

sync.so refuses a speaker it can't follow (a face under 40 pixels, min_face_pixels), saying so about
active_speaker_detection: that's about the shot's picture, not a request Mythra built wrong, so it's told as refused.

sync.so charges by frames of output (its prices per second assume 25 fps), and the output has the input video's frames,
so a finished generation reports those.
"""

import json
from typing import Any

from server.clients.errors import ProviderError
from server.clients.payloads import LipSyncInput
from server.clients.sync_client import sync_api
from server.clients.sync_client.sync_client import SyncClient
from server.clients.usage import Size, Usage
from server.clients.video_files import frame_size, video_length
from server.constants.ai_platforms import Model, ModelType
from server.production.audio import read_audio

# The media type of each audio format read_audio accepts, by the extension it gives.
AUDIO_TYPES = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".flac": "audio/flac",
}

# The frame rate the video models make clips at, for estimates before the video exists.
ESTIMATED_FPS = 24

# What the person is told when sync.so refuses the speaker it was pointed to (after "sync.so refused to make this: ").
SPEAKER_REFUSED = "it couldn't follow the speaker's face in the video (it may be too small, or turned away)"

_VERIFIED = (
    "Verified against https://sync.so/docs/api-reference/api/generate-api/create-with-files and "
    "https://sync.so/docs/product/billing on 2026-10-27."
)
# sync.so's answer to a point on a 35x49 face (lipsync-2-pro, 2026-12-09): "too small for the speaker model to track;
# it needs a face at least 40 px wide and tall". Its speaker detection is the same for every model.
MIN_FACE_PIXELS = 40
_MIN_FACE = "A face must be at least 40 px wide and tall (its API's answer, 2026-12-09)."


class SyncLipSyncClient(SyncClient[LipSyncInput, bytes], model_type=ModelType.LIPSYNC):
    METERS = ("frames",)
    MODELS = (
        Model("sync", "sync-3", ModelType.LIPSYNC,
              notes="Verified against https://sync.so/docs/models/sync-3, https://sync.so/docs/models/lipsync and "
              "https://sync.so/docs/product/billing, and a call to the API, on 2026-11-06 (a 4 s 1280x720 shot with "
              "a 2 s line, in 128 s; sync_mode silence kept the clip's length). sync.so's best model: it reads the "
              "whole shot and "
              "makes every frame together (the lipsync-2 models work in 2-second pieces), with the face at up to 4K, "
              f"and copes with close-ups, extreme angles and faces partly hidden. No seed. {_MIN_FACE}",
              min_face_pixels=MIN_FACE_PIXELS),
        Model("sync", "lipsync-2-pro", ModelType.LIPSYNC, notes=f"{_VERIFIED} No seed. {_MIN_FACE}",
              min_face_pixels=MIN_FACE_PIXELS),
        Model("sync", "lipsync-2", ModelType.LIPSYNC, notes=f"{_VERIFIED} For drafts. No seed. {_MIN_FACE}",
              min_face_pixels=MIN_FACE_PIXELS),
    )

    def generate(self, input_data: LipSyncInput, seed: int | None = None) -> bytes:
        extension, _ = read_audio(input_data.audio)
        key = self.api_key()
        try:
            generation = sync_api.create_generation(
                key,
                {"model": self.model.id, "options": json.dumps(options(input_data))},
                {
                    "video": ("video.mp4", "video/mp4", input_data.video),
                    "audio": (f"audio{extension}", AUDIO_TYPES[extension], input_data.audio),
                },
            )
        except sync_api.SyncApiError as error:
            if _refuses_speaker(error):
                raise sync_api.SyncApiError("refused", str(error), SPEAKER_REFUSED) from error
            raise
        generation = sync_api.wait_for(key, generation)
        if generation["status"] != "COMPLETED" or not generation.get("outputUrl"):
            reason = generation.get("error") or "no reason given"
            code = f" ({generation['errorCode']})" if generation.get("errorCode") else ""
            outcome = generation["status"].lower()
            detail = f"sync.so job {generation['id']} {outcome}: {reason}{code}"
            # A rejected job broke its content rules; a failed one couldn't be made.
            kind = "refused" if generation["status"] == "REJECTED" else "failed"
            raise sync_api.SyncApiError(kind, detail, generation.get("error"))
        length = video_length(input_data.video)
        if length is not None:
            self.usage = {"frames": length[1]}
        return sync_api.download(generation["outputUrl"])

    def expected_usage(self, size: Size) -> Usage:
        return {"frames": round(size.seconds * ESTIMATED_FPS)}


def options(input_data: LipSyncInput) -> dict[str, Any]:
    """The generation's options: silence after the line, and the speaker's face: their box in each frame, or a point
    on it in the first frame, as the pixel the fractions fall on."""
    chosen: dict[str, Any] = {"sync_mode": "silence"}
    if input_data.speaker_boxes is not None:
        chosen["active_speaker_detection"] = {
            "auto_detect": False,
            "bounding_boxes": [None if box is None else list(box) for box in input_data.speaker_boxes],
        }
    elif input_data.speaker is not None:
        width, height = frame_size(input_data.video)
        x, y = input_data.speaker
        chosen["active_speaker_detection"] = {
            "auto_detect": False,
            "frame_number": 0,
            "coordinates": [min(int(x * width), width - 1), min(int(y * height), height - 1)],
        }
    return chosen


def _refuses_speaker(error: ProviderError) -> bool:
    """Whether sync.so didn't accept the request because of the speaker it was pointed to (a face too small to follow),
    which is about the shot's picture rather than a request Mythra built wrong."""
    return error.kind == "invalid" and "active_speaker_detection" in str(error)
