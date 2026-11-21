"""Makes sound effects and ambience with ElevenLabs' sound effects model, from a description and a length."""

from server.clients.elevenlabs_client import elevenlabs_api
from server.clients.elevenlabs_client.elevenlabs_client import ElevenLabsClient
from server.clients.payloads import SoundInput
from server.clients.usage import Size, Usage
from server.constants.ai_platforms import Model, ModelType

# The shortest effect the API makes (duration_seconds is at least 0.5); a shorter request gets 0.5 s.
MIN_SECONDS = 0.5
# Credits a second costs when the length is given, as it always is here
# (https://elevenlabs.io/docs/overview/capabilities/sound-effects, 2026-11-21).
CREDITS_PER_SECOND = 40


class ElevenLabsSoundClient(ElevenLabsClient[SoundInput, bytes], model_type=ModelType.SOUND):
    MODELS = (
        Model(
            "elevenlabs", "eleven_text_to_sound_v3", ModelType.SOUND, max_seconds=30,
            notes="Verified against https://elevenlabs.io/docs/api-reference/text-to-sound-effects/convert and "
            "https://elevenlabs.io/docs/overview/capabilities/sound-effects on 2026-11-21. 0.5 to 30 s; makes "
            "clips that loop seamlessly (v3 only; v2 is deprecated and removed on 2027-03-01). No seed. Royalty-free "
            "for commercial use on paid plans.",
        ),
    )

    def generate(self, input_data: SoundInput, seed: int | None = None) -> bytes:
        seconds = max(input_data.duration_seconds, MIN_SECONDS)
        body = {
            "text": input_data.prompt,
            "duration_seconds": seconds,
            "loop": input_data.loop,
            "model_id": self.model.id,
        }
        sound = elevenlabs_api.sound_effect(self.api_key(), body)
        self.usage = self.credits(sound.credits, seconds * CREDITS_PER_SECOND)
        return sound.data

    def expected_usage(self, size: Size) -> Usage:
        return {"credits": max(size.seconds, MIN_SECONDS) * CREDITS_PER_SECOND}
