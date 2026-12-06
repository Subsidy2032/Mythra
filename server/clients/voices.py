"""What clients offer besides generating: the voices their model speaks in, and, for models whose catalog entry has
supports_voice_cloning, new voices made from a recording. Speech models have voices, and so do video models that
speak lines in a voice of their platform (max_voices), so characters and the narrator choose from whichever model
speaks their lines (see Workflow.speaking_step).

    class ElevenLabsSpeechClient(
        ElevenLabsClient[SpeechInput, AudioOutput], Voices, VoiceCloning, model_type=ModelType.SPEECH
    ):
        def voices(self) -> list[Voice]: ...
        def clone_voice(self, name: str, recording: bytes) -> Voice: ...
"""

from abc import ABC, abstractmethod

from server.clients.payloads import Voice


class Voices(ABC):
    @abstractmethod
    def voices(self) -> list[Voice]:
        """The voices the client's model can speak in, for characters and the narrator to choose from."""


class VoiceCloning(ABC):
    @abstractmethod
    def clone_voice(self, name: str, recording: bytes) -> Voice:
        """Make a new voice that sounds like the speaker in the recording (an audio file), named name."""
