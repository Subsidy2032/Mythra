import pytest

from server.production.captions import (
    CaptionError,
    Cue,
    Part,
    joined,
    plain_segments,
    read_webvtt,
    render_srt,
    render_webvtt,
    timestamp,
)

CUES = [
    Cue(0, 3, "♪ Soft strings ♪", "music"),
    Cue(0, 3, "<i>Nobody expected\nhim back.</i>", "shot_01"),
    Cue(4, 7, "HERO: Fish &amp; chips &lt;tonight&gt;", "shot_02"),
]


def test_what_is_written_reads_back():
    assert read_webvtt(render_webvtt(CUES).encode()) == CUES


def test_an_edited_file_is_read():
    # Short timestamps, a byte order mark, Windows line ends, comments, styles, cue settings and a cue without an ID.
    edited = (
        "﻿WEBVTT - edited by hand\r\n\r\n"
        "NOTE checked by the client\r\n\r\n"
        "STYLE\r\n::cue { color: yellow }\r\n\r\n"
        "00:01.500 --> 00:02.000 line:90% align:center\r\nHello\r\n\r\n"
        "outro\r\n01:00:00.000 --> 01:00:01.250\r\n<v Hero>Bye</v>\r\n"
    ).encode()
    assert read_webvtt(edited) == [Cue(1.5, 2.0, "Hello"), Cue(3600, 3601.25, "<v Hero>Bye</v>", "outro")]


@pytest.mark.parametrize(
    "data, message",
    [
        (b"1\n00:00:01,000 --> 00:00:02,000\nHi\n", "don't start with WEBVTT"),
        (b"WEBVTT\n\nJust some text\n", "has no timing"),
        (b"WEBVTT\n\n00:00:01,000 --> 00:00:02,000\nHi\n", "time can't be read: '00:00:01,000'"),
        (b"WEBVTT\n\n00:00:02.000 --> 00:00:01.000\nHi\n", "ends before it starts"),
        (b"WEBVTT\n\n00:75:00.000 --> 00:76:00.000\nHi\n", "time can't be read"),
        ("WEBVTT".encode("utf-16"), "aren't UTF-8"),
    ],
)
def test_a_broken_file_fails(data, message):
    with pytest.raises(CaptionError, match=message):
        read_webvtt(data)


def test_subrip_keeps_simple_styles_and_undoes_escapes():
    voiced = Cue(8, 9, '<v Hero><c.loud>Run</c> <b>now</b><00:00:08.500>!</v>')
    empty = Cue(9, 10, "<i></i>")
    assert render_srt([*CUES, voiced, empty]) == (
        "1\n00:00:00,000 --> 00:00:03,000\n♪ Soft strings ♪\n\n"
        "2\n00:00:00,000 --> 00:00:03,000\n<i>Nobody expected\nhim back.</i>\n\n"
        "3\n00:00:04,000 --> 00:00:07,000\nHERO: Fish & chips <tonight>\n\n"
        "4\n00:00:08,000 --> 00:00:09,000\nRun <b>now</b>!\n"
    )
    assert render_srt([]) == ""


def test_overlapping_cues_become_plain_text_one_at_a_time():
    cues = [
        Cue(0, 3, "[Heavy rain]"),
        Cue(0.5, 2.5, "<i>Nobody expected him back.</i>"),
        Cue(2.5, 2.75, "<i></i>"),
        Cue(4, 5, "A &amp; B"),
    ]
    assert plain_segments(cues) == [
        Cue(0, 0.5, "[Heavy rain]"),
        Cue(0.5, 2.5, "[Heavy rain]\nNobody expected him back."),
        # The empty cue doesn't split the rain's caption.
        Cue(2.5, 3, "[Heavy rain]"),
        Cue(4, 5, "A & B"),
    ]


@pytest.mark.parametrize(
    "seconds, decimal, expected",
    [(0, ".", "00:00:00.000"), (4.25, ".", "00:00:04.250"), (3725.5, ".", "01:02:05.500"), (1.5, ",", "00:00:01,500")],
)
def test_timestamps(seconds, decimal, expected):
    assert timestamp(seconds, decimal) == expected


# Joining scenes' captions, as the whole film does


def test_joined_captions_move_with_their_scene():
    second = [Cue(0, 3, "♪ Rain ♪", "ambience"), Cue(1, 2, "<i>Home.</i>", "shot_01")]
    cues = joined([Part(0, 8, "scene-1", CUES), Part(8, 4, "scene-3", second)])

    assert cues == [
        Cue(0, 3, "♪ Soft strings ♪", "scene-1-music"),
        Cue(0, 3, "<i>Nobody expected\nhim back.</i>", "scene-1-shot_01"),
        Cue(4, 7, "HERO: Fish &amp; chips &lt;tonight&gt;", "scene-1-shot_02"),
        Cue(8, 11, "♪ Rain ♪", "scene-3-ambience"),
        Cue(9, 10, "<i>Home.</i>", "scene-3-shot_01"),
    ]
    # Each keeps its tags, so the joined file is written as the scenes' were.
    assert "<i>Home.</i>" in render_webvtt(cues)


def test_joined_captions_stay_within_their_scene():
    # One cue runs past its scene's end and one starts after it: neither runs into the next scene.
    first = [Cue(1, 6, "Long"), Cue(4.5, 5, "Late")]
    cues = joined([Part(0, 4, "scene-1", first), Part(4, 2, "scene-2", [Cue(0, 1, "Next")])])

    assert cues == [Cue(1, 4, "Long"), Cue(4, 5, "Next")]


def test_joined_captions_without_parts_are_none():
    assert joined([]) == []
    assert joined([Part(0, 4, "scene-1", [])]) == []


def test_a_caption_of_unclosed_tags_is_read_at_once():
    # A test that took hours if each "<" were tried with all that follows it.
    for text in ("<" * 200_000, "<" + "a" * 200_000):
        [cue] = read_webvtt(f"WEBVTT\n\n00:00.000 --> 00:01.000\n{text}\n".encode())
        assert render_srt([cue]).count("a") == text.count("a")
