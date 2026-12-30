from server.clients.local_client import ace_step_music
from server.clients.local_client.local_client import LocalClient
from server.clients.payloads import MusicInput
from server.constants.ai_platforms import Model, ModelType

# Hugging Face repo and revision of each local music model, by its catalog id. The revision is pinned, so an
# update to the repo can't change what's downloaded without a change here.
REPOS = {
    "acestep-v1.5-xl-turbo": ("ACE-Step/acestep-v15-xl-turbo-diffusers", "200ba991ae448051e14b0183157e35c2d27c9fb0"),
}


class LocalMusicClient(LocalClient[MusicInput, bytes], model_type=ModelType.MUSIC):
    # What ace_step_music.py and local_audio.py import to run its models.
    LIBRARIES = ("torch", "diffusers", "torchao", "soundfile", "soxr")
    MODELS = (
        Model(
            "local", "acestep-v1.5-xl-turbo", ModelType.MUSIC, max_seconds=600, supports_seed=True,
            supports_audio_reference=True,
            notes="Verified against https://huggingface.co/ACE-Step/acestep-v15-xl-turbo-diffusers, "
            "https://github.com/ace-step/ACE-Step-1.5 and diffusers 0.41.0's AceStepPipeline on 2026-10-20. MIT. "
            "Makes 10 s to 10 min of music (600 s ran on an RTX 5080); takes a seed and a reference track for its "
            "style.",
        ),
    )

    @classmethod
    def still_runs(cls, model_id: str) -> bool:
        # generate() looks the model's repository up by its ID.
        return model_id in REPOS

    def generate(self, input_data: MusicInput, seed: int | None = None) -> bytes:
        repo, revision = REPOS[self.model.id]
        return ace_step_music.generate(
            repo, revision, input_data.prompt, input_data.duration_seconds, input_data.reference_audio, seed
        )
