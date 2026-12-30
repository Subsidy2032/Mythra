from server.clients.local_client import ltx_video
from server.clients.local_client.local_client import LocalClient
from server.clients.payloads import VideoInput
from server.constants.ai_platforms import Model, ModelType

# Hugging Face repo and revision of each local video model, by its catalog id. The revision is pinned, so an update to
# the repo can't change what's downloaded without a change here.
REPOS = {
    "ltx-2.5-distilled": ("Lightricks/LTX-2.5-Diffusers", "4791a1100e0cf97f7ed5c55c12dd71dce13f9dd3"),
}

# Width and height for each aspect ratio: about half a megapixel, the model's own single-pass size for 16:9. Sides
# are multiples of 32, as the pipeline requires.
SIZES = {
    "16:9": (960, 544),
    "9:16": (544, 960),
    "1:1": (736, 736),
}
DEFAULT_ASPECT_RATIO = "16:9"


class LocalVideoClient(LocalClient[VideoInput, bytes], model_type=ModelType.VIDEO):
    # What ltx_video.py imports to run its models.
    LIBRARIES = ("torch", "diffusers", "transformers", "huggingface_hub", "PIL")
    MODELS = (
        Model(
            "local", "ltx-2.5-distilled", ModelType.VIDEO, supports_first_frame=True,
            clip_seconds=(3, 4), aspect_ratios=tuple(SIZES), supports_seed=True,
            notes="Verified against https://huggingface.co/Lightricks/LTX-2.5-Diffusers and diffusers 0.41.0's "
            "LTX2ImageToVideoPipeline on 2026-10-27. LTX-2.x Community License: free under US$10M annual revenue. "
            "Starts from the keyframe; takes no reference images. Made at about 0.5 MP and 24 fps. Clips of up to "
            "4 s fit a 16 GB GPU (5 s ran out of memory). The same seed gave byte-identical clips. On an RTX 5080, "
            "a 4 s clip took 76 s, or 104 s with loading.",
        ),
    )

    @classmethod
    def still_runs(cls, model_id: str) -> bool:
        # generate() looks the model's repository up by its ID.
        return model_id in REPOS

    def generate(self, input_data: VideoInput, seed: int | None = None) -> bytes:
        if input_data.first_frame is None:
            raise ValueError(f"{self.model.id} starts every clip from the shot's keyframe, and none was given")
        width, height = SIZES[input_data.aspect_ratio or DEFAULT_ASPECT_RATIO]
        repo, revision = REPOS[self.model.id]
        return ltx_video.generate(
            repo, revision, input_data.prompt, input_data.first_frame, width, height,
            input_data.duration_seconds, seed,
        )
