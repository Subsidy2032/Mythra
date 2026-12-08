from server.clients.mock_client.mock_client import MockClient, mock_model, pick, silent_mp3
from server.clients.mock_client.mock_image_client import COLORS
from server.clients.mock_client.mock_mp4 import frame_size, mp4, panning, png_color
from server.clients.mock_client.mock_speech_client import MockSpeechClient
from server.clients.payloads import VideoInput, Voice
from server.clients.voices import Voices
from server.constants.ai_platforms import ModelType


class MockVideoClient(MockClient[VideoInput, bytes], Voices, model_type=ModelType.VIDEO):
    """A real MP4 as long as asked for, in the aspect ratio asked for: the first frame's color (a mock keyframe is all
    one color), or one the seed picks without one, with a lighter square crossing it; with a (silent) soundtrack when
    it's asked for one. A clip to change comes back made again as long as asked for (the clip's own length)."""

    MODELS = (
        mock_model("mock-video", ModelType.VIDEO, max_reference_images=3, supports_first_frame=True,
                   supports_references_with_first_frame=True, supports_last_frame=True, max_change_seconds=10,
                   clip_seconds=(4, 6, 8), aspect_ratios=("16:9", "9:16", "1:1"), supports_sound=True, max_voices=3),
    )

    def voices(self) -> list[Voice]:
        # Mock's voices, which its speech and video models share, like a platform's.
        return list(MockSpeechClient.VOICES)

    def generate(self, input_data: VideoInput, seed: int | None = None) -> bytes:
        width, height = frame_size(input_data.aspect_ratio)
        color = png_color(input_data.first_frame) or pick(COLORS, seed)
        sound = silent_mp3(input_data.duration_seconds).data if input_data.sound is not None else None
        return mp4(width, height, color, panning(width, height, input_data.duration_seconds), sound)
