from server.clients.mock_client.mock_client import MockClient, mock_model, silent_mp3
from server.clients.payloads import MusicInput
from server.constants.ai_platforms import ModelType


class MockMusicClient(MockClient[MusicInput, bytes], model_type=ModelType.MUSIC):
    """Silence as long as asked for, so it can be played; a reference track is ignored."""

    MODELS = (mock_model("mock-music", ModelType.MUSIC, max_seconds=300, supports_audio_reference=True),)

    def generate(self, input_data: MusicInput, seed: int | None = None) -> bytes:
        return silent_mp3(input_data.duration_seconds).data
