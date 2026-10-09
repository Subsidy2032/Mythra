from server.clients.mock_client.mock_client import MockClient
from server.constants.ai_platforms import ModelType


class MockTextClient(MockClient, model_type=ModelType.TEXT):
    OUTPUTS = (
        "A lone astronaut drifts toward a silent, glowing planet.",
        "Two rivals meet at dawn on a rain-soaked rooftop.",
        "An old lighthouse keeper discovers a message in a bottle.",
    )
