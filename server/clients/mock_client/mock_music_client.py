from server.clients.mock_client.mock_client import MockClient
from server.clients.payloads import MusicInput
from server.constants.ai_platforms import ModelType


class MockMusicClient(MockClient[MusicInput, bytes], model_type=ModelType.MUSIC):
    OUTPUTS = (
        b"mock music: ambient",
        b"mock music: piano",
        b"mock music: strings",
    )
