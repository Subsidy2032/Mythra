"""The IDs the API gives projects and what they hold (characters, locations, props, images, documents, tracks and
graphics), made from their names in any script.

An ID names media folders and is how scripts and routes refer to an entry, so it keeps to the characters models.Id
allows, and it never changes once it's given, whatever the entry is called later.
"""

import hashlib
import re
import unicodedata
from collections.abc import Callable, Iterator, Mapping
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
    made = re.sub(r"[^a-z0-9]+", separator, _plain(name)).strip(separator)
    if made and id_says(name) and len(made) <= MAX_ID_CHARS:
        return made
    digest = hashlib.sha256(words.encode()).hexdigest()[:HASH_CHARS]
    return f"{made[:MAX_ID_CHARS - 1 - HASH_CHARS].strip(separator) or kind}{separator}{digest}"


def id_says(name: str) -> bool:
    """Whether a-z and 0-9 can say every letter and digit of a name, as "zoe" says "Zoë", so an ID made from it reads
    as the name does. A name in another script gets a few digits of a hash in their place (see id_from_name)."""
    return not any(char.isalnum() and not char.isascii() for char in _plain(name))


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
    return next(each for each in _numbered(id_from_name(name, kind), "_") if each not in taken)


def new_project_id(
    title: str, title_of: Callable[[str], str | None], new_suffix: Callable[[], str] | None = None
) -> str:
    """The ID of a project to create, where title_of gives the title of the project that has an ID (None when none has,
    or had: a deleted one's is "", which no title is). An ID that a project of another title has gets a number ("zoe-2"
    for "Zoe" beside "Zoë").

    With new_suffix, which makes a random one each time (a guest's), it ends with "-" and a suffix instead of a number,
    and one that's taken gets another suffix: a number or a refusal would tell a guest of someone else's project.

    Raises ValueError, without new_suffix, when a project that has the ID has the same title, compared as new_id
    compares names.
    """
    made = id_from_name(title, "project", "-")
    if new_suffix is not None:
        while True:
            suffix = new_suffix()
            # Shortened to leave room for the suffix within an ID's length.
            project_id = f"{made[:MAX_ID_CHARS - 1 - len(suffix)].rstrip('-')}-{suffix}"
            if title_of(project_id) is None:
                return project_id
    numbered = _numbered(made, "-")
    project_id = next(numbered)
    while (other := title_of(project_id)) is not None:
        if _words(other) == _words(title):
            raise ValueError(f"Project '{other}' already exists")
        project_id = next(numbered)
    return project_id


def _plain(name: str) -> str:
    """A name in one case, its letters without the accents that Unicode or _LETTERS can take off them."""
    folded = unicodedata.normalize("NFKD", name).casefold().translate(_LETTERS)
    return "".join(char for char in folded if not unicodedata.combining(char))


def _numbered(made: str, separator: str) -> Iterator[str]:
    """An ID, then the same with a number from 2 on, shortened to leave room for it."""
    yield made
    for number in count(2):
        ending = f"{separator}{number}"
        yield made[:MAX_ID_CHARS - len(ending)] + ending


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
