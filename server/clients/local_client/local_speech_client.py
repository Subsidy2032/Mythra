from server.clients.local_client import kokoro_speech
from server.clients.local_client.local_client import LocalClient
from server.clients.payloads import AudioOutput, SpeechInput, Voice
from server.clients.voices import Voices
from server.constants.ai_platforms import Model, ModelType

_ACCENTS = {"a": "American English", "b": "British English"}
_GENDERS = {"f": "female", "m": "male"}


def _voice(voice_id: str, grade: str) -> Voice:
    name = voice_id.split("_", 1)[1].capitalize()
    return Voice(voice_id, name, f"{_ACCENTS[voice_id[0]]}, {_GENDERS[voice_id[1]]}; quality {grade}")


# Kokoro's English voices, with its own grade of each one's quality, from
# https://huggingface.co/hexgrad/Kokoro-82M/blob/main/VOICES.md (2026-10-19).
VOICES = tuple(
    _voice(voice_id, grade)
    for voice_id, grade in (
        ("af_heart", "A"), ("af_alloy", "C"), ("af_aoede", "C+"), ("af_bella", "A-"), ("af_jessica", "D"),
        ("af_kore", "C+"), ("af_nicole", "B-"), ("af_nova", "C"), ("af_river", "D"), ("af_sarah", "C+"),
        ("af_sky", "C-"), ("am_adam", "F+"), ("am_echo", "D"), ("am_eric", "D"), ("am_fenrir", "C+"),
        ("am_liam", "D"), ("am_michael", "C+"), ("am_onyx", "D"), ("am_puck", "C+"), ("am_santa", "D-"),
        ("bf_alice", "D"), ("bf_emma", "B-"), ("bf_isabella", "C"), ("bf_lily", "D"), ("bm_daniel", "D"),
        ("bm_fable", "C"), ("bm_george", "C"), ("bm_lewis", "D+"),
    )
)


class LocalSpeechClient(LocalClient[SpeechInput, AudioOutput], Voices, model_type=ModelType.SPEECH):
    # What kokoro_speech.py imports to run its models.
    LIBRARIES = ("kokoro", "soundfile")
    MODELS = (
        Model(
            "local", "kokoro-82m", ModelType.SPEECH,
            notes="Verified against https://huggingface.co/hexgrad/Kokoro-82M and kokoro 0.9.4 on 2026-10-19. "
            "Apache 2.0. Offers its 28 English voices; no seed and no voice cloning.",
        ),
    )

    def generate(self, input_data: SpeechInput, seed: int | None = None) -> AudioOutput:
        if input_data.voice not in {voice.id for voice in VOICES}:
            raise ValueError(f"{input_data.voice} isn't one of Kokoro's English voices")
        data, seconds = kokoro_speech.generate(input_data.text, input_data.voice)
        return AudioOutput(data, seconds)

    def voices(self) -> list[Voice]:
        return list(VOICES)
