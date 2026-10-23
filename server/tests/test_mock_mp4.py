"""The mock video and lip sync clients' MP4s, read back box by box (decoding H.264 would need FFmpeg)."""

import io
import struct
import zlib

import mutagen
import pytest

from server.clients.mock_client.mock_client import silent_mp3
from server.clients.mock_client.mock_image_client import COLORS, MockImageClient
from server.clients.mock_client.mock_lipsync_client import FALLBACK_SECONDS, MockLipSyncClient
from server.clients.mock_client.mock_mp4 import (
    FPS,
    _nal,
    _pcm,
    frame_size,
    mp3_seconds,
    mp4_shape,
    png_color,
    talking,
)
from server.clients.mock_client.mock_video_client import MockVideoClient
from server.clients.payloads import LipSyncInput, VideoInput
from server.constants.ai_platforms import Model, ModelType

VIDEO = MockVideoClient(Model("mock", "mock-video", ModelType.VIDEO))
LIPSYNC = MockLipSyncClient(Model("mock", "mock-lipsync", ModelType.LIPSYNC))
SAND = COLORS[2]


def boxes(data: bytes, start: int = 0, end: int | None = None) -> dict[bytes, list[bytes]]:
    """The boxes in data[start:end] by type, each one's body."""
    found: dict[bytes, list[bytes]] = {}
    end = len(data) if end is None else end
    while start < end:
        size, kind = struct.unpack(">I4s", data[start : start + 8])
        assert size >= 8 and start + size <= end, f"{kind!r} at {start} overruns its parent"
        found.setdefault(kind, []).append(data[start + 8 : start + size])
        start += size
    return found


def tracks(data: bytes) -> dict[bytes, dict[bytes, bytes]]:
    """Each track's sample table boxes (and its handler), by handler type."""
    result = {}
    for trak in boxes(boxes(data)[b"moov"][0])[b"trak"]:
        mdia = boxes(boxes(trak)[b"mdia"][0])
        handler = mdia[b"hdlr"][0][8:12]
        stbl = boxes(boxes(mdia[b"minf"][0])[b"stbl"][0])
        result[handler] = {kind: bodies[0] for kind, bodies in stbl.items()}
    return result


def samples(data: bytes, table: dict[bytes, bytes]) -> list[bytes]:
    """A track's samples, from its one chunk."""
    count = struct.unpack(">I", table[b"stsz"][8:12])[0]
    sizes = struct.unpack(f">{count}I", table[b"stsz"][12:])
    offset = struct.unpack(">I", table[b"stco"][8:12])[0]
    found = []
    for size in sizes:
        found.append(data[offset : offset + size])
        offset += size
    return found


def test_a_video_is_as_long_and_as_shaped_as_asked_for():
    data = VIDEO.generate(VideoInput("Mara looks up", duration_seconds=6, aspect_ratio="9:16"))

    assert boxes(data)[b"ftyp"][0].startswith(b"isom")
    # The index comes before the data, so a browser can play it as it loads.
    assert list(boxes(data)) == [b"ftyp", b"moov", b"mdat"]
    assert mp4_shape(data) == (6.0, 90, 160)
    video = tracks(data)[b"vide"]
    assert b"avcC" in boxes(video[b"stsd"][8:])[b"avc1"][0]
    frames = samples(data, video)
    assert len(frames) == 6 * FPS
    # Only the first frame stands alone; the others repeat it with the square moved.
    assert struct.unpack(">II", video[b"stss"][4:12]) == (1, 1)
    assert all(frame[4] == 0x41 for frame in frames[1:]) and frames[0][4] == 0x65
    assert len(frames[1]) < len(frames[0]) / 10


def test_a_video_takes_its_first_frames_color_or_one_the_seed_picks():
    keyframe = MockImageClient.OUTPUTS[2]
    data = VIDEO.generate(VideoInput("", duration_seconds=4, first_frame=keyframe))
    assert _pcm(SAND) in data

    plain = VideoInput("", duration_seconds=4)
    assert VIDEO.generate(plain, seed=3) == VIDEO.generate(plain, seed=3)
    assert len({VIDEO.generate(plain, seed=seed) for seed in range(20)}) > 1


def test_a_lip_sync_clip_has_the_videos_length_and_size_and_the_voice():
    video = VIDEO.generate(VideoInput("", duration_seconds=8, aspect_ratio="1:1"))
    voice = silent_mp3(5.0).data
    data = LIPSYNC.generate(LipSyncInput(video=video, audio=voice))

    assert mp4_shape(data) == (8.0, 160, 160)
    audio = tracks(data)[b"soun"]
    assert b"".join(samples(data, audio)) == voice
    played = mutagen.File(io.BytesIO(data))
    assert played is not None
    assert (played.info.codec, played.info.sample_rate) == ("mp4a.6B", 44100)
    assert played.info.length == pytest.approx(5.0, abs=0.05)


def test_the_mouth_moves_only_while_the_voice_speaks():
    squares = talking(160, 90, seconds=4, speaking=1.5)
    assert len(squares) == 4 * FPS
    assert any(squares[: int(1.5 * FPS)]) and not any(squares[int(1.5 * FPS) :])


def test_a_lip_sync_clip_without_a_readable_video_or_voice():
    data = LIPSYNC.generate(LipSyncInput(video=b"not a video", audio=silent_mp3(3.0).data))
    assert mp4_shape(data) == pytest.approx((3.0, 160, 90), abs=0.01)
    # A voice that isn't MP3 isn't put in; the clip is as long as a voice usually is.
    silent = LIPSYNC.generate(LipSyncInput(video=b"", audio=b"RIFF....WAVE"))
    assert mp4_shape(silent) == (FALLBACK_SECONDS, 160, 90)
    assert b"soun" not in tracks(silent)


def test_frame_sizes_follow_the_aspect_ratio():
    assert [frame_size(ratio) for ratio in ("16:9", "9:16", "1:1", "21:9", None, "wide", "0:1")] == [
        (160, 90), (90, 160), (160, 160), (160, 68), (160, 90), (160, 90), (160, 90),
    ]


def test_png_color_reads_the_first_pixel_whatever_the_filter():
    assert png_color(MockImageClient.OUTPUTS[0]) == COLORS[0]

    def png(row: bytes, color_type: int = 2) -> bytes:
        def chunk(kind: bytes, body: bytes) -> bytes:
            return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

        header = struct.pack(">IIBBBBB", 1, 1, 8, color_type, 0, 0, 0)
        return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(row)) + chunk(b"IEND", b"")

    # Paeth (4) with no neighbours stores the pixel as it is; RGBA has a fourth byte.
    assert png_color(png(b"\x04\x0a\x14\x1e")) == (10, 20, 30)
    assert png_color(png(b"\x00\x0a\x14\x1e\xff", color_type=6)) == (10, 20, 30)
    # Grayscale, and anything that isn't a PNG, have no color to read.
    assert png_color(png(b"\x00\x0a", color_type=0)) is None
    assert png_color(b"not a png") is None and png_color(None) is None


def test_mp3_frames_are_read_after_an_id3_tag():
    voice = silent_mp3(2.0)
    tag = b"ID3\x04\x00\x00\x00\x00\x00\x05" + b"TITLE"
    assert mp3_seconds(tag + voice.data) == pytest.approx(voice.duration_seconds)
    assert mp3_seconds(b"not audio") is None


def test_start_codes_are_escaped_in_nal_units():
    escaped = b"\x41\x00\x00\x03\x01\x00\x00\x03\x00\x00\x03\x00\x04"
    assert _nal(0x41, b"\x00\x00\x01\x00\x00\x00\x00\x00\x04") == escaped
