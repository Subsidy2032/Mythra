"""Makes a still of the frame a shot ends on, for a shot whose script gives one (last_frame): its video goes from its
keyframe to it. It's drawn with the shot's keyframe as its first reference image, so the two show the same place,
people and light, and the video doesn't have to morph one into the other."""

from server.production.steps.keyframe_step import ShotPictureStep
from server.production.steps.shot_prompt import END_FRAME, describe_end_frame, has_end_frame, keyframe_target


class EndFrameStep(ShotPictureStep):
    NAME = END_FRAME
    LABEL = "End frame"
    FRAME = "last"
    REQUIRES = ("script", "reference_image", "keyframe")

    def pictures(self, ctx, shot):
        return has_end_frame(ctx, shot)

    def describe(self, project, shot, references):
        return describe_end_frame(project, shot, references)

    def first_pictures(self, ctx, shot):
        return [keyframe_target(ctx, shot.id)]
