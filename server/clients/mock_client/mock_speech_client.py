import hashlib

from server.clients.mock_client.mock_client import MockClient, mock_model, silent_mp3
from server.clients.payloads import AudioOutput, SpeechInput, Voice
from server.clients.voices import VoiceCloning, Voices
from server.constants.ai_platforms import ModelType


class MockSpeechClient(
    MockClient[SpeechInput, AudioOutput], Voices, VoiceCloning, model_type=ModelType.SPEECH
):
    MODELS = (mock_model("mock-speech", ModelType.SPEECH, supports_voice_cloning=True, supports_delivery=True),)
    OUTPUTS = (silent_mp3(2.5), silent_mp3(5.0), silent_mp3(7.5))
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
