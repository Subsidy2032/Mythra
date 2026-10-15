from server.clients.mock_client.mock_client import MockClient
from server.clients.payloads import LipSyncInput
from server.constants.ai_platforms import ModelType


class MockLipSyncClient(MockClient[LipSyncInput, bytes], model_type=ModelType.LIPSYNC):
    OUTPUTS = (
        b"mock lipsync: take a",
        b"mock lipsync: take b",
        b"mock lipsync: take c",
    )
