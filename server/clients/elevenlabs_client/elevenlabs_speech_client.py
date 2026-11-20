"""Speaks lines with ElevenLabs' Eleven v4, in the voices of the account (its own and ElevenLabs' default ones).

Calls use up the plan's credits, so each reports the credits ElevenLabs says it cost, and the client tells which plan
the account is on (SubscriptionInfo), for what a credit is worth (server/model_prices.toml).
"""

from server.clients.elevenlabs_client import elevenlabs_api
from server.clients.elevenlabs_client.elevenlabs_client import ElevenLabsClient
from server.clients.payloads import AudioOutput, SpeechInput, Voice
from server.clients.speech_client import SpeechVoices
from server.clients.usage import Size, Subscription, SubscriptionInfo, Usage
from server.constants.ai_platforms import Model, ModelType
from server.production.audio import read_audio

# The longest text one request takes.
MAX_CHARACTERS = 10_000
# Credits a character costs, for estimates before a call (ElevenLabs' multilingual models cost 1, its Flash models 0.5).
CREDITS_PER_CHARACTER = 1


class ElevenLabsSpeechClient(
    ElevenLabsClient[SpeechInput, AudioOutput], SpeechVoices, SubscriptionInfo, model_type=ModelType.SPEECH
):
    METERS = ("credits",)
    MODELS = (
        Model(
            "elevenlabs", "eleven_v4", ModelType.SPEECH,
            notes="Verified against https://elevenlabs.io/docs/models and "
            "https://elevenlabs.io/docs/api-reference/text-to-speech/convert, and calls to the API, on 2026-10-27. Up "
            "to 10,000 characters a request, 90+ languages. The API takes a seed, but only as best-effort: two takes "
            "of a line with seed 42 differed throughout (correlation 0.41), so supports_seed isn't set. Voice cloning "
            "isn't set up.",
        ),
    )

    def generate(self, input_data: SpeechInput, seed: int | None = None) -> AudioOutput:
        if len(input_data.text) > MAX_CHARACTERS:
            raise ValueError(f"{self.model.id} speaks at most {MAX_CHARACTERS} characters at a time")
        body = {"text": input_data.text, "model_id": self.model.id}
        speech = elevenlabs_api.text_to_speech(self.api_key(), input_data.voice, body)
        self.usage = {"credits": len(input_data.text) * CREDITS_PER_CHARACTER if speech.credits is None
                      else speech.credits}
        _, seconds = read_audio(speech.audio)
        return AudioOutput(speech.audio, seconds)

    def expected_usage(self, size: Size) -> Usage:
        return {"credits": size.chars * CREDITS_PER_CHARACTER}

    def subscription(self) -> Subscription:
        plan = elevenlabs_api.subscription(self.api_key())
        return Subscription(str(plan["tier"]), float(plan["character_limit"]))

    def voices(self) -> list[Voice]:
        return [_voice(voice) for voice in elevenlabs_api.voices(self.api_key())]


def _voice(voice: dict) -> Voice:
    """A voice from the API's list, described by its description, else its labels (accent, age, gender, use)."""
    labels = voice.get("labels") or {}
    description = voice.get("description") or ", ".join(str(value) for value in labels.values() if value)
    return Voice(voice["voice_id"], voice.get("name") or voice["voice_id"], description, voice.get("preview_url"))
