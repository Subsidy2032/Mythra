from server.clients.mock_client.mock_client import MockClient
from server.constants.ai_platforms import ModelType


class MockAudioClient(MockClient, model_type=ModelType.AUDIO):
    OUTPUTS = (
        "mock_audio_narration.mp3",
        "mock_audio_dialogue.mp3",
        "mock_audio_score.mp3",
    )
