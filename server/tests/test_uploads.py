"""Uploading a take made elsewhere: the file is read as what it is, whatever its name says, and kept in its own format,
converted, or refused with what's wrong with it. The files are made here, by PyAV and OpenCV."""

import io
import json
import math
import struct
from fractions import Fraction
from typing import cast

import av
import cv2
import numpy as np
import pytest
from av.audio.stream import AudioStream
from av.error import FFmpegError
from av.video.stream import VideoStream
from conftest import kit_mp3, kit_png, make_references, produce, script_dict, shot, states, wav
from mutagen.id3 import APIC, ID3
from mutagen.mp4 import MP4, MP4Cover
from sqlalchemy import update
from test_assembly import color_at, damaged_m4a, encoded, near
from test_errors import problems

from server.clients.media_files import MAX_SIDE, open_media
from server.clients.mock_client.mock_mp4 import mp4, panning
from server.constants.ai_platforms import ModelType
from server.db.tables import TakeRow
from server.production import audio, uploads
from server.production.audio import DecodedSound
from server.production.pipeline import STEPS_BY_NAME
from server.production.uploads import ACCEPTED, read_sound, read_upload

RED, GREEN, BLUE, GREY = (200, 40, 40), (40, 200, 40), (40, 40, 200), (128, 128, 128)
WIDTH, HEIGHT = 160, 96


def corners(width: int = 64, height: int = 32) -> np.ndarray:
    """An RGB picture of four colours: red and green over blue and grey."""
    picture = np.zeros((height, width, 3), np.uint8)
    picture[: height // 2, : width // 2], picture[: height // 2, width // 2 :] = RED, GREEN
    picture[height // 2 :, : width // 2], picture[height // 2 :, width // 2 :] = BLUE, GREY
    return picture


def picture_file(extension: str, pixels: np.ndarray) -> bytes:
    """The picture (RGB or RGBA) as a file of the format: a PNG, a JPEG or a lossless WebP."""
    order = cv2.COLOR_RGBA2BGRA if pixels.shape[2] == 4 else cv2.COLOR_RGB2BGR
    options = {".jpg": [cv2.IMWRITE_JPEG_QUALITY, 95], ".webp": [cv2.IMWRITE_WEBP_QUALITY, 101]}
    return cv2.imencode(extension, cv2.cvtColor(pixels, order), options.get(extension, []))[1].tobytes()


def sideways_jpeg() -> bytes:
    """The corners as a phone stores a picture taken upright: on its side, with an EXIF orientation (6) that says to
    turn it clockwise to show it."""
    jpeg = picture_file(".jpg", corners())
    # A big-endian TIFF with one entry: tag 0x0112 (the orientation), one 16-bit number, 6.
    exif = b"Exif\0\0MM\0*" + struct.pack(">IHHHIHHI", 8, 1, 0x0112, 3, 1, 6, 0, 0)
    return jpeg[:2] + b"\xff\xe1" + struct.pack(">H", len(exif) + 2) + exif + jpeg[2:]


def pixels_of(png: bytes) -> np.ndarray:
    """The PNG's pixels, as RGBA."""
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    with av.open(io.BytesIO(png), "r") as source:
        return next(source.decode(video=0)).to_ndarray(format="rgba")


def corner_colors(png: bytes) -> list[tuple[int, ...]]:
    """The colours near the PNG's corners: top left, top right, bottom left, bottom right."""
    pixels = pixels_of(png)
    height, width = pixels.shape[:2]
    return [tuple(int(value) for value in pixels[y, x, :3]) for y in (3, height - 4) for x in (3, width - 4)]


def media_file(container: str, *, video: str | None = None, sound: str | None = None, color=GREEN, seconds=4) -> bytes:
    """A file of the FFmpeg container, with a picture of one colour and silence, each in its codec (None for none)."""
    output = io.BytesIO()
    with av.open(output, "w", format=container) as target:
        picture = noise = None
        if video:
            picture = cast(VideoStream, target.add_stream(video, rate=8))
            picture.width, picture.height, picture.pix_fmt = WIDTH, HEIGHT, "yuv420p"
        if sound:
            noise = cast(AudioStream, target.add_stream(sound, rate=48_000, layout="stereo"))
        if picture:
            for index in range(8 * seconds):
                frame = av.VideoFrame.from_ndarray(np.full((HEIGHT, WIDTH, 3), color, np.uint8), format="rgb24")
                frame.pts, frame.time_base = index, Fraction(1, 8)
                target.mux(picture.encode(frame))
            target.mux(picture.encode())
        if noise:
            silence = av.AudioFrame.from_ndarray(np.zeros((1, 2 * 48_000 * seconds), np.int16), "s16", "stereo")
            silence.sample_rate, silence.pts = 48_000, 0
            resampler = av.AudioResampler(noise.format, noise.layout, noise.rate, noise.frame_size or None)
            for frame in [*resampler.resample(silence), *resampler.resample(None)]:
                target.mux(noise.encode(frame))
            target.mux(noise.encode())
    return output.getvalue()


def plain_mp4() -> bytes:
    return mp4(WIDTH, HEIGHT, RED, panning(WIDTH, HEIGHT, 4))


def turned_mp4(*matrix: int) -> bytes:
    """A video whose track says how to turn it when it's shown, by the first five numbers of its matrix (a, b, u, c, d;
    1 for a whole)."""
    data = plain_mp4()
    start = data.index(struct.pack(">5I", 0x10000, 0, 0, 0, 0x10000), data.index(b"tkhd"))
    return data[:start] + struct.pack(">5i", *(number * 0x10000 for number in matrix)) + data[start + 20 :]


@pytest.fixture
def scene(pipeline, project_id, kit):
    """A scene of one shot with a narrated line, its script written and its reference images made."""
    script = script_dict([shot("The town at dawn", location="town", line="Nobody expected him back.")])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    make_references(pipeline, project_id, scene)
    return scene


def test_every_step_that_takes_an_upload_says_what_it_can_be():
    kinds = {step.EXTENSION for step in STEPS_BY_NAME.values() if step.UPLOADABLE}
    assert kinds == set(ACCEPTED)
    with pytest.raises(ValueError, match="can't be uploaded"):
        read_upload(".json", b"{}")


def test_a_file_can_only_be_so_large(monkeypatch):
    data = kit_png("hero")
    monkeypatch.setattr(uploads, "MAX_UPLOAD_BYTES", 1024 * 1024)
    assert read_upload(".png", data).data == data
    with pytest.raises(ValueError, match="A file can be at most 1 MB"):
        read_upload(".png", data + bytes(1024 * 1024))


# Images


def test_a_png_is_kept_as_it_is():
    upload = read_upload(".png", kit_png("hero"))
    assert (upload.data, upload.extension, upload.seconds) == (kit_png("hero"), ".png", None)


@pytest.mark.parametrize("extension", [".jpg", ".webp"])
def test_other_images_become_pngs(extension):
    upload = read_upload(".png", picture_file(extension, corners()))
    assert upload.extension == ".png"
    assert pixels_of(upload.data).shape == (32, 64, 4)
    assert all(map(near, corner_colors(upload.data), [RED, GREEN, BLUE, GREY]))


def test_a_converted_image_keeps_its_transparency():
    pixels = np.dstack([corners(), np.full((32, 64), 255, np.uint8)])
    pixels[:, 32:, 3] = 0
    converted = pixels_of(read_upload(".png", picture_file(".webp", pixels)).data)
    assert (converted[0, 0, 3], converted[0, 63, 3]) == (255, 0)


def test_a_photo_stored_on_its_side_is_turned_upright():
    upload = read_upload(".png", sideways_jpeg())
    assert pixels_of(upload.data).shape == (64, 32, 4)
    # Turned clockwise: what was stored at the left is at the top.
    assert all(map(near, corner_colors(upload.data), [BLUE, RED, GREY, GREEN]))


@pytest.mark.parametrize(("data", "message"), [
    (b"not a picture", "A picture has to be a PNG, JPEG or WebP image"),
    (b'<svg xmlns="http://www.w3.org/2000/svg"/>', "A picture has to be a PNG, JPEG or WebP image"),
    (kit_png("half")[:60], "The picture can't be read as an image"),
    (picture_file(".png", np.zeros((1, 8193, 3), np.uint8)), "A picture can be at most 8192 pixels wide and tall"),
], ids=["text", "svg", "half-a-png", "too-wide"])
def test_what_isnt_a_picture_is_refused_and_leaves_nothing_behind(pipeline, project_id, store, scene, data, message):
    before = sorted(store.media.keys())
    with pytest.raises(ValueError, match=message):
        pipeline.upload(project_id, scene, "keyframe", data, shot="shot_01")
    with pytest.raises(ValueError, match=message):
        pipeline.upload_asset(project_id, "location", "town", data)

    assert pipeline.slot(project_id, scene, "keyframe", shot="shot_01").takes == []
    assert len(pipeline.asset_slot(project_id, "location", "town").takes) == 1
    assert sorted(store.media.keys()) == before


def test_the_same_photo_again_leaves_what_was_made_from_it_done(pipeline, project_id, scene):
    photo = picture_file(".jpg", corners())
    pipeline.upload_asset(project_id, "location", "town", photo)
    pipeline.run(project_id, scene, "keyframe")

    pipeline.upload_asset(project_id, "location", "town", photo)

    assert len(pipeline.asset_slot(project_id, "location", "town").takes) == 3
    assert states(pipeline, project_id, scene, "keyframe") == {("keyframe", "shot_01"): "done"}


# Sound


@pytest.mark.parametrize(("data", "extension", "media_type"), [
    (kit_mp3("line", 2.0), ".mp3", "audio/mpeg"),
    (wav(2.0), ".wav", "audio/wav"),
    (media_file("flac", sound="flac", seconds=2), ".flac", "audio/flac"),
    (media_file("ipod", sound="aac", seconds=2), ".m4a", "audio/mp4"),
], ids=["mp3", "wav", "flac", "m4a"])
def test_sound_keeps_its_format(client, pipeline, project_id, scene, data, extension, media_type):
    voice = f"/projects/{project_id}/scenes/{scene}/slots/voice"
    # Whatever its name says.
    uploaded = client.post(voice + "/takes", params={"shot": "shot_01"}, files={"file": ("line.mp3", data)})
    assert uploaded.status_code == 201
    assert uploaded.json()["takes"][-1]["duration_seconds"] == pytest.approx(2.0, abs=0.1)
    assert pipeline.take_path(project_id, scene, "voice", shot="shot_01").suffix == extension

    served = client.get(voice + "/file", params={"shot": "shot_01", "download": True})
    assert (served.content, served.headers["content-type"]) == (data, media_type)
    assert served.headers["content-disposition"].endswith(f'voice{extension}"')


def test_uploaded_music_says_how_long_it_is(pipeline, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(music_needed=True))
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    pipeline.upload(project_id, scene, "music", wav(6.0))

    assert pipeline.slot(project_id, scene, "music").takes[-1].duration_seconds == 6.0


def test_a_scene_is_made_with_an_uploaded_wav_voice(pipeline, project_id, kit):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.upload(project_id, scene, "voice", wav(2.0), shot="shot_02")

    produce(pipeline, project_id, scene, marked=True)

    [request] = kit.calls_of(ModelType.LIPSYNC)
    assert request.audio == wav(2.0)
    assert states(pipeline, project_id, scene, "lipsync")[("lipsync", "shot_02")] == "done"
    assert states(pipeline, project_id, scene, "assembly") == {("assembly", None): "done"}


def test_a_given_length_doesnt_excuse_a_file_that_isnt_sound(pipeline, project_id, scene):
    with pytest.raises(ValueError, match="isn't MP3, WAV, M4A, Ogg or FLAC audio"):
        pipeline.upload(project_id, scene, "voice", b"my recording", shot="shot_01", duration_seconds=2.0)
    assert pipeline.slot(project_id, scene, "voice", shot="shot_01").takes == []


def test_a_given_length_has_to_be_one_a_sound_can_have(client, store, project_id, scene):
    voice, line = f"/projects/{project_id}/scenes/{scene}/slots/voice", {"shot": "shot_01"}
    before = sorted(store.media.keys())

    def upload(**form):
        return client.post(voice + "/takes", params=line, files={"file": ("line.wav", wav(2.0))}, data=form)

    # What the form says is the take's length whatever the file holds, so it's a length a sound is kept with: a
    # number there is, of a millisecond at least, and no longer than a file can be.
    for problem, lengths in (
        ("finite_number", ("nan", "inf", "-inf", "1e400")),
        ("greater_than_equal", ("-1", "0", "0.0009")),
        ("less_than_equal", ("3600.001",)),
    ):
        for length in lengths:
            refused = upload(duration_seconds=length)
            assert (refused.status_code, problems(refused)) == (422, [(problem, ["body", "duration_seconds"])]), length
            assert client.get(voice, params=line).json()["takes"] == []
            assert sorted(store.media.keys()) == before

    for length in (0.001, 3600):
        uploaded = upload(duration_seconds=str(length))
        assert (uploaded.status_code, uploaded.json()["takes"][-1]["duration_seconds"]) == (201, length)
    # Left out, or left empty, the length is the file's.
    for form in ({}, {"duration_seconds": ""}):
        uploaded = upload(**form)
        assert (uploaded.status_code, uploaded.json()["takes"][-1]["duration_seconds"]) == (201, 2.0)


def test_a_take_saved_with_a_length_that_isnt_one_still_loads(client, pipeline, db_sessions, project_id, scene):
    voice, line = f"/projects/{project_id}/scenes/{scene}/slots/voice", {"shot": "shot_01"}
    uploaded = client.post(voice + "/takes", params=line, files={"file": ("line.wav", wav(2.0))})
    assert uploaded.status_code == 201

    # As a take uploaded before its length was held to one can be: the column takes any number.
    for length in (float("nan"), float("inf"), float("-inf"), -1.0, 0.0):
        with db_sessions.begin() as session:
            session.execute(update(TakeRow).where(TakeRow.source == "uploaded").values(duration_seconds=length))

        [take] = pipeline.slot(project_id, scene, "voice", shot="shot_01").takes
        assert repr(take.duration_seconds) == repr(length)
        # JSON has no such number, so the API answers the ones that aren't finite as no length.
        slot = client.get(voice, params=line)
        assert slot.status_code == 200
        assert slot.json()["takes"][0]["duration_seconds"] == (length if math.isfinite(length) else None)
        whole = client.get(f"/projects/{project_id}/scenes/{scene}")
        assert whole.status_code == 200
        assert whole.json()["slots"]["voice/shot_01"]["takes"] == slot.json()["takes"]


@pytest.mark.parametrize(("good", "message"), [
    (0.25, "The file is damaged: much of its sound can't be read. Export it again, and upload that"),
    (0, "The file can't be read as sound"),
], ids=["most", "all"])
def test_damaged_sound_is_refused_whatever_its_for(pipeline, project_id, store, kit, scene, good, message):
    data = damaged_m4a(2, good)
    pipeline.add_track(project_id, "Jingle", wav(1.0))
    before = sorted(store.media.keys())

    for send in [
        lambda: pipeline.upload(project_id, scene, "voice", data, shot="shot_01"),
        lambda: pipeline.add_track(project_id, "Theme", data),
        lambda: pipeline.replace_track_file(project_id, "jingle", data),
        lambda: pipeline.clone_voice(project_id, None, data, consent_by="alice"),
    ]:
        with pytest.raises(ValueError) as refused:
            send()
        assert str(refused.value) == message

    assert sorted(store.media.keys()) == before
    assert pipeline.slot(project_id, scene, "voice", shot="shot_01").takes == []
    assert [track.id for track in pipeline.load_project(project_id).tracks] == ["jingle"]
    assert pipeline.track_path(project_id, "jingle").read_bytes() == wav(1.0)
    assert kit.clones == []


def test_the_api_says_why_a_track_is_refused(client, project_id):
    refused = client.post(f"/projects/{project_id}/tracks", data={"name": "Jingle"},
                          files={"file": ("jingle.m4a", damaged_m4a(2, good=0.25))})
    assert (refused.status_code, refused.json()) == (400, {
        "detail": "The file is damaged: much of its sound can't be read. Export it again, and upload that",
    })


MP3 = encoded("mp3", "libmp3lame", 2)
FLAC = encoded("flac", "flac", 2)
WAV = wav(2.0)


def with_cover(mp3: bytes) -> bytes:
    song = io.BytesIO(mp3)
    tags = ID3()
    tags.add(APIC(mime="image/png", type=3, data=kit_png("cover")))
    tags.save(song)
    return song.getvalue()


def with_frame_count(mp3: bytes, count: int) -> bytes:
    """The MP3 with another number of frames in the header its encoder wrote."""
    at = mp3.index(b"Info") + 8
    return mp3[:at] + struct.pack(">I", count) + mp3[at + 4 :]


@pytest.mark.parametrize(("data", "extension"), [
    (MP3, ".mp3"),
    (MP3 + bytes(500), ".mp3"),
    (MP3 + b"\r\n" * 100, ".mp3"),
    (MP3 + b"LYRICSBEGININD00002000000LYRICS200", ".mp3"),
    (with_cover(MP3), ".mp3"),
    (with_frame_count(MP3, 100_000), ".mp3"),
    (encoded("mp3", "libmp3lame", 2, write_xing="0"), ".mp3"),
    (MP3[:-50], ".mp3"),
    (FLAC[:-20], ".flac"),
    # Written as a stream, whose length wasn't known yet: the lower 36 bits of these 8 bytes count its samples.
    (FLAC[:21] + bytes([FLAC[21] & 0xF0]) + bytes(4) + FLAC[26:], ".flac"),
    (encoded("ipod", "aac", 2, movflags="frag_keyframe+empty_moov+default_base_moof", frag_duration="500000"), ".m4a"),
    (WAV[:4] + b"\xff" * 4 + WAV[8:40] + b"\xff" * 4 + WAV[44:], ".wav"),
], ids=["whole", "zeros-behind", "newlines-behind", "lyrics-behind", "cover", "wrong-frame-count", "no-frame-count",
        "last-frame-cut", "flac-cut-short", "flac-stream", "m4a-stream", "wav-stream"])
def test_sound_that_plays_is_taken_with_the_length_it_plays_for(data, extension):
    upload = read_upload(".mp3", data)
    assert (upload.data, upload.extension) == (data, extension)
    assert upload.seconds == pytest.approx(2.0, abs=0.15)


def test_sound_can_only_be_so_long(monkeypatch):
    monkeypatch.setattr(uploads, "MAX_SOUND_SECONDS", 60)
    with pytest.raises(ValueError, match="A file can hold at most 1 minutes of sound"):
        read_sound(wav(61))
    # It goes by what's there, not by a header that says hours.
    hours = wav(60)[:4] + b"\xff" * 4 + wav(60)[8:40] + b"\xff" * 4 + wav(60)[44:]
    assert read_sound(hours) == (".wav", 60)


def without_decoder_setup(m4a: bytes) -> bytes:
    """The M4A with what sets its AAC decoder up (tag 5 of its esds) zeroed, so the decoder can't be opened."""
    tag = m4a.index(b"\x05\x80\x80\x80", m4a.index(b"esds"))
    start = tag + 5
    return m4a[:start] + bytes(m4a[tag + 4]) + m4a[start + m4a[tag + 4]:]


def test_sound_whose_decoder_cant_be_opened_is_refused_in_mythras_words():
    # PyAV says so with another kind of error from the second packet on.
    with pytest.raises(ValueError) as refused:
        read_sound(without_decoder_setup(encoded("ipod", "aac", 1)))
    assert str(refused.value) == "The file can't be read as sound"


def test_a_file_in_too_many_pieces_isnt_read_to_its_end(monkeypatch):
    monkeypatch.setattr(audio, "_MOST_PACKETS", 10)
    # None of them can be decoded, so they add nothing to its length.
    data = damaged_m4a(2, good=0)
    with open_media(data) as source:
        sound = DecodedSound(source, source.streams.audio[0])
        with pytest.raises(ValueError, match="too many pieces to read"):
            list(sound)
    assert sound.packets == 11
    with pytest.raises(ValueError, match="too many pieces to read"):
        read_sound(data)


def test_a_file_that_names_its_bytes_over_and_over_isnt_read_to_its_end(monkeypatch):
    read_sound(MP3)
    # As if its pieces added up to more than a file may hold.
    monkeypatch.setattr(audio, "_MOST_TIMES_ITS_SIZE", 0.5)
    with pytest.raises(ValueError, match="too many pieces to read"):
        read_sound(MP3)


def test_sound_is_decoded_as_its_gone_over():
    with open_media(MP3) as source:
        sound = DecodedSound(source, source.streams.audio[0])
        next(iter(sound))
        assert (sound.packets, sound.lost) == (1, 0)
        assert 0 < sound.seconds < 0.1


def test_a_short_effect_can_lose_a_frame():
    # Of its three frames, the last is cut short.
    assert read_sound(encoded("flac", "flac", 0.2)[:-20]) == (".flac", 0.192)


def test_a_scene_is_made_with_a_voice_with_something_behind_it(pipeline, project_id, kit):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.upload(project_id, scene, "voice", MP3 + bytes(500), shot="shot_02")

    produce(pipeline, project_id, scene, marked=True)

    assert states(pipeline, project_id, scene, "assembly") == {("assembly", None): "done"}


# Video


def test_videos_keep_their_bytes_and_format(client, pipeline, project_id, scene):
    pipeline.run(project_id, scene, "keyframe")
    video = f"/projects/{project_id}/scenes/{scene}/slots/video"
    for data, extension, media_type in [
        (plain_mp4(), ".mp4", "video/mp4"),
        (media_file("mov", video="libx264", sound="pcm_s16le"), ".mov", "video/mp4"),
        (media_file("webm", video="libvpx", sound="libopus"), ".webm", "video/webm"),
        (media_file("matroska", video="libx264", sound="flac"), ".mkv", "video/x-matroska"),
    ]:
        # Whatever its name says.
        uploaded = client.post(video + "/takes", params={"shot": "shot_01"}, files={"file": ("cut.mp4", data)})
        assert uploaded.status_code == 201, extension
        assert pipeline.take_path(project_id, scene, "video", shot="shot_01").suffix == extension
        served = client.get(video + "/file", params={"shot": "shot_01"})
        assert (served.content, served.headers["content-type"]) == (data, media_type)
        assert pipeline.scene_length(project_id, scene).shots["shot_01"] == 4


@pytest.mark.parametrize(("container", "codec", "extension"), [
    ("mp4", "libx265", ".mp4"), ("mov", "libx265", ".mov"), ("webm", "libvpx-vp9", ".webm"),
])
def test_a_video_can_have_any_codec_assembly_reads(container, codec, extension):
    data = media_file(container, video=codec, seconds=1)
    assert read_upload(".mp4", data) == uploads.Upload(data, extension)


def test_a_scene_is_made_with_an_uploaded_webm(pipeline, project_id, scene):
    pipeline.run(project_id, scene, "keyframe")
    pipeline.upload(project_id, scene, "video", media_file("webm", video="libvpx", color=GREEN), shot="shot_01")

    produce(pipeline, project_id, scene)

    assert pipeline.slot(project_id, scene, "video", shot="shot_01").selected == 1
    assert states(pipeline, project_id, scene, "assembly") == {("assembly", None): "done"}
    # Before the scene's fade out to black, in its last second.
    assert near(color_at(pipeline.read_take(project_id, scene, "assembly"), 1.0, 80, 48), GREEN)


UNREADABLE = "isn't an MP4, MOV, WebM or MKV video that can be read. Export it as an MP4"
SIDEWAYS = "stored on its side or upside down"


@pytest.mark.parametrize(("data", "message"), [
    (b"not a video", UNREADABLE),
    (b"", UNREADABLE),
    (b"\x1a\x45\xdf\xa3 not a video either", UNREADABLE),
    # The start of a video, up to where its frames begin.
    (plain_mp4()[: plain_mp4().index(b"mdat") + 4], UNREADABLE),
    (kit_mp3("line", 2.0), UNREADABLE),
    (media_file("ipod", sound="aac", seconds=1), "sound but no picture"),
    (media_file("webm", sound="libopus", seconds=1), "sound but no picture"),
    (turned_mp4(0, 1, 0, -1, 0), SIDEWAYS),
    (turned_mp4(0, -1, 0, 1, 0), SIDEWAYS),
    (turned_mp4(-1, 0, 0, 0, -1), SIDEWAYS),
], ids=["text", "empty", "matroska-junk", "no-frames", "mp3", "m4a", "webm-sound", "clockwise", "counterclockwise",
        "upside-down"])
def test_videos_a_scene_cant_use_are_refused(data, message):
    with pytest.raises(ValueError, match=message):
        read_upload(".mp4", data)


def test_a_songs_cover_isnt_a_video():
    song = io.BytesIO(media_file("ipod", sound="aac", seconds=1))
    tags = MP4(song)
    tags["covr"] = [MP4Cover(kit_png("cover"), MP4Cover.FORMAT_PNG)]
    song.seek(0)
    tags.save(song)
    with pytest.raises(ValueError, match="sound but no picture"):
        read_upload(".mp4", song.getvalue())


def test_a_playlist_isnt_followed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "other.mp4").write_bytes(plain_mp4())
    playlist = b"ffconcat version 1.0\nfile 'other.mp4'\n"
    # Left to guess what the file is, FFmpeg plays the video it names.
    with av.open(io.BytesIO(playlist), "r") as source:
        assert next(source.decode(video=0)).width == WIDTH
    with pytest.raises(ValueError, match=UNREADABLE):
        read_upload(".mp4", playlist)


# Captions


def tagged(text: bytes) -> bytes:
    """An MP3 with text between its (empty) tag and its sound: read as an MP3 by its tag and the sound after it."""
    whole = kit_mp3("line", 1)
    return b"ID3\x04\0\0\0\0\0\0" + text + whole[whole.index(b"\xff\xfb") :]


@pytest.mark.parametrize("text", [
    b"v=0\r\no=- 0 0 IN IP4 127.0.0.1\r\ns=x\r\nc=IN IP4 127.0.0.1\r\nt=0 0\r\nm=audio 45678 RTP/AVP 0\r\n",
    b"ffconcat version 1.0\nfile 'other.wav'\n",
], ids=["network stream", "playlist"])
def test_sound_that_names_something_else_to_open_isnt_followed(text):
    data = tagged(text)
    # Left to guess, FFmpeg takes it for what the text says, and for the network stream, opens its address.
    with pytest.raises(FFmpegError):
        open_media(data)

    with pytest.raises(ValueError, match="can't be read as sound"):
        read_upload(".mp3", data)
    assert read_upload(".mp3", tagged(b"")).extension == ".mp3"


def test_a_track_that_names_something_else_to_open_isnt_followed(pipeline, project_id):
    with pytest.raises(ValueError, match="can't be read as sound"):
        pipeline.add_track(project_id, "Jingle", tagged(b"ffconcat version 1.0\nfile 'other.wav'\n"))
    assert pipeline.load_project(project_id).tracks == []


def test_a_playlist_kept_as_a_take_isnt_followed(tmp_path):
    (tmp_path / "other.wav").write_bytes(wav(1))
    (tmp_path / "take.mp3").write_bytes(b"ffconcat version 1.0\nfile 'other.wav'\n")
    with av.open(str(tmp_path / "take.mp3")) as followed:
        assert followed.format.name == "concat"

    with pytest.raises(FFmpegError):
        open_media(tmp_path / "take.mp3")


def test_a_photo_with_another_picture_behind_it_is_kept():
    jpeg = picture_file(".jpg", corners())
    assert corner_colors(read_upload(".png", jpeg * 2).data) == corner_colors(read_upload(".png", jpeg).data)


def test_a_picture_that_names_something_else_to_open_isnt_followed():
    # It starts as a JPEG does, and FFmpeg, left to guess, opens the address and waits for packets.
    with pytest.raises(ValueError, match="can't be read as an image"):
        read_upload(".png", b"\xff\xd8\xff\nv=0\nc=IN IP4 127.0.0.1\nm=video 45678 RTP/AVP 26\n")


def test_a_photo_stored_like_a_video_is_refused():
    data = plain_mp4()
    photo = data[:8] + b"avif" + data[12:]
    with pytest.raises(ValueError, match="The file is a photo"):
        read_upload(".mp4", photo)


def test_a_clip_that_doesnt_say_how_its_turned_is_kept():
    data = turned_mp4(0, 0, 0, 0, 0)
    assert read_upload(".mp4", data).data == data


def test_captions_can_only_be_so_large():
    with pytest.raises(ValueError, match="at most 2 MB"):
        read_upload(".vtt", b"WEBVTT\n\n" + b"NOTE x\n\n" * 300_000)


def test_captions_can_have_lines_in_their_header():
    head = b"WEBVTT\nKind: captions\nLanguage: en\n"
    cue = b"00:00.000 --> 00:01.000\nHi\n"
    assert read_upload(".vtt", head + b"\n" + cue).extension == ".vtt"
    with pytest.raises(ValueError, match="after an empty line"):
        read_upload(".vtt", head + cue)


def test_a_small_file_with_a_huge_picture_isnt_decoded():
    pixels = cv2.imencode(".png", np.zeros((MAX_SIDE + 8, MAX_SIDE + 8), np.uint8), [cv2.IMWRITE_PNG_BILEVEL, 1])[1]
    data = pixels.tobytes()
    assert len(data) < 100_000

    with open_media(data) as source:
        # Not even while it was opened.
        assert source.streams.video[0].width == 0
        with pytest.raises(FFmpegError):
            next(source.decode(video=0))
    with pytest.raises(ValueError, match="can't be read as an image of up to 8192 x 8192 pixels"):
        read_upload(".png", data)


def test_captions_have_to_be_webvtt(pipeline, project_id, scene):
    pipeline.run(project_id, scene, "voice")
    with pytest.raises(ValueError, match="don't start with WEBVTT"):
        pipeline.upload(project_id, scene, "subtitles", b"1\n00:00:01,000 --> 00:00:02,000\nAn SRT file\n")
    assert pipeline.slot(project_id, scene, "subtitles").takes == []

    captions = b"WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nMine\n"
    pipeline.upload(project_id, scene, "subtitles", captions)
    assert pipeline.read_take(project_id, scene, "subtitles") == captions
