from server.clients.mock_client.mock_client import MockClient
from server.clients.payloads import VideoInput
from server.constants.ai_platforms import ModelType


class MockVideoClient(MockClient[VideoInput, bytes], model_type=ModelType.VIDEO):
    OUTPUTS = (
        b"mock video: astronaut",
        b"mock video: rooftop",
        b"mock video: lighthouse",
    )
