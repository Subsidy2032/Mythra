import hashlib

from server.clients.mock_client.mock_client import MockClient
from server.clients.payloads import AudioOutput, SpeechInput, Voice
from server.clients.speech_client import SpeechVoices, VoiceCloning
from server.constants.ai_platforms import ModelType


def _silent_mp3(seconds: float) -> AudioOutput:
    """A real MP3 of silence, so mock speech can be played like real speech."""
    # MPEG-1 Layer III, 32 kbps, 44.1 kHz, mono: each 104-byte frame holds 1152 samples. A frame whose side info and
    # main data are all zero decodes as silence.
    frame = b"\xff\xfb\x10\xc4" + bytes(100)
    frames = round(seconds * 44100 / 1152)
    return AudioOutput(frame * frames, frames * 1152 / 44100)


class MockSpeechClient(
    MockClient[SpeechInput, AudioOutput], SpeechVoices, VoiceCloning, model_type=ModelType.SPEECH
):
    OUTPUTS = (_silent_mp3(2.5), _silent_mp3(5.0), _silent_mp3(7.5))
    # Every voice sounds the same on Mock; "default" is the platform's default voice.
    VOICES = (
        Voice("default", "Default", "A clear, neutral voice"),
        Voice("deep", "Deep", "A low, gravelly older man's voice"),
        Voice("bright", "Bright", "A light, quick young woman's voice"),
        Voice("warm", "Warm", "A calm, warm middle-aged voice, good for narration"),
        Voice("raspy", "Raspy", "A rough, tired voice with a slow drawl"),
    )

    def voices(self) -> list[Voice]:
        return list(self.VOICES)

    def clone_voice(self, name: str, recording: bytes) -> Voice:
        # The same recording makes the same voice, like a provider that recognizes it.
        return Voice(f"clone-{hashlib.sha256(recording).hexdigest()[:12]}", name, "Cloned from a recording")
