from server.clients.mock_client.mock_client import MockClient
from server.clients.payloads import SoundInput
from server.constants.ai_platforms import ModelType


class MockSoundClient(MockClient[SoundInput, bytes], model_type=ModelType.SOUND):
    OUTPUTS = (
        b"mock sound: rain",
        b"mock sound: footsteps",
        b"mock sound: wind",
    )
