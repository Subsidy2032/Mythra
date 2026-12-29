"""A line that starts later in its shot: the clip fits it, and the mix, the captions and lip sync follow it."""

import io
import json
import wave

import numpy as np
import pydantic
import pytest
from conftest import kit_lipsync, kit_mp3, make_references, produce, script_dict, shot, states
from test_assembly import damaged_m4a

from server.clients.payloads import AudioOutput
from server.constants.ai_platforms import ModelType
from server.production import assembly as assembly_module
from server.production.audio import InvalidAudioError, read_audio, with_silence_before
from server.production.models import Cut, Shot
from server.production.pipeline import StepFailedError
from server.production.steps import assembly_step


def spoken_shot(line_start, **extra):
    return shot("Mara lowers the bottle, then speaks", characters=["hero"], location="town", line="Still cold.",
                speaker="hero", line_kind="dialogue", line_start_seconds=line_start, **extra)


def script_with(*shots):
    return script_dict(shots=list(shots))


def produced(pipeline, project_id, kit, script):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene, marked=True)
    return scene


def moved(pipeline, project_id, scene, seconds):
    """Edit the script so the first shot's line starts at seconds."""
    script = pipeline.script(project_id, scene).model_copy(deep=True)
    script.shots[0].line_start_seconds = seconds
    pipeline.edit_script(project_id, scene, script)


def recording_lipsync(kit):
    """The audio each lip sync request is given, in order."""
    audio = []

    def handler(request):
        audio.append(request.audio)
        return kit_lipsync(request)

    kit.handlers[ModelType.LIPSYNC] = handler
    return audio


def tone_wav(seconds):
    """A steady 48 kHz stereo tone, never silent, as a WAV file."""
    frames = round(seconds * 48_000)
    left = np.full(frames, 8000, dtype=np.int16)
    output = io.BytesIO()
    with wave.open(output, "wb") as target:
        target.setnchannels(2)
        target.setsampwidth(2)
        target.setframerate(48_000)
        target.writeframes(np.column_stack((left, left)).tobytes())
    return output.getvalue()


def test_a_line_starts_with_its_shot_unless_told_otherwise():
    assert Shot(visual="A shot").line_start_seconds == 0
    with pytest.raises(pydantic.ValidationError):
        Shot(visual="A shot", line_start_seconds=-1)


def test_the_clip_fits_what_comes_before_the_line_and_the_line(pipeline, project_id, kit):
    # Kit voices last 3 s and kit clips 4 or 8 s.
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_with(spoken_shot(2)))
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "voice")

    assert pipeline.scene_length(project_id, scene).shots == {"shot_01": 8}


def test_a_line_that_starts_too_late_for_the_longest_clip_says_so(pipeline, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_with(spoken_shot(6)))
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "voice")

    with pytest.raises(StepFailedError, match=r"The line needs a 9\.0s clip but kit-video's longest clip is 8s"):
        pipeline.run(project_id, scene, "subtitles")


def test_captions_and_the_mix_follow_the_line(pipeline, project_id, kit, monkeypatch):
    mixed = {}
    real = assembly_module.assemble

    def recording(clips, sounds, beds, spoken, *rest):
        mixed.update(sounds=[sound.start for sound in sounds], spoken=spoken)
        return real(clips, sounds, beds, spoken, *rest)

    monkeypatch.setattr(assembly_step, "assemble", recording)
    scene = produced(pipeline, project_id, kit, script_with(shot("First"), spoken_shot(0.5)))

    # shot_02 starts where shot_01's clip ends.
    start = pipeline.scene_length(project_id, scene).shots["shot_01"]
    captions = pipeline.read_take(project_id, scene, "subtitles").decode()
    assert f"shot_02\n00:00:0{start}.500 --> 00:00:0{start + 3}.500" in captions
    assert mixed["sounds"] == [start + 0.5]
    assert mixed["spoken"] == [(start + 0.5, start + 3.5)]


def test_lip_sync_hears_silence_before_a_later_line(pipeline, project_id, kit):
    audio = recording_lipsync(kit)
    produced(pipeline, project_id, kit, script_with(spoken_shot(1.5, seconds=8)))

    extension, seconds = read_audio(audio[0])
    assert extension == ".wav"
    assert seconds == pytest.approx(4.5, abs=0.1)


def test_lip_sync_gets_a_line_that_starts_with_its_shot_as_it_is(pipeline, project_id, kit):
    audio = recording_lipsync(kit)
    scene = produced(pipeline, project_id, kit, script_with(spoken_shot(0)))

    assert audio[0] == pipeline.read_take(project_id, scene, "voice", shot="shot_01")


@pytest.mark.parametrize("line_start", [0, 0.5])
@pytest.mark.parametrize("voice", [damaged_m4a(3, good=0.25), tone_wav(0)], ids=["damaged", "empty"])
def test_a_voice_that_cant_be_used_isnt_sent_to_lip_sync(pipeline, project_id, kit, voice, line_start):
    # As one saved before uploads were decoded can be: what's left of it would be sent, and paid for.
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_with(spoken_shot(line_start)))
    kit.handlers[ModelType.SPEECH] = lambda request: AudioOutput(voice, 3.0)
    audio = recording_lipsync(kit)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    make_references(pipeline, project_id, scene)
    for step in ("voice", "keyframe", "video"):
        pipeline.run(project_id, scene, step)

    with pytest.raises(StepFailedError, match="Shot 1's voice can't be lip-synced: it's damaged, or there's no"):
        pipeline.run(project_id, scene, "lipsync")
    assert audio == []


def test_moving_a_line_within_its_clip_keeps_the_video(pipeline, project_id, kit):
    scene = produced(pipeline, project_id, kit, script_with(spoken_shot(0)))

    moved(pipeline, project_id, scene, 0.5)

    current = states(pipeline, project_id, scene)
    assert current[("video", "shot_01")] == "done"
    assert current[("voice", "shot_01")] == "done"
    assert current[("lipsync", "shot_01")] == "stale"
    assert current[("subtitles", None)] == "stale"
    assert current[("assembly", None)] == "stale"


def test_moving_a_line_past_its_clip_needs_a_longer_video(pipeline, project_id, kit):
    scene = produced(pipeline, project_id, kit, script_with(spoken_shot(0)))

    moved(pipeline, project_id, scene, 2)

    assert states(pipeline, project_id, scene, "video") == {("video", "shot_01"): "stale"}


def test_a_dissolve_cant_start_before_a_later_line_ends(pipeline, project_id, kit):
    script = script_with(spoken_shot(0.5), shot("Next", seconds=4))
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "voice")

    pipeline.set_cut(project_id, scene, "shot_02", Cut(kind="dissolve", seconds=1))

    with pytest.raises(StepFailedError, match=r"shorten the dissolve to 0\.5s or less"):
        pipeline.run(project_id, scene, "subtitles")


def test_silence_goes_before_the_audio_and_nothing_is_lost():
    with wave.open(io.BytesIO(with_silence_before(tone_wav(1.0), 0.5))) as result:
        assert (result.getnchannels(), result.getsampwidth(), result.getframerate()) == (2, 2, 48_000)
        samples = np.frombuffer(result.readframes(result.getnframes()), dtype=np.int16)

    silence, sound = samples[: 24_000 * 2], samples[24_000 * 2 :]
    assert not silence.any()
    assert len(sound) == 48_000 * 2
    assert (sound == 8000).all()


def test_silence_goes_before_audio_with_something_behind_it():
    whole = with_silence_before(kit_mp3("line", 1), 0.5)
    assert with_silence_before(kit_mp3("line", 1) + bytes(500), 0.5) == whole


@pytest.mark.parametrize("data", [b"not audio at all", tone_wav(0)], ids=["text", "empty"])
def test_silence_cant_go_before_what_isnt_audio(data):
    with pytest.raises(InvalidAudioError) as refused:
        with_silence_before(data, 1.0)
    assert str(refused.value) == "The file can't be read as audio"
