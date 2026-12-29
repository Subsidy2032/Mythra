import io
import json
import wave
from fractions import Fraction

import av
import numpy as np
import pytest
from av.audio.stream import AudioStream
from conftest import (
    KIT_LIPSYNC_COLOR,
    KIT_VIDEO_COLOR,
    kit_mp3,
    mark_speakers,
    produce,
    script_dict,
    shot,
    states,
)

from server.clients.mock_client.mock_mp4 import mp4, mp4_shape, panning
from server.clients.video_files import mp4_from_frames
from server.constants.ai_platforms import ModelType
from server.production.assembly import (
    DUCK_DB,
    SAMPLE_RATE,
    AssemblyError,
    Bed,
    Clip,
    Sound,
    Span,
    _mix,
    _samples,
    assemble,
)
from server.production.captions import Cue, Part, joined
from server.production.loudness import STANDARDS, Loudness, measure
from server.production.models import Cut, Edge, Script
from server.production.pipeline import StepFailedError, StepNotReadyError
from server.production.steps.film_step import join

RED, GREEN = (200, 40, 40), (40, 200, 40)


def samples_of(seconds: float, amplitude: float = 0.5, frequency: float = 440) -> np.ndarray:
    """A sine tone's samples, as 16-bit integers."""
    times = np.arange(round(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    return (amplitude * 32767 * np.sin(2 * np.pi * frequency * times)).astype(np.int16)


def tone(seconds: float, amplitude: float = 0.5, frequency: float = 440) -> bytes:
    """A mono WAV of a sine tone."""
    return wav_of(samples_of(seconds, amplitude, frequency))


def wav_of(wave_data: np.ndarray) -> bytes:
    """A mono WAV of 16-bit samples."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(SAMPLE_RATE)
        file.writeframes(wave_data.tobytes())
    return buffer.getvalue()


def encoded(container: str, codec: str, seconds: float, rate: int = SAMPLE_RATE, **options: str) -> bytes:
    """A mono file of a sine tone, written by FFmpeg in the container (with options of its writer) and codec."""
    output = io.BytesIO()
    with av.open(output, "w", format=container, options=options) as target:
        stream = target.add_stream(codec, rate=rate, layout="mono")
        assert isinstance(stream, AudioStream)
        whole = av.AudioFrame.from_ndarray(samples_of(seconds)[None], "s16", "mono")
        whole.sample_rate, whole.pts = SAMPLE_RATE, 0
        resampler = av.AudioResampler(stream.format, stream.layout, stream.rate, stream.frame_size or None)
        for frame in [*resampler.resample(whole), *resampler.resample(None)]:
            target.mux(stream.encode(frame))
        target.mux(stream.encode())
    return output.getvalue()


def damaged_m4a(seconds: float, good: float) -> bytes:
    """An M4A whose sound is overwritten after its first good part (from 0 to 1), up to the index behind it."""
    data = encoded("ipod", "aac", seconds)
    start, end = data.index(b"mdat") + 4, data.index(b"moov") - 4
    first = start + int((end - start) * good)
    return data[:first] + b"\xff" * (end - first) + data[end:]


@pytest.fixture
def files(tmp_path):
    """Writes test files and returns their paths."""

    def write(name, data):
        path = tmp_path / name
        path.write_bytes(data)
        return path

    return write


def level(mix: np.ndarray, start: float, end: float) -> float:
    """The mix's RMS level between two times."""
    part = mix[:, round(start * SAMPLE_RATE) : round(end * SAMPLE_RATE)]
    return float(np.sqrt(np.mean(part**2)))


def frames(data: bytes) -> tuple[Fraction, list[np.ndarray]]:
    """The MP4's frame rate and its frames as RGB arrays."""
    with av.open(io.BytesIO(data), "r") as source:
        stream = source.streams.video[0]
        rate = Fraction(stream.average_rate.numerator, stream.average_rate.denominator)
        return rate, [frame.to_ndarray(format="rgb24") for frame in source.decode(stream)]


def color_at(data: bytes, seconds: float, x: int, y: int) -> tuple[int, ...]:
    fps, pictures = frames(data)
    return tuple(int(value) for value in pictures[int(seconds * fps)][y, x])


def near(color, expected, tolerance=24) -> bool:
    return all(abs(a - b) <= tolerance for a, b in zip(color, expected, strict=True))


def text_track(data: bytes) -> list[tuple[float, float, str]] | None:
    """The MP4's captions as (start, end, text), leaving out the empty samples between them; None without a track."""
    with av.open(io.BytesIO(data), "r") as source:
        if not source.streams.subtitles:
            return None
        stream = source.streams.subtitles[0]
        assert stream.codec_context.name == "mov_text"
        captions = []
        for packet in source.demux(stream):
            # A sample is the text's length in two bytes, then the text.
            if packet.size > 2 and packet.pts is not None and packet.duration is not None:
                start, seconds = packet.pts * packet.time_base, packet.duration * packet.time_base
                captions.append((float(start), float(start + seconds), bytes(packet)[2:].decode()))
        return captions


def mock_clip(files, name, color, seconds, width=160, height=90):
    return files(name, mp4(width, height, color, panning(width, height, seconds)))


# Picture


def test_shots_play_back_to_back_for_their_planned_lengths(files):
    # The red clip is a second short of its shot, so its last frame holds; the green one is a second long, so it's cut.
    red, green = mock_clip(files, "red.mp4", RED, 3), mock_clip(files, "green.mp4", GREEN, 5)
    scene = assemble([Clip(red, 4), Clip(green, 4)], [], [], [])

    assert mp4_shape(scene) == (8.0, 160, 90)
    fps, pictures = frames(scene)
    assert (fps, len(pictures)) == (8, 64)
    # A corner the mock's moving square never reaches shows each clip's background.
    for seconds, color in [(0.5, RED), (3.5, RED), (4.5, GREEN), (7.9, GREEN)]:
        assert near(color_at(scene, seconds, 4, 4), color), seconds


def test_a_clip_of_another_shape_is_letterboxed(files):
    wide, tall = mock_clip(files, "wide.mp4", RED, 2), mock_clip(files, "tall.mp4", GREEN, 2, width=90, height=160)
    scene = assemble([Clip(wide, 2), Clip(tall, 2)], [], [], [])

    assert mp4_shape(scene) == (4.0, 160, 90)
    # The tall clip is scaled to the scene's height and centred, with black either side.
    assert near(color_at(scene, 3, 80, 4), GREEN)
    assert near(color_at(scene, 3, 4, 45), (0, 0, 0))
    assert near(color_at(scene, 3, 155, 45), (0, 0, 0))


def test_the_frame_rate_is_the_fastest_clips_up_to_30(files):
    slow = mock_clip(files, "slow.mp4", RED, 1)
    fast = files("fast.mp4", mp4_from_frames(np.zeros((60, 90, 160, 3), dtype=np.uint8), 60))
    scene = assemble([Clip(slow, 1), Clip(fast, 1)], [], [], [])

    fps, pictures = frames(scene)
    assert (fps, len(pictures)) == (30, 60)


def test_overlapping_clips_dissolve(files):
    red, green = mock_clip(files, "red.mp4", RED, 2), mock_clip(files, "green.mp4", GREEN, 2)
    scene = assemble([Clip(red, 2, start=0), Clip(green, 2, start=1)], [], [], [])

    assert mp4_shape(scene) == (3.0, 160, 90)
    assert near(color_at(scene, 0.5, 4, 4), RED)
    # Halfway through the dissolve, half of each.
    assert near(color_at(scene, 1.5, 4, 4), (120, 120, 40))
    assert near(color_at(scene, 2.5, 4, 4), GREEN)


def test_clips_fade_to_and_from_black(files):
    red, green = mock_clip(files, "red.mp4", RED, 2), mock_clip(files, "green.mp4", GREEN, 2)
    scene = assemble([Clip(red, 2, fade_out=0.5), Clip(green, 2, fade_in=0.5)], [], [], [])

    assert mp4_shape(scene) == (4.0, 160, 90)
    assert near(color_at(scene, 1.0, 4, 4), RED)
    # Darkest where they meet, and part way to black through each fade (the mock clips have 8 frames a second).
    assert near(color_at(scene, 1.95, 4, 4), (0, 0, 0))
    assert 40 < color_at(scene, 1.75, 4, 4)[0] < 160
    assert 40 < color_at(scene, 2.25, 4, 4)[1] < 160
    assert near(color_at(scene, 3.0, 4, 4), GREEN)


def test_black_is_held_before_and_after_the_picture(files):
    red = mock_clip(files, "red.mp4", RED, 2)
    bed = Bed(files("rain.wav", tone(4)), 0, loop=False, ducked=False)
    scene = assemble([Clip(red, 2, start=1)], [], [bed], [], seconds=4)

    assert mp4_shape(scene) == (4.0, 160, 90)
    for seconds, color in [(0.5, (0, 0, 0)), (2, RED), (3.5, (0, 0, 0))]:
        assert near(color_at(scene, seconds, 4, 4), color), seconds
    sound = audio_of(scene)
    assert np.abs(sound[:, : round(0.9 * SAMPLE_RATE)]).max() < 0.01
    assert np.abs(sound[:, round(1.5 * SAMPLE_RATE) : round(2.5 * SAMPLE_RATE)]).max() > 0.1
    assert np.abs(sound[:, round(3.1 * SAMPLE_RATE) :]).max() < 0.01


def test_a_clip_plays_from_its_offset(files):
    # A second of red, then a second of green.
    pictures = np.zeros((48, 90, 160, 3), dtype=np.uint8)
    pictures[:24], pictures[24:] = RED, GREEN
    clip = files("two.mp4", mp4_from_frames(pictures, 24))
    scene = assemble([Clip(clip, 1.5, offset=0.75)], [], [], [])

    assert mp4_shape(scene) == (1.5, 160, 90)
    assert near(color_at(scene, 0.1, 80, 45), RED)
    assert near(color_at(scene, 0.5, 80, 45), GREEN)
    # Past the end of the clip, its last frame is held.
    assert near(color_at(scene, 1.4, 80, 45), GREEN)


def test_a_file_without_a_picture_fails(files):
    with pytest.raises(AssemblyError, match=r"voice\.wav has no video"):
        assemble([Clip(files("voice.wav", tone(1)), 1)], [], [], [])
    with pytest.raises(AssemblyError, match=r"junk\.mp4 can't be read"):
        assemble([Clip(files("junk.mp4", b"not a video"), 1)], [], [], [])


# Captions


def test_captions_are_a_text_track(files):
    clip = mock_clip(files, "red.mp4", RED, 4)
    captions = [Cue(0, 3, "[Heavy rain]"), Cue(0.5, 2.5, "<i>Nobody expected him back.</i>"), Cue(3.5, 4, "Bye")]
    scene = assemble([Clip(clip, 4)], [], [], [], captions)

    # Overlapping captions are shown together, since the track shows one text at a time.
    assert text_track(scene) == [
        (0, 0.5, "[Heavy rain]"),
        (0.5, 2.5, "[Heavy rain]\nNobody expected him back."),
        (2.5, 3, "[Heavy rain]"),
        (3.5, 4, "Bye"),
    ]
    assert mp4_shape(scene) == (4.0, 160, 90)


def test_a_scene_without_captions_has_no_text_track(files):
    assert text_track(assemble([Clip(mock_clip(files, "red.mp4", RED, 1), 1)], [], [], [])) is None


# Sound


def test_sounds_start_at_their_times(files):
    mix = _mix(4 * SAMPLE_RATE, [Sound(files("line.wav", tone(1)), 2.0, 0)], [], [])

    assert level(mix, 0, 1.9) == 0
    # A mono sound is centred: each channel gets it 3 dB down.
    assert level(mix, 2.1, 2.9) == pytest.approx(0.5 / np.sqrt(2) * 10 ** (-3 / 20), rel=0.01)
    assert level(mix, 3.1, 4) == 0


def test_a_sound_is_shortened_from_either_end_and_fades_out(files):
    # Half a second quiet, a second loud, and half a second quiet again.
    quiet = samples_of(0.5, 0.05)
    sound = files("door.wav", wav_of(np.concatenate([quiet, samples_of(1, 0.5), quiet])))
    whole = _mix(4 * SAMPLE_RATE, [Sound(sound, 1, 0)], [], [])
    cut = _mix(4 * SAMPLE_RATE, [Sound(sound, 1, 0, offset=0.5, trim_end=0.5)], [], [])
    faded = _mix(4 * SAMPLE_RATE, [Sound(sound, 1, 0, offset=0.5, trim_end=0.5, fade_out=0.5)], [], [])

    # It starts when it did, with its loud part, and ends when that does.
    assert level(cut, 1.1, 1.9) == pytest.approx(level(whole, 1.6, 2.4), rel=0.01)
    assert level(cut, 2.01, 4) == 0
    assert level(whole, 2.6, 2.9) > 0
    assert level(faded, 1.1, 1.4) == pytest.approx(level(cut, 1.1, 1.4), rel=0.01)
    assert level(faded, 1.9, 2) < level(cut, 1.9, 2) / 5


def test_a_sound_is_cut_at_the_scenes_end(files):
    mix = _mix(2 * SAMPLE_RATE, [Sound(files("long.wav", tone(3)), 1.5, 0)], [], [])
    assert mix.shape == (2, 2 * SAMPLE_RATE)
    # Faded out as it's cut, so it doesn't click.
    assert abs(mix[:, -1]).max() == 0


def test_gains_set_levels(files):
    path = files("line.wav", tone(1))
    loud = _mix(SAMPLE_RATE, [Sound(path, 0, 0)], [], [])
    quiet = _mix(SAMPLE_RATE, [Sound(path, 0, -20)], [], [])
    assert level(quiet, 0.1, 0.9) == pytest.approx(level(loud, 0.1, 0.9) / 10, rel=0.01)


def test_a_looped_bed_lasts_the_whole_scene(files):
    path = files("rain.wav", tone(1.5))
    looped = _mix(5 * SAMPLE_RATE, [], [Bed(path, 0, loop=True, ducked=False)], [])
    once = _mix(5 * SAMPLE_RATE, [], [Bed(path, 0, loop=False, ducked=False)], [])

    assert level(looped, 3, 3.9) == pytest.approx(level(looped, 0.1, 1), rel=0.01)
    assert level(once, 1.6, 5) == 0


def test_beds_play_and_fade_with_the_picture(files):
    bed = Bed(files("music.wav", tone(4)), 0, loop=False, ducked=False)
    mix = _mix(5 * SAMPLE_RATE, [], [bed], [], Span(1, 4, fade_in=0.5, fade_out=1))

    # Silent in the black before and after the picture.
    assert level(mix, 0, 0.99) == 0
    assert level(mix, 4.01, 5) == 0
    assert level(mix, 1, 1.1) < level(mix, 2, 3) / 5
    assert level(mix, 3.9, 4) < level(mix, 2, 3) / 5


def test_a_bed_with_a_place_of_its_own_plays_there(files):
    bed = Bed(files("music.wav", tone(10)), 0, loop=False, ducked=False, start=1, end=4, fade_in=0, fade_out=1)
    # The picture's span and fades are for the beds left under it.
    mix = _mix(6 * SAMPLE_RATE, [], [bed], [], Span(0, 6, fade_in=2, fade_out=2))

    assert level(mix, 0, 0.99) == 0
    assert level(mix, 4.01, 6) == 0
    assert level(mix, 1.1, 1.3) == pytest.approx(level(mix, 2, 3), rel=0.01)
    assert level(mix, 3.9, 4) < level(mix, 2, 3) / 5


def test_a_bed_starts_as_far_into_its_file_as_its_offset(files):
    # A second of a quiet tone, then a loud one.
    sound = files("music.wav", wav_of(np.concatenate([samples_of(1, 0.05), samples_of(3, 0.5)])))
    late = _mix(3 * SAMPLE_RATE, [], [Bed(sound, 0, loop=False, ducked=False, offset=0.5)], [])
    whole = _mix(3 * SAMPLE_RATE, [], [Bed(sound, 0, loop=False, ducked=False)], [])

    assert level(late, 0.6, 0.9) == pytest.approx(level(whole, 1.1, 1.4), rel=0.01)
    assert level(late, 0.1, 0.4) == pytest.approx(level(whole, 0.6, 0.9), rel=0.01)


def test_a_looped_bed_comes_round_from_its_offset(files):
    # Half a second quiet, then a second loud: with the loop's crossfade, it comes round every second.
    sound = files("rain.wav", wav_of(np.concatenate([samples_of(0.5, 0.05), samples_of(1, 0.5)])))
    looped = _mix(4 * SAMPLE_RATE, [], [Bed(sound, 0, loop=True, ducked=False)], [])
    slid = _mix(4 * SAMPLE_RATE, [], [Bed(sound, 0, loop=True, ducked=False, offset=0.25)], [])
    # A whole turn of the loop later, it's where it was.
    turned = _mix(4 * SAMPLE_RATE, [], [Bed(sound, 0, loop=True, ducked=False, offset=1.25)], [])

    assert level(slid, 1.0, 1.2) == pytest.approx(level(looped, 1.25, 1.45), rel=0.01)
    assert level(turned, 0.5, 3.5) == pytest.approx(level(slid, 0.5, 3.5), rel=0.01)
    assert level(slid, 3, 3.9) > 0


def test_ducked_beds_drop_under_spoken_lines(files):
    bed = Bed(files("music.wav", tone(4)), 0, loop=False, ducked=True)
    mix = _mix(4 * SAMPLE_RATE, [], [bed], [(1.0, 2.0)])

    assert level(mix, 1.1, 1.9) == pytest.approx(level(mix, 2.5, 2.9) * 10 ** (DUCK_DB / 20), rel=0.01)
    # It ramps down before the line and back up after it.
    assert level(mix, 2.5, 2.9) > level(mix, 2.1, 2.2) > level(mix, 1.1, 1.9)


def audio_of(data: bytes) -> np.ndarray:
    """The MP4's sound as stereo samples."""
    with av.open(io.BytesIO(data), "r") as source:
        chunks = [frame.to_ndarray() for frame in source.decode(source.streams.audio[0])]
    return np.concatenate(chunks, axis=1)


@pytest.mark.parametrize("name", list(STANDARDS))
@pytest.mark.parametrize("amplitude", [0.02, 0.9])
def test_the_scene_is_brought_to_its_loudness(files, name, amplitude):
    target = STANDARDS[name].loudness
    clip = mock_clip(files, "red.mp4", RED, 4)
    # Three loud lines at once would clip without the limiter.
    line = files("line.wav", tone(3, amplitude=amplitude))
    scene = assemble([Clip(clip, 4)], [Sound(line, 0.5, 0)] * 3, [], [], loudness=target)

    measured = measure(audio_of(scene), SAMPLE_RATE)
    assert measured.lufs == pytest.approx(target.lufs, abs=0.5)
    assert measured.true_peak_db <= target.true_peak_db


def test_peaks_are_held_under_the_ceiling(files):
    # A quiet bed under short loud hits: turning it up to the target would push the hits far past the ceiling.
    hits = [Sound(files(f"hit{i}.wav", tone(0.05, amplitude=0.95)), i * 0.5, 0) for i in range(8)]
    bed = Bed(files("rain.wav", tone(4, amplitude=0.02)), 0, loop=False, ducked=False)
    target = Loudness(-14, -1)
    scene = assemble([Clip(mock_clip(files, "red.mp4", RED, 4), 4)], hits, [bed], [], loudness=target)

    measured = measure(audio_of(scene), SAMPLE_RATE)
    assert measured.lufs == pytest.approx(target.lufs, abs=0.5)
    assert measured.true_peak_db <= target.true_peak_db


def test_a_silent_scene_stays_silent(files):
    scene = assemble([Clip(mock_clip(files, "red.mp4", RED, 2), 2)], [], [], [], loudness=Loudness(-14, -1))
    assert np.abs(audio_of(scene)).max() == 0


def test_the_scene_has_its_mix_as_sound(files):
    clip = mock_clip(files, "red.mp4", RED, 2)
    scene = assemble([Clip(clip, 2)], [Sound(files("line.wav", tone(1)), 0.5, 0)], [], [])

    with av.open(io.BytesIO(scene), "r") as source:
        audio = source.streams.audio[0]
        assert (audio.codec_context.name, audio.sample_rate, audio.channels) == ("aac", SAMPLE_RATE, 2)
        assert audio.duration is not None
        assert float(audio.duration * audio.time_base) == pytest.approx(2.0, abs=0.03)


@pytest.mark.parametrize(("data", "seconds"), [
    # Its last frame, of 4608 samples, is the one cut short.
    (encoded("flac", "flac", 2)[:-20], 1.92),
    (encoded("mp3", "libmp3lame", 2) + bytes(500), 2),
    # The second starts with a header of its own that isn't sound, at another rate.
    (encoded("mp3", "libmp3lame", 1) + encoded("mp3", "libmp3lame", 1, rate=44_100), 2),
], ids=["flac-cut-short", "zeros-behind-an-mp3", "joined-mp3s"])
def test_what_cant_be_decoded_is_left_out(files, data, seconds):
    mix = _mix(3 * SAMPLE_RATE, [Sound(files("line", data), 0, 0)], [], [])

    whole = level(_mix(SAMPLE_RATE, [Sound(files("tone.wav", tone(1)), 0, 0)], [], []), 0.1, 0.9)
    assert level(mix, 0.1, 0.9) == pytest.approx(whole, rel=0.05)
    assert level(mix, seconds - 0.4, seconds - 0.1) == pytest.approx(whole, rel=0.05)
    assert level(mix, seconds + 0.1, 3) == 0


def test_sound_with_nothing_that_can_be_decoded_fails(files):
    line = files("line.m4a", damaged_m4a(1, good=0))
    with pytest.raises(AssemblyError) as failed:
        _mix(SAMPLE_RATE, [Sound(line, 0, 0)], [], [])
    assert str(failed.value) == "line.m4a has no sound that can be read"


def test_a_clip_whose_sound_cant_be_decoded_is_silent(files):
    clip = files("clip.mp4", damaged_m4a(1, good=0))
    assert not _mix(SAMPLE_RATE, [Sound(clip, 0, 0, silent_without_audio=True)], [], []).any()


def test_what_ffmpeg_said_of_the_sound_left_out_is_logged(files, caplog):
    _mix(SAMPLE_RATE, [Sound(files("line.mp3", encoded("mp3", "libmp3lame", 1) + bytes(500)), 0, 0)], [], [])
    [record] = [record for record in caplog.records if record.getMessage() == "sound left out"]
    assert (record.fields["lost"], bool(record.fields["error"])) == (1, True)


def test_an_empty_sound_is_silent(files):
    assert not _mix(SAMPLE_RATE, [Sound(files("line.wav", tone(0)), 0, 0)], [], []).any()


@pytest.mark.parametrize("data", [
    encoded("mp3", "libmp3lame", 1, rate=44_100), encoded("ipod", "aac", 1), encoded("flac", "flac", 1), tone(1),
], ids=["mp3", "m4a", "flac", "wav"])
def test_a_sound_file_that_decodes_whole_is_played_whole(files, data):
    resampler = av.AudioResampler(format="fltp", layout="stereo", rate=SAMPLE_RATE)
    with av.open(io.BytesIO(data), "r") as source:
        pieces = [piece for frame in source.decode(audio=0) for piece in resampler.resample(frame)]
    pieces += resampler.resample(None)

    assert np.array_equal(_samples(files("line", data)), np.concatenate([p.to_ndarray() for p in pieces], axis=1))


def test_what_ffmpeg_said_about_a_file_is_only_logged(files, caplog):
    with pytest.raises(AssemblyError) as failed:
        _mix(SAMPLE_RATE, [Sound(files("line.mp3", b"not sound"), 0, 0)], [], [])
    assert str(failed.value) == "line.mp3 can't be read"
    [record] = [record for record in caplog.records if record.getMessage() == "file can't be read"]
    assert "Invalid data" in record.fields["error"]


def test_sound_with_too_many_channels_to_mix_fails(files, caplog):
    nine = tone(1)
    # The header's number of channels, of 16-bit samples, and how many bytes one sample of each takes.
    nine = nine[:22] + b"\x09\0" + nine[24:32] + b"\x12\0" + nine[34:]
    with pytest.raises(AssemblyError) as failed:
        _mix(SAMPLE_RATE, [Sound(files("line.wav", nine), 0, 0)], [], [])
    assert str(failed.value) == "line.wav has no sound that can be read"
    [record] = [record for record in caplog.records if record.getMessage() == "file can't be read"]
    assert "Invalid argument" in record.fields["error"]


# Scenes joined, as the whole film joins them (film_step.join)


def scene_video(files, name, picture, sound_at, text):
    """A scene put together as assembly does: picture, a 2 s clip, with a half-second tone sound_at seconds in and a
    caption over it, brought to the web's loudness."""
    tone_file = files(f"{name}.wav", tone(0.5, amplitude=0.3))
    return files(name, assemble([Clip(picture, 2)], [Sound(tone_file, sound_at, 0)], [], [],
                                [Cue(sound_at, sound_at + 0.5, text)], STANDARDS["web"].loudness))


def test_scenes_join_at_the_largest_size_and_fastest_frame_rate(files):
    # A wide scene at the mock's 8 frames a second, then a larger, squarer one at 24.
    wide = scene_video(files, "one.mp4", mock_clip(files, "red.mp4", RED, 2), 0.5, "One")
    square = np.zeros((48, 180, 240, 3), dtype=np.uint8)
    square[:] = GREEN
    larger = scene_video(files, "two.mp4", files("green.mp4", mp4_from_frames(square, 24)), 1.0, "Two")
    film = join([(wide, 0.0, 2.0), (larger, 2.0, 2.0)], None, STANDARDS["web"].loudness, 4.0)

    assert mp4_shape(film) == (4.0, 240, 180)
    fps, pictures = frames(film)
    assert (fps, len(pictures)) == (24, 96)
    # The wide scene is scaled to the film's width and letterboxed above and below.
    assert near(color_at(film, 1.0, 120, 4), (0, 0, 0))
    assert near(color_at(film, 1.0, 6, 28), RED)
    assert near(color_at(film, 3.0, 4, 4), GREEN)


def test_joined_scenes_keep_their_sound_in_time_at_the_films_loudness(files):
    one = scene_video(files, "one.mp4", mock_clip(files, "red.mp4", RED, 2), 0.5, "One")
    two = scene_video(files, "two.mp4", mock_clip(files, "green.mp4", GREEN, 2), 1.0, "Two")
    target = STANDARDS["ebu_r128"].loudness
    film = join([(one, 0.0, 2.0), (two, 2.0, 2.0)], None, target, 4.0)

    sound = audio_of(film)
    # Each scene's tone starts where it does in its scene, moved by where the scene starts, and nothing else sounds.
    loud = np.flatnonzero(np.abs(sound[0]) > 0.01) / SAMPLE_RATE
    assert loud[0] == pytest.approx(0.5, abs=0.03)
    assert loud[loud > 1.5][0] == pytest.approx(3.0, abs=0.03)
    assert level(sound, 1.1, 2.9) < 0.001
    # The whole film is brought to the project's loudness again, here broadcast's rather than the scenes' web one.
    measured = measure(sound, SAMPLE_RATE)
    assert measured.lufs == pytest.approx(target.lufs, abs=0.5)
    assert measured.true_peak_db <= target.true_peak_db


def test_joined_scenes_carry_their_captions_moved_by_where_they_start(files):
    one = scene_video(files, "one.mp4", mock_clip(files, "red.mp4", RED, 2), 0.5, "One")
    two = scene_video(files, "two.mp4", mock_clip(files, "green.mp4", GREEN, 2), 1.0, "Two")
    captions = joined([Part(0, 2, "scene-1", [Cue(0.5, 1, "One")]), Part(2, 2, "scene-2", [Cue(1, 1.5, "Two")])])
    film = join([(one, 0.0, 2.0), (two, 2.0, 2.0)], captions, STANDARDS["web"].loudness, 4.0)

    assert text_track(film) == [(0.5, 1, "One"), (3, 3.5, "Two")]


# The step

# Kit voices last 3 s, so each shot's clip is 4 s: the narrated shot_01 runs 0-4 s and the dialogue in shot_02 4-8 s.
SCENE = script_dict(
    shots=[
        shot("Rain hits the square", location="town", line="Nobody expected him back.",
             sounds=[{"description": "Thunder", "start_seconds": 0.5, "duration_seconds": 2.0}]),
        shot("The hero looks up", characters=["hero"], location="town", line="I'm home.", speaker="hero",
             line_kind="dialogue"),
    ],
    ambience="Heavy rain",
    music_needed=True,
)


def made_scene(pipeline, project_id, kit, script=SCENE):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene, marked=True)
    return scene


def assembly_inputs(pipeline, project_id, scene):
    take = pipeline.slot(project_id, scene, "assembly").selected_take()
    return [made_from.output for made_from in take.inputs]


def test_the_scene_is_assembled_last_without_a_model(pipeline, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SCENE)
    scene = pipeline.new_scene(project_id)
    for step in ("script", "reference_image", "voice", "keyframe", "video", "lipsync", "sound_effect", "ambience",
                 "music", "subtitles"):
        if step == "lipsync":
            mark_speakers(pipeline, project_id, scene)
        pipeline.run(project_id, scene, step)
    calls_before = len(kit.calls)
    pipeline.run(project_id, scene, "assembly")

    assert len(kit.calls) == calls_before
    assert states(pipeline, project_id, scene, "assembly") == {("assembly", None): "done"}
    take = pipeline.slot(project_id, scene, "assembly").selected_take()
    assert take.duration_seconds == 8
    assert mp4_shape(pipeline.read_take(project_id, scene, "assembly")) == (8.0, 160, 90)


def test_shots_show_their_lip_synced_clip_or_their_video(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)

    assert assembly_inputs(pipeline, project_id, scene) == [
        "video/shot_01",
        "voice/shot_01",
        "sound_effect/shot_01/sfx_01",
        "lipsync/shot_02",
        "voice/shot_02",
        "ambience",
        "music",
        "subtitles",
    ]
    data = pipeline.read_take(project_id, scene, "assembly")
    assert near(color_at(data, 1, 4, 4), KIT_VIDEO_COLOR)
    assert near(color_at(data, 5, 4, 4), KIT_LIPSYNC_COLOR)


def test_a_shot_with_lip_sync_turned_off_shows_its_video(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    speaker = pipeline.slot(project_id, scene, "lipsync", shot="shot_02").settings["speaker"]

    pipeline.set_settings(project_id, scene, "lipsync", {"speaker": speaker, "needed": False}, shot="shot_02")

    assert states(pipeline, project_id, scene, "assembly") == {("assembly", None): "stale"}
    produce(pipeline, project_id, scene)
    assert "lipsync/shot_02" not in assembly_inputs(pipeline, project_id, scene)
    data = pipeline.read_take(project_id, scene, "assembly")
    assert near(color_at(data, 5, 4, 4), KIT_VIDEO_COLOR)


def test_unneeded_ambience_and_music_are_left_out(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit, script_dict(shots=[shot("A silent shot")]))
    assert assembly_inputs(pipeline, project_id, scene) == ["video/shot_01"]


def test_the_scene_waits_for_every_shot(pipeline, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SCENE)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    [status] = [s for s in pipeline.status(project_id, scene) if s.step == "assembly"]
    assert (status.state, status.ready) == ("pending", False)
    with pytest.raises(StepNotReadyError):
        pipeline.run(project_id, scene, "assembly")


def test_a_new_take_of_a_shot_makes_the_scene_stale(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    kit.handlers[ModelType.VIDEO] = lambda request: mp4(160, 90, RED, panning(160, 90, request.duration_seconds))
    pipeline.redo(project_id, scene, "video", shot="shot_01")
    assert states(pipeline, project_id, scene, "assembly") == {("assembly", None): "stale"}


def test_choosing_an_earlier_take_makes_the_scene_stale(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    pipeline.upload(project_id, scene, "music", kit_mp3("Other music", 8.0))
    pipeline.run(project_id, scene, "assembly")

    pipeline.select_take(project_id, scene, "music", 1)
    assert states(pipeline, project_id, scene, "assembly") == {("assembly", None): "stale"}


def test_moving_an_effect_makes_the_scene_stale(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    script = pipeline.script(project_id, scene)
    data = script.model_dump()
    data["shots"][0]["sounds"][0]["start_seconds"] = 1.5
    pipeline.edit_script(project_id, scene, Script.model_validate(data))

    # The effect itself is the same take; only its place in the scene moved.
    assert states(pipeline, project_id, scene, "sound_effect") == {("sound_effect", "sfx_01"): "done"}
    assert states(pipeline, project_id, scene, "assembly") == {("assembly", None): "stale"}


def test_the_scene_carries_its_captions(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    track = text_track(pipeline.read_take(project_id, scene, "assembly"))
    assert track is not None
    assert (4, 7, "HERO: I'm home.") in track


def test_edited_captions_make_the_scene_stale(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    captions = pipeline.read_take(project_id, scene, "subtitles").replace(b"I'm home.", b"Home at last.")
    pipeline.upload(project_id, scene, "subtitles", captions)
    assert states(pipeline, project_id, scene, "assembly") == {("assembly", None): "stale"}

    pipeline.run(project_id, scene, "assembly")
    assert (4, 7, "HERO: Home at last.") in (text_track(pipeline.read_take(project_id, scene, "assembly")) or [])


def test_captions_that_cant_be_read_fail_the_scene(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    captions = pipeline.read_take(project_id, scene, "subtitles").replace(b"I'm home.", b"Home at last.")
    pipeline.upload(project_id, scene, "subtitles", captions)
    # As captions uploaded before uploads were checked can be.
    pipeline.take_path(project_id, scene, "subtitles").write_bytes(b"1\n00:00:01,000 --> 00:00:02,000\nAn SRT file\n")
    with pytest.raises(StepFailedError, match="don't start with WEBVTT"):
        pipeline.run(project_id, scene, "assembly")


def test_a_new_loudness_makes_only_the_scene_stale(pipeline, project_id, kit):
    # The kit's sound is silent, so the levels themselves are tested on assemble above.
    scene = made_scene(pipeline, project_id, kit)
    calls_before = len(kit.calls)

    pipeline.update_project(project_id, loudness="ebu_r128")
    assert {state for (step, _), state in states(pipeline, project_id, scene).items() if step != "assembly"} <= {
        "done", "skipped"
    }
    assert states(pipeline, project_id, scene, "assembly") == {("assembly", None): "stale"}
    pipeline.run(project_id, scene, "assembly")
    assert len(kit.calls) == calls_before


def test_a_dissolve_overlaps_the_shots(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    calls_before = len(kit.calls)
    # shot_01's line ends at 3 s, so a 1 s dissolve into shot_02 just fits.
    pipeline.set_cut(project_id, scene, "shot_02", Cut(kind="dissolve", seconds=1))

    stale = {step for (step, _), state in states(pipeline, project_id, scene).items() if state == "stale"}
    assert stale == {"subtitles", "assembly"}
    produce(pipeline, project_id, scene)
    assert len(kit.calls) == calls_before
    assert pipeline.slot(project_id, scene, "assembly").selected_take().duration_seconds == 7
    assert mp4_shape(pipeline.read_take(project_id, scene, "assembly")) == (7.0, 160, 90)
    assert "shot_02\n00:00:03.000 --> 00:00:06.000" in pipeline.read_take(project_id, scene, "subtitles").decode()
    assert pipeline.scene_length(project_id, scene).seconds == 7


def test_a_dissolve_cant_run_over_a_line(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    pipeline.set_cut(project_id, scene, "shot_02", Cut(kind="dissolve", seconds=1.5))

    [status] = [s for s in pipeline.status(project_id, scene) if s.step == "assembly"]
    assert status.state == "stale"
    assert status.message == (
        "The dissolve into Shot 2 would start before Shot 1's line ends; shorten the dissolve to 1.0s or less, "
        "or the line"
    )


def test_black_before_the_scene_moves_everything_later(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    pipeline.set_edges(project_id, scene, Edge(fade_seconds=0.5, black_seconds=1), Edge(black_seconds=2))
    produce(pipeline, project_id, scene)
    assert pipeline.scene_length(project_id, scene).seconds == 11
    data = pipeline.read_take(project_id, scene, "assembly")
    assert mp4_shape(data) == (11.0, 160, 90)
    assert near(color_at(data, 0.5, 4, 4), (0, 0, 0))
    assert near(color_at(data, 10, 4, 4), (0, 0, 0))
    captions = pipeline.read_take(project_id, scene, "subtitles").decode()
    assert "shot_01\n00:00:01.000 --> 00:00:04.000" in captions
    assert "music\n00:00:01.000 --> 00:00:04.000" in captions


def test_a_scene_ends_on_a_fade_to_black(pipeline, project_id, kit):
    data = pipeline.read_take(project_id, made_scene(pipeline, project_id, kit), "assembly")
    assert near(color_at(data, 7.98, 4, 4), (0, 0, 0))
    assert near(color_at(data, 7.5, 4, 4), tuple(c // 2 for c in KIT_LIPSYNC_COLOR), tolerance=30)


def test_the_scene_cant_be_uploaded(pipeline, project_id, kit):
    scene = made_scene(pipeline, project_id, kit)
    with pytest.raises(ValueError):
        pipeline.upload(project_id, scene, "assembly", b"an edit made elsewhere")
