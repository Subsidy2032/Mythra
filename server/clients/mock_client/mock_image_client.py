from server.clients.mock_client.mock_client import MockClient
from server.constants.ai_platforms import ModelType


class MockImageClient(MockClient, model_type=ModelType.IMAGE):
    OUTPUTS = (
        "mock_image_astronaut.png",
        "mock_image_rooftop.png",
        "mock_image_lighthouse.png",
    )
