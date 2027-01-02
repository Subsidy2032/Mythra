"""The names downloads are saved under (Pipeline.take_file).

A download is named after its project: by the project's ID where the ID says the title ("night-signal" for "Night
Signal"), and by the title itself where it's in a script an ID can't say, whose ID is a few digits of a hash
("project-2642b4" for "לילה") and tells whoever finds the file later nothing. The title is made safe for a file's
name on any system, since a browser saves it and the API can't tell on what.
"""

import re
import unicodedata

from server.production.ids import id_says

# The longest name a download gets, in bytes of UTF-8. File systems allow 255, of bytes or of UTF-16 units, and a name
# is never more units than bytes, so this fits them all. The rest is room for what a browser adds to a name it saves:
# " (1)" for a second copy, ".part" while it loads.
MAX_NAME_BYTES = 200
# What a file's name can't hold on one system or another. Each becomes a space, but a double quote a single one, so
# a quoted word keeps its quotes and an abbreviation written with one, as Hebrew's are, stays one word.
_UNSAFE = str.maketrans({**dict.fromkeys("/\\:*?<>|", " "), '"': "'"})
# What Windows drops from a name's end, and what hides a file at its start elsewhere.
_ENDS = " ."
# The invisible characters a name keeps: Persian and Indian scripts, and emoji, are spelled with them.
_JOINERS = "\u200c\u200d"
# The names Windows keeps for its devices, in any case and whatever follows their first dot ("con.txt").
_DEVICE = re.compile(r"con|prn|aux|nul|com\d|lpt\d", re.IGNORECASE | re.ASCII)


def download_name(title: str, project_id: str, rest: str) -> str:
    """The name a project's download is saved under, where rest is what follows the project in it ("-scene-1.mp4").

    It starts with the project's ID where an ID can say the title (id_says), whatever the ID is, so a name made of
    IDs stays as it was for whoever fetches files by it. Otherwise it starts with the title, made safe and cut so the
    whole name is within MAX_NAME_BYTES, or with the ID when nothing of the title is left.
    """
    if id_says(title):
        return project_id + rest
    return (_safe(title, MAX_NAME_BYTES - len(rest.encode())) or project_id) + rest


def _safe(title: str, room: int) -> str:
    """A title as a file's name can start with it on any system, in at most room bytes of UTF-8; empty when nothing
    is left. Its letters are composed (NFC), as most systems keep names."""
    text = unicodedata.normalize("NFC", title).translate(_UNSAFE)
    # Control characters and what nobody sees go, the marks of a text's direction among them: one that turns the
    # text around would turn the rest of the name with it.
    seen = "".join(char for char in text if char.isspace() or char in _JOINERS or unicodedata.category(char)[0] != "C")
    name = _not_a_device(" ".join(seen.split()).strip(_ENDS))
    # Cut between characters: what's left of one that's cut through is dropped.
    cut = name.encode()[:max(room, 0)].decode(errors="ignore").rstrip(_ENDS + _JOINERS)
    # Looked at again as it ends up: the cut can leave a device's name where the whole title wasn't one ("nul" and
    # then more joiners than fit).
    return _not_a_device(cut)


def _not_a_device(name: str) -> str:
    """A name with a mark before it where Windows would take it for one of its devices', by what comes before its first
    dot."""
    return f"_{name}" if _DEVICE.fullmatch(name.partition(".")[0].strip()) else name
