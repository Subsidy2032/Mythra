"""Composes instrumental music with ElevenLabs' Eleven Music, from a prompt and a length."""

from server.clients.elevenlabs_client import elevenlabs_api
from server.clients.elevenlabs_client.elevenlabs_client import ElevenLabsClient
from server.clients.payloads import MusicInput
from server.clients.usage import Size, Usage
from server.constants.ai_platforms import Model, ModelType

# The shortest track the API makes (music_length_ms is at least 3000); a shorter request gets 3 s, which assembly fades
# out at the scene's end.
MIN_SECONDS = 3
# Credits a second of music costs, for estimates and when the answer doesn't say: 900 a minute (ElevenLabs' pricing
# page, https://elevenlabs.io/de/pricing, 2026-11-21).
CREDITS_PER_SECOND = 15


class ElevenLabsMusicClient(ElevenLabsClient[MusicInput, bytes], model_type=ModelType.MUSIC):
    MODELS = (
        Model(
            "elevenlabs", "music_v2_5", ModelType.MUSIC, max_seconds=300,
            notes="Verified against https://elevenlabs.io/docs/api-reference/music/compose and "
            "https://elevenlabs.io/docs/overview/capabilities/music on 2026-11-21. Paid plans only. 3 s to 5 min "
            "(the API reference allows 10 min; the capabilities and pricing pages say 5). The API takes a seed only "
            "with a composition plan, not a prompt, so supports_seed isn't set. A reference track can only be an "
            "earlier ElevenLabs song (conditioning_ref), not an uploaded file, so supports_audio_reference isn't set. "
            "Music terms (https://elevenlabs.io/music-terms): self-serve plans allow online and offline commercial "
            "use except film, TV, radio and studio games, which need Enterprise.",
        ),
    )

    def generate(self, input_data: MusicInput, seed: int | None = None) -> bytes:
        seconds = max(input_data.duration_seconds, MIN_SECONDS)
        body = {
            "prompt": input_data.prompt,
            "music_length_ms": round(seconds * 1000),
            "model_id": self.model.id,
            # Scores play under voice lines, as the local model's do.
            "force_instrumental": True,
        }
        music = elevenlabs_api.compose_music(self.api_key(), body)
        self.usage = self.credits(music.credits, seconds * CREDITS_PER_SECOND)
        return music.data

    def expected_usage(self, size: Size) -> Usage:
        return {"credits": max(size.seconds, MIN_SECONDS) * CREDITS_PER_SECOND}
