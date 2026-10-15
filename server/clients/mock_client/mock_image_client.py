from server.clients.mock_client.mock_client import MockClient
from server.clients.payloads import ImageInput
from server.constants.ai_platforms import ModelType


class MockImageClient(MockClient[ImageInput, bytes], model_type=ModelType.IMAGE):
    OUTPUTS = (
        b"mock image: astronaut",
        b"mock image: rooftop",
        b"mock image: lighthouse",
    )
