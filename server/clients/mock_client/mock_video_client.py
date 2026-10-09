from server.clients.mock_client.mock_client import MockClient
from server.constants.ai_platforms import ModelType


class MockVideoClient(MockClient, model_type=ModelType.VIDEO):
    OUTPUTS = (
        "mock_video_astronaut.mp4",
        "mock_video_rooftop.mp4",
        "mock_video_lighthouse.mp4",
    )
