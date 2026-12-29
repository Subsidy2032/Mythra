from server.clients.local_client import stable_audio_sound
from server.clients.local_client.local_client import LocalClient
from server.clients.payloads import SoundInput
from server.constants.ai_platforms import Model, ModelType


class LocalSoundClient(LocalClient[SoundInput, bytes], model_type=ModelType.SOUND):
    # What stable_audio_sound.py and local_audio.py import to run its models. local_audio.py imports soxr to read a
    # reference track, which only the music model takes, but the list goes by whole modules.
    LIBRARIES = ("torch", "diffusers", "huggingface_hub", "soundfile", "soxr")
    MODELS = (
        Model(
            "local", "stable-audio-3-medium", ModelType.SOUND, max_seconds=120, supports_seed=True,
            notes="Verified against https://huggingface.co/stabilityai/stable-audio-3-medium, "
            "https://github.com/Stability-AI/stable-audio-3 and diffusers 0.41.0's StableAudio3Pipeline on 2026-10-20. "
            "Stability AI Community License: free under US$1M annual revenue, commercial use needs registering with "
            "Stability. The model makes up to 380 s, but decoding memory grows with length (9 GB at 120 s on an RTX "
            "5080), so it's capped at 120 s; ambience loops. Takes a seed.",
        ),
    )

    def generate(self, input_data: SoundInput, seed: int | None = None) -> bytes:
        return stable_audio_sound.generate(input_data.prompt, input_data.duration_seconds, input_data.loop, seed)
