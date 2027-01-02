"""The audio helpers of the local music and sound models, which need the "local" extra (soundfile, soxr)."""

import io

import pytest

np = pytest.importorskip("numpy")
soundfile = pytest.importorskip("soundfile")
pytest.importorskip("soxr")

from server.clients.local_client.ace_step_music import read_samples  # noqa: E402
from server.clients.local_client.local_audio import make_loop, to_mp3  # noqa: E402
from server.production.audio import read_audio  # noqa: E402


def wav(samples, rate):
    output = io.BytesIO()
    soundfile.write(output, samples, rate, format="WAV")
    return output.getvalue()


def test_reads_a_mono_track_as_stereo_at_the_rate_asked_for():
    second = np.sin(np.linspace(0, 2 * np.pi * 440, 44100, dtype=np.float32)) * 0.5

    samples = read_samples(wav(second, 44100), 48000)

    assert samples.dtype == np.float32
    assert samples.shape == (2, 48000)
    assert np.array_equal(samples[0], samples[1])
    assert np.abs(samples).max() == pytest.approx(0.5, abs=0.01)


def test_keeps_only_the_first_two_channels():
    assert read_samples(wav(np.zeros((480, 4), dtype=np.float32), 48000), 48000).shape == (2, 480)


def test_refuses_what_it_cant_read():
    with pytest.raises(ValueError, match="can't be read"):
        read_samples(b"not audio", 48000)


def test_saves_mp3():
    tone = np.sin(np.linspace(0, 2 * np.pi * 440, 48000, dtype=np.float32))[None, :].repeat(2, axis=0) * 0.5

    extension, seconds = read_audio(to_mp3(tone, 48000))

    assert extension == ".mp3"
    assert seconds == pytest.approx(1.0, abs=0.06)


def test_clips_samples_to_full_scale_before_encoding(monkeypatch):
    written = []
    monkeypatch.setattr(soundfile, "write", lambda file, samples, rate, format: written.append((samples, rate, format)))

    to_mp3(np.array([[3.0, -3.0, 0.5]] * 2, dtype=np.float32), 44100)

    [(samples, rate, file_format)] = written
    assert (samples.shape, rate, file_format) == ((3, 2), 44100, "MP3")
    assert samples[:, 0].tolist() == [1.0, -1.0, 0.5]


def test_a_loop_fades_its_end_into_its_start():
    rate = 10
    # 0..9 then 100..109: the last second fades into the first, and is cut off.
    samples = np.concatenate([np.arange(10), np.arange(10, 20), np.arange(100, 110)]).astype(np.float32)[None, :]

    looped = make_loop(samples, rate, crossfade_seconds=1.0)

    assert looped.shape == (1, 20)
    # It starts as the old end, so playing it again after its last sample (19) carries on from there,
    assert looped[0, 0] == pytest.approx(100.0)
    # and ends the crossfade as the old start, so the loop runs into the old middle.
    assert looped[0, 9] == pytest.approx(9.0)
    assert np.array_equal(looped[0, 10:], np.arange(10, 20))


def test_a_clip_too_short_to_crossfade_is_left_as_it_is():
    samples = np.ones((2, 1), dtype=np.float32)
    assert make_loop(samples, 48000, crossfade_seconds=1.0) is samples
