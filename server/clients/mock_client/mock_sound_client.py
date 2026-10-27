from server.clients.mock_client.mock_client import MockClient, mock_model, silent_mp3
from server.clients.payloads import SoundInput
from server.constants.ai_platforms import ModelType


class MockSoundClient(MockClient[SoundInput, bytes], model_type=ModelType.SOUND):
    """Silence as long as asked for, so it can be played."""

    MODELS = (mock_model("mock-sound", ModelType.SOUND, max_seconds=30),)

    def generate(self, input_data: SoundInput, seed: int | None = None) -> bytes:
        return silent_mp3(input_data.duration_seconds).data
