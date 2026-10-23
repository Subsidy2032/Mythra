from server.clients.mock_client.mock_client import MockClient, pick
from server.clients.mock_client.mock_image_client import COLORS
from server.clients.mock_client.mock_mp4 import frame_size, mp4, panning, png_color
from server.clients.payloads import VideoInput
from server.constants.ai_platforms import ModelType


class MockVideoClient(MockClient[VideoInput, bytes], model_type=ModelType.VIDEO):
    """A real MP4 as long as asked for, in the aspect ratio asked for: the first frame's color (a mock keyframe is all
    one color), or one the seed picks without one, with a lighter square crossing it."""

    def generate(self, input_data: VideoInput, seed: int | None = None) -> bytes:
        width, height = frame_size(input_data.aspect_ratio)
        color = png_color(input_data.first_frame) or pick(COLORS, seed)
        return mp4(width, height, color, panning(width, height, input_data.duration_seconds))
