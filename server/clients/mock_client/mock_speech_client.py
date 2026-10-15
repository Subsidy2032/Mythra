from server.clients.mock_client.mock_client import MockClient
from server.clients.payloads import AudioOutput, SpeechInput
from server.constants.ai_platforms import ModelType


class MockSpeechClient(MockClient[SpeechInput, AudioOutput], model_type=ModelType.SPEECH):
    OUTPUTS = (
        AudioOutput(b"mock speech: short", 2.5),
        AudioOutput(b"mock speech: medium", 5.0),
        AudioOutput(b"mock speech: long", 7.5),
    )
