"""What speech clients offer besides generating speech: the voices their model can speak in, and, for models
whose catalog entry has supports_voice_cloning, new voices made from a recording.

    class ElevenLabsSpeechClient(
        ElevenLabsClient[SpeechInput, AudioOutput], SpeechVoices, VoiceCloning, model_type=ModelType.SPEECH
    ):
        def voices(self) -> list[Voice]: ...
        def clone_voice(self, name: str, recording: bytes) -> Voice: ...
"""

from abc import ABC, abstractmethod

from server.clients.payloads import Voice


class SpeechVoices(ABC):
    @abstractmethod
    def voices(self) -> list[Voice]:
        """The voices the client's model can speak in, for characters and the narrator to choose from."""


class VoiceCloning(ABC):
    @abstractmethod
    def clone_voice(self, name: str, recording: bytes) -> Voice:
        """Make a new voice that sounds like the speaker in the recording (an audio file), named name."""
