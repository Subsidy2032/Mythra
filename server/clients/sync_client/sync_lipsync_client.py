"""Matches the speaker's mouth in a shot's video to its voice line with sync.so's lip sync models.

The voice line is never longer than the clip (the clip is chosen to fit it, and any silence the step put before it), so
the audio is padded with silence to the clip's length (sync_mode "silence"): the clip keeps its length, and the mouth
rests once the line is said.

With more than one face in the shot, sync.so picks one by itself (the leftmost or the most prominent), not the one
speaking, so a speaker marked on the keyframe is sent as a point on their face in the first frame (active speaker
detection's frame_number and coordinates, in the video's pixels).
"""

import json
from typing import Any

from server.clients.payloads import LipSyncInput
from server.clients.sync_client import sync_api
from server.clients.sync_client.sync_client import SyncClient
from server.clients.video_files import frame_size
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

_VERIFIED = (
    "Verified against https://sync.so/docs/api-reference/api/generate-api/create-with-files and "
    "https://sync.so/docs/product/billing on 2026-10-27."
)


class SyncLipSyncClient(SyncClient[LipSyncInput, bytes], model_type=ModelType.LIPSYNC):
    MODELS = (
        Model("sync", "sync-3", ModelType.LIPSYNC,
              notes="Verified against https://sync.so/docs/models/sync-3, https://sync.so/docs/models/lipsync and "
              "https://sync.so/docs/product/billing, and a call to the API, on 2026-11-06 (a 4 s 1280x720 shot with "
              "a 2 s line, in 128 s; sync_mode silence kept the clip's length). sync.so's best model: it reads the "
              "whole shot and "
              "makes every frame together (the lipsync-2 models work in 2-second pieces), with the face at up to 4K, "
              "and copes with close-ups, extreme angles and faces partly hidden. $0.133/s of output (less on Growth "
              "and Scale plans). No seed."),
        Model("sync", "lipsync-2-pro", ModelType.LIPSYNC,
              notes=f"{_VERIFIED} $0.083/s of output (less on Growth and Scale plans). No seed."),
        Model("sync", "lipsync-2", ModelType.LIPSYNC,
              notes=f"{_VERIFIED} $0.05/s of output, for drafts. No seed."),
    )

    def generate(self, input_data: LipSyncInput, seed: int | None = None) -> bytes:
        extension, _ = read_audio(input_data.audio)
        key = self.api_key()
        generation = sync_api.create_generation(
            key,
            {"model": self.model.id, "options": json.dumps(options(input_data))},
            {
                "video": ("video.mp4", "video/mp4", input_data.video),
                "audio": (f"audio{extension}", AUDIO_TYPES[extension], input_data.audio),
            },
        )
        generation = sync_api.wait_for(key, generation)
        if generation["status"] != "COMPLETED" or not generation.get("outputUrl"):
            reason = generation.get("error") or "no reason given"
            code = f" ({generation['errorCode']})" if generation.get("errorCode") else ""
            outcome = generation["status"].lower()
            raise sync_api.SyncApiError(f"sync.so job {generation['id']} {outcome}: {reason}{code}")
        return sync_api.download(generation["outputUrl"])


def options(input_data: LipSyncInput) -> dict[str, Any]:
    """The generation's options: silence after the line, and the speaker's face, when it's marked, as the pixel the
    fractions fall on in the first frame."""
    chosen: dict[str, Any] = {"sync_mode": "silence"}
    if input_data.speaker is not None:
        width, height = frame_size(input_data.video)
        x, y = input_data.speaker
        chosen["active_speaker_detection"] = {
            "auto_detect": False,
            "frame_number": 0,
            "coordinates": [min(int(x * width), width - 1), min(int(y * height), height - 1)],
        }
    return chosen
