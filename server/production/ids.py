"""The IDs the API gives projects and what they hold (characters, locations, props, images, documents, tracks and
graphics), made from their names in any script.

An ID names media folders and is how scripts and routes refer to an entry, so it keeps to the characters models.Id
allows, and it never changes once it's given, whatever the entry is called later.
"""

import hashlib
import re
import unicodedata
from collections.abc import Mapping
from itertools import count

from server.production.models import MAX_ID_CHARS

# How many hex digits of a name's hash stand in for what its ID can't say.
HASH_CHARS = 6
# Letters that Unicode doesn't take apart into a Latin letter and an accent.
_LETTERS = str.maketrans({"ø": "o", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "æ": "ae", "œ": "oe", "ı": "i"})


def id_from_name(name: str, kind: str, separator: str = "_") -> str:
    """The ID a name makes: its letters without their accents and its digits, such as "zoe" for "Zoë". A name with
    letters or digits a-z and 0-9 can't say, or one too long for an ID, ends with a few digits of the name's hash, so
    it still has an ID of its own: after the part they can say ("mara_c11c7d"), or after the kind when there's none
    ("character_a1c259"). The same name always makes the same ID.

    Raises ValueError for a name without a letter or digit in any script.
    """
    words = _words(name)
    if not words:
        raise ValueError(f"'{name}' needs at least one letter or digit")
    folded = unicodedata.normalize("NFKD", name).casefold().translate(_LETTERS)
    plain = "".join(char for char in folded if not unicodedata.combining(char))
    made = re.sub(r"[^a-z0-9]+", separator, plain).strip(separator)
    lost = any(char.isalnum() and not char.isascii() for char in plain)
    if made and not lost and len(made) <= MAX_ID_CHARS:
        return made
    digest = hashlib.sha256(words.encode()).hexdigest()[:HASH_CHARS]
    return f"{made[:MAX_ID_CHARS - 1 - HASH_CHARS].strip(separator) or kind}{separator}{digest}"


def new_id(name: str, kind: str, taken: Mapping[str, str]) -> str:
    """The ID of an entry to add to one of a project's lists, where taken has the names of the list's entries by ID.
    An ID that an entry of another name has gets a number ("zoe_2" for "Zoe" beside "Zoë").

    Raises ValueError when an entry has the same name: the same letters and digits, whatever their case and what's
    between them.
    """
    words = _words(name)
    for other in taken.values():
        if words and _words(other) == words:
            raise ValueError(f"{kind.capitalize()} '{other}' already exists")
    made = id_from_name(name, kind)
    if made not in taken:
        return made
    suffixes = (f"_{number}" for number in count(2))
    numbered = (made[:MAX_ID_CHARS - len(suffix)] + suffix for suffix in suffixes)
    return next(each for each in numbered if each not in taken)


def _words(name: str) -> str:
    """A name's letters, marks and digits in one case, with a space for whatever is between them (punctuation, spaces
    and the invisible marks of a text's direction), to compare names by. A mark counts after a letter or digit, since
    marks tell letters apart in some scripts: か from が, and the vowels of Hindi; an emoji's don't. The client compares
    names the same way before it saves them (nameWords in client/src/lib/project-form.ts)."""
    words = ""
    # In lower case as JavaScript has it too, where a sigma that ends a word is written differently.
    for char in unicodedata.normalize("NFKC", name).lower().replace("\u03c2", "\u03c3"):
        kind = unicodedata.category(char)[0]
        words += char if kind in "LN" or (kind == "M" and words[-1:].strip()) else " "
    return " ".join(words.split())
