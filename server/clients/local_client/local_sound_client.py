from server.clients.local_client import stable_audio_sound
from server.clients.local_client.local_client import LocalClient
from server.clients.payloads import SoundInput
from server.constants.ai_platforms import ModelType


class LocalSoundClient(LocalClient[SoundInput, bytes], model_type=ModelType.SOUND):
    def generate(self, input_data: SoundInput, seed: int | None = None) -> bytes:
        return stable_audio_sound.generate(input_data.prompt, input_data.duration_seconds, input_data.loop, seed)
