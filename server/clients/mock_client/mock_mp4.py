"""Real MP4 files made without an encoder, so mock videos play in a browser and can be read like a model's.

The picture is H.264 (Baseline profile) built from the two simplest kinds of macroblock: I_PCM, whose pixels are
stored as they are, and skipped ones, which repeat the previous frame. The first frame stores every macroblock; each
later one stores only those a moving square left or entered. A soundtrack, if given, is MP3 frames as they are.
"""

import struct
import zlib
from collections.abc import Iterator
from dataclasses import dataclass

# Frames per second; low, since the picture changes little and each change is stored uncompressed.
FPS = 8
# The longer side of the picture, in pixels.
LONG_SIDE = 160
MB = 16

RGB = tuple[int, int, int]
# Where the square is in each frame: (column, row) in macroblocks, or None when it isn't shown.
Square = tuple[int, int] | None


# H.264


class _Bits:
    """An RBSP: bits written most significant first."""

    def __init__(self) -> None:
        self.out = bytearray()
        # Bits not yet a whole byte, and how many.
        self.pending = 0
        self.count = 0

    def u(self, bits: int, value: int) -> None:
        self.pending = (self.pending << bits) | value
        self.count += bits
        whole = self.count // 8
        if whole:
            self.count -= whole * 8
            self.out += (self.pending >> self.count).to_bytes(whole)
            self.pending &= (1 << self.count) - 1

    def ue(self, value: int) -> None:
        """Unsigned Exp-Golomb."""
        code = value + 1
        self.u(code.bit_length() * 2 - 1, code)

    def se(self, value: int) -> None:
        """Signed Exp-Golomb."""
        self.ue(2 * value - 1 if value > 0 else -2 * value)

    def align(self) -> None:
        self.u(-self.count % 8, 0)

    def raw(self, data: bytes) -> None:
        """Bytes as they are, from a byte boundary."""
        assert self.count == 0, "raw bytes start on a byte boundary"
        self.out += data

    def trailing(self) -> bytes:
        """The RBSP with its stop bit and alignment."""
        self.u(1, 1)
        self.align()
        return bytes(self.out)


def _nal(header: int, rbsp: bytes) -> bytes:
    """A NAL unit: its header byte, then the RBSP with a 0x03 after each 00 00 that a byte up to 3 follows."""
    out = bytearray([header])
    zeros = 0
    for byte in rbsp:
        if zeros >= 2 and byte <= 3:
            out.append(3)
            zeros = 0
        out.append(byte)
        zeros = zeros + 1 if byte == 0 else 0
    return bytes(out)


# Frame numbers are 16 bits, enough for over two hours at FPS.
_LOG2_MAX_FRAME_NUM = 16


def _sps(width: int, height: int) -> bytes:
    bits = _Bits()
    bits.u(8, 66)  # Baseline profile
    bits.u(8, 0xC0)  # constraint_set0 and constraint_set1: Constrained Baseline
    bits.u(8, 30)  # level 3.0
    bits.ue(0)  # seq_parameter_set_id
    bits.ue(_LOG2_MAX_FRAME_NUM - 4)
    bits.ue(2)  # pic_order_cnt_type: picture order follows frame_num
    bits.ue(1)  # max_num_ref_frames
    bits.u(1, 0)  # gaps_in_frame_num_value_allowed_flag
    bits.ue(-(-width // MB) - 1)  # pic_width_in_mbs_minus1
    bits.ue(-(-height // MB) - 1)  # pic_height_in_map_units_minus1
    bits.u(1, 1)  # frame_mbs_only_flag
    bits.u(1, 1)  # direct_8x8_inference_flag
    crop_right, crop_bottom = -width % MB, -height % MB
    bits.u(1, 1 if crop_right or crop_bottom else 0)  # frame_cropping_flag
    if crop_right or crop_bottom:
        # In 4:2:0, cropping counts in pairs of pixels.
        for offset in (0, crop_right // 2, 0, crop_bottom // 2):
            bits.ue(offset)
    bits.u(1, 0)  # vui_parameters_present_flag
    return _nal(0x67, bits.trailing())


def _pps() -> bytes:
    bits = _Bits()
    bits.ue(0)  # pic_parameter_set_id
    bits.ue(0)  # seq_parameter_set_id
    bits.u(1, 0)  # entropy_coding_mode_flag: CAVLC
    bits.u(1, 0)  # bottom_field_pic_order_in_frame_present_flag
    bits.ue(0)  # num_slice_groups_minus1
    bits.ue(0)  # num_ref_idx_l0_default_active_minus1
    bits.ue(0)  # num_ref_idx_l1_default_active_minus1
    bits.u(1, 0)  # weighted_pred_flag
    bits.u(2, 0)  # weighted_bipred_idc
    bits.se(0)  # pic_init_qp_minus26
    bits.se(0)  # pic_init_qs_minus26
    bits.se(0)  # chroma_qp_index_offset
    bits.u(1, 1)  # deblocking_filter_control_present_flag, so slices can turn it off
    bits.u(1, 0)  # constrained_intra_pred_flag
    bits.u(1, 0)  # redundant_pic_cnt_present_flag
    return _nal(0x68, bits.trailing())


def _ycbcr(rgb: RGB) -> bytes:
    """One pixel's luma and chroma, BT.601 limited range, as a decoder reads them without color information."""
    r, g, b = rgb
    y = 16 + (65.738 * r + 129.057 * g + 25.064 * b) / 256
    cb = 128 + (-37.945 * r - 74.494 * g + 112.439 * b) / 256
    cr = 128 + (112.439 * r - 94.154 * g - 18.285 * b) / 256
    return bytes(round(value) for value in (y, cb, cr))


def _pcm(rgb: RGB) -> bytes:
    """An I_PCM macroblock's samples, all of one color: 16x16 luma, then 8x8 of each chroma."""
    y, cb, cr = _ycbcr(rgb)
    return bytes([y]) * 256 + bytes([cb]) * 64 + bytes([cr]) * 64


def _slice(index: int, columns: int, rows: int, blocks: dict[int, bytes]) -> bytes:
    """Frame index's slice: an IDR picture of every macroblock first, then P pictures of the blocks that changed (by
    macroblock address) with the others skipped."""
    idr = index == 0
    bits = _Bits()
    bits.ue(0)  # first_mb_in_slice
    bits.ue(2 if idr else 0)  # slice_type: I or P
    bits.ue(0)  # pic_parameter_set_id
    bits.u(_LOG2_MAX_FRAME_NUM, index % (1 << _LOG2_MAX_FRAME_NUM))  # frame_num
    if idr:
        bits.ue(0)  # idr_pic_id
    else:
        bits.u(1, 0)  # num_ref_idx_active_override_flag
        bits.u(1, 0)  # ref_pic_list_modification_flag_l0
    if idr:
        bits.u(1, 0)  # no_output_of_prior_pics_flag
        bits.u(1, 0)  # long_term_reference_flag
    else:
        bits.u(1, 0)  # adaptive_ref_pic_marking_mode_flag
    bits.se(0)  # slice_qp_delta
    bits.ue(1)  # disable_deblocking_filter_idc: sharp edges, as stored
    total = columns * rows
    if idr:
        for address in range(total):
            bits.ue(25)  # mb_type: I_PCM
            bits.align()  # pcm_alignment_zero_bits
            bits.raw(blocks[address])
    else:
        address = 0
        for changed in sorted(blocks):
            bits.ue(changed - address)  # mb_skip_run
            bits.ue(5 + 25)  # mb_type: I_PCM, after P's five inter types
            bits.align()
            bits.raw(blocks[changed])
            address = changed + 1
        if address < total:
            bits.ue(total - address)
    # The first picture is an IDR reference; the rest are references for the next.
    return _nal(0x65 if idr else 0x41, bits.trailing())


def _frames(width: int, height: int, background: RGB, squares: list[Square]) -> Iterator[bytes]:
    columns, rows = -(-width // MB), -(-height // MB)
    plain, light = _pcm(background), _pcm(_lighter(background))

    def address(at: tuple[int, int]) -> int:
        return at[1] * columns + at[0]

    before: Square = None
    for index, square in enumerate(squares):
        if index == 0:
            blocks = dict.fromkeys(range(columns * rows), plain)
        else:
            blocks = {address(before): plain} if before and before != square else {}
        if square and (index == 0 or square != before):
            blocks[address(square)] = light
        yield _slice(index, columns, rows, blocks)
        before = square


def _lighter(rgb: RGB) -> RGB:
    """A color halfway to white, for the square on the background."""
    return (rgb[0] + 255) // 2, (rgb[1] + 255) // 2, (rgb[2] + 255) // 2


# MP3


@dataclass(frozen=True)
class _Mp3:
    frames: list[bytes]
    sample_rate: int
    samples_per_frame: int
    channels: int
    # MPEG-1 audio, or MPEG-2 (and 2.5) audio at lower sample rates.
    mpeg1: bool


_BITRATES = {
    True: (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
    False: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
}
_SAMPLE_RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}


def _mp3_frames(data: bytes) -> _Mp3 | None:
    """The frames of an MP3 file (MPEG Layer III, one sample rate throughout), or None if it isn't one."""
    position = 0
    if data[:3] == b"ID3" and len(data) >= 10:
        size = data[6] << 21 | data[7] << 14 | data[8] << 7 | data[9]
        position = 10 + size
    frames: list[bytes] = []
    first: tuple[int, bool, int, int] | None = None
    while position + 4 <= len(data):
        header = int.from_bytes(data[position : position + 4])
        version, layer = header >> 19 & 3, header >> 17 & 3
        bitrate_index, rate_index = header >> 12 & 15, header >> 10 & 3
        if header >> 21 != 0x7FF or version == 1 or layer != 1 or bitrate_index in (0, 15) or rate_index == 3:
            break
        mpeg1 = version == 3
        rate = _SAMPLE_RATES[version][rate_index]
        channels = 1 if header >> 6 & 3 == 3 else 2
        if first is None:
            first = (rate, mpeg1, channels, 1152 if mpeg1 else 576)
        elif first[:3] != (rate, mpeg1, channels):
            break
        length = (144_000 if mpeg1 else 72_000) * _BITRATES[mpeg1][bitrate_index] // rate + (header >> 9 & 1)
        if position + length > len(data):
            break
        frames.append(data[position : position + length])
        position += length
    if not frames or first is None:
        return None
    rate, mpeg1, channels, samples = first
    return _Mp3(frames, rate, samples, channels, mpeg1)


# MP4


def _box(kind: bytes, *parts: bytes) -> bytes:
    body = b"".join(parts)
    return struct.pack(">I", 8 + len(body)) + kind + body


def _full_box(kind: bytes, version: int, flags: int, *parts: bytes) -> bytes:
    return _box(kind, struct.pack(">I", version << 24 | flags), *parts)


_MATRIX = struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)


def _sample_table(entry: bytes, sizes: list[int], delta: int, offset: int, sync_first_only: bool) -> bytes:
    """Every sample in one chunk at offset, each delta long."""
    tables = [
        _full_box(b"stsd", 0, 0, struct.pack(">I", 1), entry),
        _full_box(b"stts", 0, 0, struct.pack(">III", 1, len(sizes), delta)),
    ]
    if sync_first_only:
        tables.append(_full_box(b"stss", 0, 0, struct.pack(">II", 1, 1)))
    tables += [
        _full_box(b"stsc", 0, 0, struct.pack(">IIII", 1, 1, len(sizes), 1)),
        _full_box(b"stsz", 0, 0, struct.pack(">II", 0, len(sizes)), *(struct.pack(">I", size) for size in sizes)),
        _full_box(b"stco", 0, 0, struct.pack(">II", 1, offset)),
    ]
    return _box(b"stbl", *tables)


def _track(
    track_id: int, handler: bytes, timescale: int, duration: int, header: bytes, media_header: bytes, table: bytes
) -> bytes:
    """A track, duration long in its own timescale (and in milliseconds in the movie's)."""
    movie_duration = duration * 1000 // timescale
    return _box(
        b"trak",
        _full_box(b"tkhd", 0, 3, struct.pack(">IIIII", 0, 0, track_id, 0, movie_duration), header),
        _box(
            b"mdia",
            _full_box(b"mdhd", 0, 0, struct.pack(">IIIIHH", 0, 0, timescale, duration, 0x55C4, 0)),  # language "und"
            _full_box(b"hdlr", 0, 0, struct.pack(">I", 0), handler, bytes(12), handler.title() + b"Handler\0"),
            _box(
                b"minf",
                media_header,
                _box(b"dinf", _full_box(b"dref", 0, 0, struct.pack(">I", 1), _full_box(b"url ", 0, 1))),
                table,
            ),
        ),
    )


def _descriptor(tag: int, body: bytes) -> bytes:
    return bytes([tag, len(body)]) + body


def _moov(
    width: int, height: int, samples: list[bytes], sps: bytes, pps: bytes, mp3: _Mp3 | None, offsets: tuple[int, int]
) -> bytes:
    """The movie's index: the video track, then the soundtrack's if there's one; offsets: where each one's data is."""
    video_duration = len(samples) * 1000 // FPS
    avc = _box(
        b"avc1",
        bytes(6),
        struct.pack(">H", 1),  # data_reference_index
        bytes(16),
        struct.pack(">HHIIIH", width, height, 0x480000, 0x480000, 0, 1),
        bytes(32),  # compressorname
        struct.pack(">Hh", 0x18, -1),
        _box(b"avcC", bytes([1, 66, 0xC0, 30, 0xFF, 0xE1]), struct.pack(">H", len(sps)), sps, b"\x01",
             struct.pack(">H", len(pps)), pps),
    )
    video = _track(
        1,
        b"vide",
        1000,
        video_duration,
        bytes(8) + struct.pack(">hhH", 0, 0, 0) + bytes(2) + _MATRIX + struct.pack(">II", width << 16, height << 16),
        _full_box(b"vmhd", 0, 1, bytes(8)),
        _sample_table(avc, [len(sample) for sample in samples], 1000 // FPS, offsets[0], True),
    )
    tracks = [video]
    duration = video_duration
    if mp3:
        audio_duration = len(mp3.frames) * mp3.samples_per_frame
        decoder = _descriptor(
            0x04,
            bytes([0x6B if mp3.mpeg1 else 0x69, 0x15]) + bytes(3) + struct.pack(">II", 320_000, 0),
        )
        # The stream's ES_ID (2), its decoder (MP3 has no decoder-specific info) and the predefined MP4 sync layer.
        stream = _descriptor(0x03, struct.pack(">HB", 2, 0) + decoder + _descriptor(0x06, b"\x02"))
        esds = _full_box(b"esds", 0, 0, stream)
        mp4a = _box(
            b"mp4a",
            bytes(6),
            struct.pack(">H", 1),
            bytes(8),
            struct.pack(">HHHHI", mp3.channels, 16, 0, 0, mp3.sample_rate << 16),
            esds,
        )
        tracks.append(
            _track(
                2,
                b"soun",
                mp3.sample_rate,
                audio_duration,
                bytes(8) + struct.pack(">hhH", 0, 1, 0x100) + bytes(2) + _MATRIX + bytes(8),
                _full_box(b"smhd", 0, 0, bytes(4)),
                _sample_table(mp4a, [len(frame) for frame in mp3.frames], mp3.samples_per_frame, offsets[1], False),
            )
        )
        duration = max(duration, audio_duration * 1000 // mp3.sample_rate)
    header = _full_box(
        b"mvhd", 0, 0, struct.pack(">IIIIIH", 0, 0, 1000, duration, 0x10000, 0x100), bytes(10), _MATRIX, bytes(24),
        struct.pack(">I", len(tracks) + 1),
    )
    return _box(b"moov", header, *tracks)


def mp4(width: int, height: int, background: RGB, squares: list[Square], soundtrack: bytes | None = None) -> bytes:
    """A video of background with a lighter square where squares says, one frame each at FPS, and the soundtrack's
    MP3 frames if it has any. The movie data comes after its index (moov), so a browser can play it before it's
    loaded."""
    sps, pps = _sps(width, height), _pps()
    # Each sample is its slice, prefixed with its length.
    samples = [struct.pack(">I", len(nal)) + nal for nal in _frames(width, height, background, squares)]
    mp3 = _mp3_frames(soundtrack) if soundtrack else None
    ftyp = _box(b"ftyp", b"isom", struct.pack(">I", 0x200), b"isomiso2avc1mp41")
    video_bytes = sum(len(sample) for sample in samples)
    # The index's size doesn't depend on the offsets in it, so it's made once to measure it.
    moov_size = len(_moov(width, height, samples, sps, pps, mp3, (0, 0)))
    start = len(ftyp) + moov_size + 8
    moov = _moov(width, height, samples, sps, pps, mp3, (start, start + video_bytes))
    media = b"".join(samples) + (b"".join(mp3.frames) if mp3 else b"")
    return ftyp + moov + _box(b"mdat", media)


# What the mock clients draw


def frame_size(aspect_ratio: str | None) -> tuple[int, int]:
    """The picture's size for an aspect ratio such as "16:9" (even numbers, the longer side LONG_SIDE); 16:9 without
    one."""
    try:
        across, down = (int(part) for part in (aspect_ratio or "16:9").split(":"))
    except ValueError:
        across, down = 16, 9
    if across <= 0 or down <= 0:
        across, down = 16, 9
    short = lambda part, whole: max(2, round(LONG_SIDE * part / whole / 2) * 2)  # noqa: E731
    return (LONG_SIDE, short(down, across)) if across >= down else (short(across, down), LONG_SIDE)


def panning(width: int, height: int, seconds: float) -> list[Square]:
    """A square that crosses the picture from left to right, halfway down, and back if there's time."""
    columns, rows = -(-width // MB), -(-height // MB)
    frames = max(1, round(seconds * FPS))
    # Two frames on each column.
    path = [*range(columns), *range(columns - 2, 0, -1)]
    return [(path[index // 2 % len(path)], rows // 2) for index in range(frames)]


def talking(width: int, height: int, seconds: float, speaking: float) -> list[Square]:
    """A square low in the middle that shows and hides about twice a second, like a mouth, for the first speaking
    seconds, then stays shut."""
    columns, rows = -(-width // MB), -(-height // MB)
    mouth = (columns // 2, rows * 2 // 3)
    return [
        mouth if index // 2 % 2 == 0 and index < speaking * FPS else None
        for index in range(max(1, round(seconds * FPS)))
    ]


def mp3_seconds(data: bytes) -> float | None:
    """How long an MP3 file plays, or None if it isn't one."""
    mp3 = _mp3_frames(data)
    return len(mp3.frames) * mp3.samples_per_frame / mp3.sample_rate if mp3 else None


def png_color(data: bytes | None) -> RGB | None:
    """The color of a PNG's top-left pixel (8-bit RGB or RGBA, not interlaced), or None for anything else."""
    if not data or not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return None
    position, header, compressed = 8, None, b""
    while position + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[position : position + 8])
        body = data[position + 8 : position + 8 + length]
        if kind == b"IHDR":
            header = body
        elif kind == b"IDAT":
            compressed += body
        position += 12 + length
    if not header or len(header) < 13 or header[8] != 8 or header[9] not in (2, 6) or header[12] != 0:
        return None
    try:
        # The first row's filter byte, then its first pixel: whatever the filter, the first pixel's neighbours count
        # as zero, so it's stored as it is.
        start = zlib.decompressobj().decompress(compressed, 4)
    except zlib.error:
        return None
    return (start[1], start[2], start[3]) if len(start) >= 4 else None


def mp4_shape(data: bytes) -> tuple[float, int, int] | None:
    """An MP4's length in seconds and its first video track's width and height, or None if it can't be read."""

    def boxes(start: int, end: int) -> Iterator[tuple[bytes, int, int]]:
        while start + 8 <= end:
            size, kind = struct.unpack(">I4s", data[start : start + 8])
            if size < 8 or start + size > end:
                return
            yield kind, start + 8, start + size
            start += size

    for kind, start, end in boxes(0, len(data)):
        if kind != b"moov":
            continue
        seconds, size = None, None
        for inner, body, inner_end in boxes(start, end):
            if inner == b"mvhd" and data[body] == 0:
                timescale, duration = struct.unpack(">II", data[body + 12 : body + 20])
                seconds = duration / timescale if timescale else None
            elif inner == b"trak" and size is None:
                for part, part_body, _ in boxes(body, inner_end):
                    if part == b"tkhd" and data[part_body] == 0:
                        width, height = struct.unpack(">II", data[part_body + 76 : part_body + 84])
                        if width and height:
                            size = (width >> 16, height >> 16)
        if seconds is not None and size:
            return seconds, *size
    return None
