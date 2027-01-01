"""Speaks lines with ElevenLabs' Eleven v4, in the voices of the account (its own and ElevenLabs' default ones)."""

from server.clients.elevenlabs_client import elevenlabs_api
from server.clients.elevenlabs_client.elevenlabs_client import ElevenLabsClient
from server.clients.payloads import AudioOutput, SpeechInput, Voice
from server.clients.usage import Size, Usage
from server.clients.voices import Voices
from server.constants.ai_platforms import Model, ModelType
from server.production.audio import read_audio

# The longest text one request takes.
MAX_CHARACTERS = 10_000
# Credits a character costs, for estimates before a call (ElevenLabs' multilingual models cost 1, its Flash models 0.5).
CREDITS_PER_CHARACTER = 1


class ElevenLabsSpeechClient(ElevenLabsClient[SpeechInput, AudioOutput], Voices, model_type=ModelType.SPEECH):
    MODELS = (
        Model(
            "elevenlabs", "eleven_v4", ModelType.SPEECH, supports_delivery=True,
            notes="Verified against https://elevenlabs.io/docs/models and "
            "https://elevenlabs.io/docs/api-reference/text-to-speech/convert, and calls to the API, on 2026-10-27. Up "
            "to 10,000 characters a request, 90+ languages. The API takes a seed, but only as best-effort: two takes "
            "of a line with seed 42 differed throughout (correlation 0.41), so supports_seed isn't set. Voice cloning "
            "isn't set up. How a line is said goes before it as an audio tag in square brackets, from "
            "https://elevenlabs.io/docs/overview/capabilities/text-to-speech/best-practices on 2027-01-01.",
        ),
    )

    def generate(self, input_data: SpeechInput, seed: int | None = None) -> AudioOutput:
        text = _directed(input_data)
        if len(text) > MAX_CHARACTERS:
            raise ValueError(f"{self.model.id} speaks at most {MAX_CHARACTERS} characters at a time")
        body = {"text": text, "model_id": self.model.id}
        speech = elevenlabs_api.text_to_speech(self.api_key(), input_data.voice, body)
        self.usage = self.credits(speech.credits, len(text) * CREDITS_PER_CHARACTER)
        _, seconds = read_audio(speech.data)
        return AudioOutput(speech.data, seconds)

    def expected_usage(self, size: Size) -> Usage:
        return {"credits": size.chars * CREDITS_PER_CHARACTER}

    def voices(self) -> list[Voice]:
        return [_voice(voice) for voice in elevenlabs_api.voices(self.api_key())]


def _directed(line: SpeechInput) -> str:
    """The line with how it's said before it as an audio tag, such as "[whispering] Who's there?". Brackets inside the
    tag would end it early and have the rest said aloud, so they're left out."""
    delivery = line.delivery.replace("[", "").replace("]", "").strip()
    return f"[{delivery}] {line.text}" if delivery else line.text


def _voice(voice: dict) -> Voice:
    """A voice from the API's list, described by its description, else its labels (accent, age, gender, use)."""
    labels = voice.get("labels") or {}
    description = voice.get("description") or ", ".join(str(value) for value in labels.values() if value)
    return Voice(voice["voice_id"], voice.get("name") or voice["voice_id"], description, voice.get("preview_url"))
