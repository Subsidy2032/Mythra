"""What a video model is told about its clip's soundtrack: the lines, sound effects, ambience and music it has, and
that it has nothing else; without a soundtrack, silence. Every video client ends its prompt with it, each naming
voices in its own way.

    describe_sound(None)                        # "Complete silence: ..."
    describe_sound(sound, voice=lambda v: f" using @{ids[v]}")
"""

from collections.abc import Callable

from server.clients.payloads import SpokenLine, VideoSound

SILENCE = "Complete silence: no sound at all, no music, no ambience, no sound effects."


def describe_sound(sound: VideoSound | None, voice: Callable[[str], str] | None = None) -> str:
    """The soundtrack in words. voice gives the words that say a line is in a voice (by its ID), such as " using @1";
    without it, voices aren't named."""
    if sound is None or sound == VideoSound():
        return SILENCE
    parts = [_line(line, voice) for line in sound.lines]
    parts += [
        f"At {effect.start_seconds:g}s: {effect.description.rstrip('.')} (about {effect.duration_seconds:g}s)."
        for effect in sound.effects
    ]
    if sound.ambience:
        parts.append(f"Background ambience throughout: {sound.ambience.rstrip('.')}.")
    if sound.music:
        parts.append(f"Music: {sound.music.rstrip('.')}.")
    left_out = [
        name for name, has in (
            ("speech", sound.lines), ("sound effects", sound.effects), ("background ambience", sound.ambience),
            ("music", sound.music),
        ) if not has
    ]
    if left_out:
        parts.append(f"No other sound: no {_listed(left_out)}.")
    else:
        parts.append("No other sound.")
    return "Soundtrack: " + " ".join(parts)


def _line(line: SpokenLine, voice: Callable[[str], str] | None) -> str:
    when = f"At {line.start_seconds:g}s, " if line.start_seconds else ""
    who = line.speaker if line.on_screen else f"{line.speaker}, heard over the picture,"
    in_voice = voice(line.voice) if voice is not None and line.voice is not None else ""
    delivery = f" ({line.delivery})" if line.delivery else ""
    return f'{when}{who} says{in_voice}{delivery}: "{line.text}"'


def _listed(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"
