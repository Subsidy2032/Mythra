from server.clients.local_client import ace_step_music
from server.clients.local_client.local_client import LocalClient
from server.clients.payloads import MusicInput
from server.constants.ai_platforms import ModelType

# Hugging Face repo and revision of each local music model, by its catalog id. The revision is pinned, so an
# update to the repo can't change what's downloaded without a change here.
REPOS = {
    "acestep-v1.5-xl-turbo": ("ACE-Step/acestep-v15-xl-turbo-diffusers", "200ba991ae448051e14b0183157e35c2d27c9fb0"),
}


class LocalMusicClient(LocalClient[MusicInput, bytes], model_type=ModelType.MUSIC):
    def generate(self, input_data: MusicInput, seed: int | None = None) -> bytes:
        repo, revision = REPOS[self.model.id]
        return ace_step_music.generate(
            repo, revision, input_data.prompt, input_data.duration_seconds, input_data.reference_audio, seed
        )
