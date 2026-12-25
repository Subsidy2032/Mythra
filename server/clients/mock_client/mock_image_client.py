import struct
import zlib

from server.clients.mock_client.mock_client import MockClient, mock_model, pick_for
from server.clients.payloads import ImageInput
from server.constants.ai_platforms import ModelType


def _png(red: int, green: int, blue: int, size: int = 16) -> bytes:
    """A real PNG file of one color, so mock images can be shown and converted like real ones."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)  # 8-bit RGB
    rows = (b"\x00" + bytes((red, green, blue)) * size) * size  # each row starts with filter type 0
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


# Violet, the astronaut's planet; grey, the rooftop in the rain; sand, the lighthouse at dusk; then enough others that
# a project's characters, locations, props and shots seldom share one.
COLORS = (
    (90, 70, 160), (70, 80, 95), (200, 170, 110), (170, 60, 60), (50, 120, 80), (40, 90, 160), (190, 110, 40),
    (130, 50, 110), (40, 130, 140), (120, 130, 50), (150, 90, 70), (60, 60, 120),
)


# How the prompts that work on image 1 start: a staged shot's plate and keyframe layers
# (server/production/steps/plate_step.py and layered_keyframe.py).
EDITS = "Image 1 is"


class MockImageClient(MockClient[ImageInput, bytes], model_type=ModelType.IMAGE):
    """A real PNG of one color: at random, or the one the seed and the prompt pick, so one seed gives each character,
    location, prop and shot a color of its own."""

    MODELS = (mock_model("mock-image", ModelType.IMAGE, max_reference_images=4, aspect_ratios=("16:9", "9:16", "1:1")),)
    OUTPUTS = tuple(_png(*color) for color in COLORS)

    def generate(self, input_data: ImageInput, seed: int | None = None) -> bytes:
        # Asked to work on image 1 (a staged shot's view, or the picture a person is drawn into), it gives it back
        # unchanged, as an image model that edits keeps what it isn't asked to change: a staged scene's plates and
        # keyframes then show its plain 3D views, with each person's figure laid in.
        if input_data.prompt.startswith(EDITS) and input_data.reference_images:
            return input_data.reference_images[0]
        return pick_for(self.OUTPUTS, seed, input_data.prompt)
