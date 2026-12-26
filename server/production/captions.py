"""Reading and writing caption files: WebVTT (what the subtitles step makes and the scene page plays), SubRip (.srt,
which many platforms ask for instead) and plain timed text for the captions track inside a scene's MP4; and joining
scenes' captions into a whole film's.

A subtitles take can be uploaded, so reading accepts any valid WebVTT file, not only what the subtitles step writes.
"""

import html
import itertools
import re
from dataclasses import dataclass

# Tags SubRip players understand; other WebVTT tags (voices, classes, timestamps) are dropped.
SRT_TAGS = frozenset({"i", "b", "u"})

_TIMING = re.compile(r"^(\S+)[ \t]+-->[ \t]+(\S+)(?:[ \t].*)?$")
_TIMESTAMP = re.compile(r"^(?:(\d+):)?(\d{2}):(\d{2})\.(\d{3})$")
# A tag's name runs to the first space, dot (a class) or ">"; timestamp tags (<00:00:01.000>) have no known name.
# Nothing it has matched is given back (the + after each part), or a long line of "<" would take minutes.
_TAG = re.compile(r"<(/?+)([^\s.<>]*+)[^<>]*+>")
# Blocks that aren't cues: comments, style sheets and region definitions.
_NOT_CUES = re.compile(r"^(NOTE|STYLE|REGION)(?:[ \t]|$)")


class CaptionError(ValueError):
    """A caption file can't be read."""


@dataclass(frozen=True)
class Cue:
    """Text shown from start to end (seconds), as WebVTT cue text: with its tags and escapes."""

    start: float
    end: float
    text: str
    id: str = ""


def read_webvtt(data: bytes) -> list[Cue]:
    """The cues of a WebVTT file, in its order."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise CaptionError("The captions aren't UTF-8 text, which WebVTT files must be") from error
    blocks = re.split(r"\n[ \t]*\n", text.replace("\r\n", "\n").replace("\r", "\n").strip("\n"))
    # Lines right after the first one belong to the header, as YouTube's do ("Kind: captions").
    if not re.match(r"WEBVTT(?:[ \t\n]|$)", blocks[0]):
        raise CaptionError("The captions don't start with WEBVTT, so they aren't a WebVTT file")
    if "-->" in blocks[0]:
        raise CaptionError("The first caption has to come after an empty line")
    cues = []
    for block in blocks[1:]:
        lines = block.strip("\n").split("\n")
        if _NOT_CUES.match(lines[0]):
            continue
        if "-->" in lines[0]:
            cue_id, timing, text_lines = "", lines[0], lines[1:]
        elif len(lines) > 1 and "-->" in lines[1]:
            cue_id, timing, text_lines = lines[0], lines[1], lines[2:]
        else:
            raise CaptionError(f"A caption has no timing: {lines[0]!r}")
        cues.append(_cue(cue_id, timing, "\n".join(text_lines)))
    return cues


def render_webvtt(cues: list[Cue]) -> str:
    blocks = ["WEBVTT"]
    for cue in cues:
        timing = f"{timestamp(cue.start)} --> {timestamp(cue.end)}"
        blocks.append("\n".join(part for part in (cue.id, timing, cue.text) if part))
    return "\n\n".join(blocks) + "\n"


def render_srt(cues: list[Cue]) -> str:
    """The cues as a SubRip file: numbered, with only the italic, bold and underline tags, and no escapes."""
    blocks = []
    for cue in cues:
        # An empty cue would end the file for some players, since SubRip blocks end at a blank line.
        if _unmarked(cue.text):
            timing = f"{timestamp(cue.start, ',')} --> {timestamp(cue.end, ',')}"
            blocks.append(f"{len(blocks) + 1}\n{timing}\n{_unmarked(cue.text, keep=SRT_TAGS)}")
    return "\n\n".join(blocks) + "\n" if blocks else ""


def plain_segments(cues: list[Cue]) -> list[Cue]:
    """The cues as plain text that never overlaps, for an MP4 captions track, which shows one text at a time: the
    timeline is split wherever a cue starts or ends, and each part shows every cue on screen then, one per line."""
    edges = sorted({cue.start for cue in cues} | {cue.end for cue in cues})
    segments: list[Cue] = []
    for start, end in itertools.pairwise(edges):
        texts = [_unmarked(cue.text) for cue in cues if cue.start <= start and cue.end >= end]
        text = "\n".join(text for text in texts if text)
        if not text:
            continue
        if segments and segments[-1].end == start and segments[-1].text == text:
            segments[-1] = Cue(segments[-1].start, end, text)
        else:
            segments.append(Cue(start, end, text))
    return segments


@dataclass(frozen=True)
class Part:
    """One of the parts captions are joined from (see joined), such as a scene of a film: its cues, timed from its own
    start, which is start seconds into the whole, and lasting seconds. name starts its cues' IDs."""

    start: float
    seconds: float
    name: str
    cues: list[Cue]


def joined(parts: list[Part]) -> list[Cue]:
    """The captions of parts played one after another, such as a film's scenes: each part's cues moved by when it
    starts, cut to its length (a cue left with no time is dropped, so none runs into the next part), and their IDs
    started with its name, since each part's repeat the others' ("shot_01"); in order of their starts, those starting
    together as they came."""
    cues = []
    for part in parts:
        for cue in part.cues:
            start, end = max(cue.start, 0.0), min(cue.end, part.seconds)
            if end > start:
                cue_id = f"{part.name}-{cue.id}" if cue.id else ""
                cues.append(Cue(part.start + start, part.start + end, cue.text, cue_id))
    return sorted(cues, key=lambda cue: cue.start)


def timestamp(seconds: float, decimal: str = ".") -> str:
    """hh:mm:ss.ttt, with a comma before the milliseconds for SubRip."""
    milliseconds = round(seconds * 1000)
    hours, milliseconds = divmod(milliseconds, 3_600_000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    secs, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{decimal}{milliseconds:03d}"


def _cue(cue_id: str, timing: str, text: str) -> Cue:
    match = _TIMING.match(timing.strip())
    if not match:
        raise CaptionError(f"A caption's timing can't be read: {timing!r}")
    start, end = _seconds(match[1]), _seconds(match[2])
    if end <= start:
        raise CaptionError(f"A caption ends before it starts: {timing!r}")
    return Cue(start, end, text, cue_id)


def _seconds(text: str) -> float:
    match = _TIMESTAMP.match(text)
    if not match:
        raise CaptionError(f"A caption time can't be read: {text!r}")
    hours, minutes, seconds, milliseconds = match.groups()
    if int(minutes) > 59 or int(seconds) > 59:
        raise CaptionError(f"A caption time can't be read: {text!r}")
    return int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds) + int(milliseconds) / 1000


def _unmarked(text: str, keep: frozenset[str] = frozenset()) -> str:
    """The cue text without its tags (except those kept) and with its escapes undone."""
    text = _TAG.sub(lambda tag: f"<{tag[1]}{tag[2]}>" if tag[2] in keep else "", text)
    return html.unescape(text).strip()
