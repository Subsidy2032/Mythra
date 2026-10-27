from server.clients.mock_client.mock_client import MockClient, mock_model, pick
from server.clients.mock_client.mock_image_client import COLORS
from server.clients.mock_client.mock_mp4 import frame_size, mp3_seconds, mp4, mp4_shape, talking
from server.clients.payloads import LipSyncInput
from server.constants.ai_platforms import ModelType

# How long a clip is when neither the video nor the voice says.
FALLBACK_SECONDS = 4.0


class MockLipSyncClient(MockClient[LipSyncInput, bytes], model_type=ModelType.LIPSYNC):
    """A real MP4 as long as the video and of its size, with a square that opens and closes like a mouth while the
    voice speaks, and the voice as its sound (when it's MP3). Its color is one the seed picks."""

    MODELS = (mock_model("mock-lipsync", ModelType.LIPSYNC),)

    def generate(self, input_data: LipSyncInput, seed: int | None = None) -> bytes:
        voice = mp3_seconds(input_data.audio)
        shape = mp4_shape(input_data.video)
        seconds, width, height = shape or (voice or FALLBACK_SECONDS, *frame_size(None))
        squares = talking(width, height, seconds, voice if voice is not None else seconds)
        return mp4(width, height, pick(COLORS, seed), squares, input_data.audio)
