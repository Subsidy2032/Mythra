import pytest

from server.production.ids import id_from_name, id_says, new_id, new_project_id
from server.production.models import MAX_ID_CHARS


@pytest.mark.parametrize(("name", "expected"), [
    # What a-z and 0-9 can say, they say.
    ("Mara Voss", "mara_voss"),
    ("  Mara  Voss! ", "mara_voss"),
    ("Night Signal 2", "night_signal_2"),
    ("Zoë", "zoe"),
    ("Łódź", "lodz"),
    ("Straße", "strasse"),
    ("Søren", "soren"),
    ("Æsir", "aesir"),
    ("İstanbul", "istanbul"),
    # The rest gets a few digits of the name's hash, after what they can say or else the kind.
    ("דנה", "character_a1c259"),
    ("東京", "character_130016"),
    ("דנה 2", "2_c30a4e"),
    ("יוסי 2", "2_6bfbd9"),
    ("Mara דנה", "mara_c11c7d"),
])
def test_ids_are_made_from_names_in_any_script(name, expected):
    assert id_from_name(name, "character") == expected


def test_a_title_makes_an_id_with_its_own_separator():
    assert id_from_name("Night Signal", "project", "-") == "night-signal"
    assert id_from_name("לילה", "project", "-") == "project-2642b4"


def test_names_that_read_the_same_make_the_same_id():
    # Copied from right-to-left text, a name can bring an invisible mark of its direction.
    assert id_from_name("דנה\u200f", "character") == id_from_name("דנה", "character")
    # An accent written as a letter and a mark of its own.
    assert id_from_name("Zoe\u0308", "character") == "zoe"
    assert id_from_name("か", "character") != id_from_name("が", "character")


def test_a_long_name_is_shortened_and_keeps_an_id_of_its_own():
    assert id_from_name("a" * MAX_ID_CHARS, "track") == "a" * MAX_ID_CHARS
    assert id_from_name("a" * 80, "track") == "a" * 57 + "_0f45e8"
    first, second = id_from_name("a" * 80 + " first", "track"), id_from_name("a" * 80 + " second", "track")
    assert (len(first), len(second)) == (MAX_ID_CHARS, MAX_ID_CHARS)
    assert first != second


@pytest.mark.parametrize(("name", "says"), [
    ("Night Signal", True),
    ("Zoë", True),
    ("Łódź", True),
    # Too long for an ID, which gets a hash's digits for that, but nothing in it is lost.
    ("a" * 80, True),
    # Nothing to say.
    ("!!!", True),
    ("", True),
    ("לילה", False),
    ("Mara דנה", False),
    ("東京", False),
])
def test_an_id_says_a_name_in_latin_letters(name, says):
    assert id_says(name) is says


@pytest.mark.parametrize("name", ["!!!", "  ", "", "\u200f", "❤", "❤\ufe0f"])
def test_a_name_needs_a_letter_or_digit(name):
    with pytest.raises(ValueError, match="needs at least one letter or digit"):
        id_from_name(name, "character")
    with pytest.raises(ValueError, match="needs at least one letter or digit"):
        new_id(name, "character", {"mara": "Mara", "odd": "?"})


@pytest.mark.parametrize(("name", "taken", "existing"), [
    ("anna-lee!", {"anna_lee": "Anna Lee"}, "Anna Lee"),
    ("דנה\u200f", {"character_a1c259": "דנה"}, "דנה"),
    # Whatever ID it was given: an older one, or its own.
    ("Zoë", {"zo": "Zoë"}, "Zoë"),
    ("דנה", {"dana": "דנה"}, "דנה"),
    # Greek writes a small sigma that ends a word (the second here) in a way of its own.
    ("\u03a0\u03a3", {"pi": "\u03c0\u03c2"}, "\u03c0\u03c2"),
    ("\u03c0\u03c3", {"pi": "\u03c0\u03c2"}, "\u03c0\u03c2"),
])
def test_a_name_an_entry_has_is_refused(name, taken, existing):
    with pytest.raises(ValueError) as error:
        new_id(name, "character", taken)
    assert str(error.value) == f"Character '{existing}' already exists"


def test_an_emoji_doesnt_make_another_name():
    with pytest.raises(ValueError, match="Character 'Mara' already exists"):
        new_id("Mara ❤\ufe0f", "character", {"mara": "Mara"})


def test_messages_show_names_as_they_were_typed():
    with pytest.raises(ValueError) as error:
        new_id("דנה\u200f", "character", {"dana": "דנה\u200f"})
    assert str(error.value) == "Character 'דנה\u200f' already exists"


def test_another_name_whose_id_is_taken_gets_a_number():
    # As the client compares them (nameWords), so a form it lets through can be saved.
    assert new_id("Weiss", "character", {"weiss": "Weiß"}) == "weiss_2"
    assert new_id("Zoe", "character", {"mara": "Mara"}) == "zoe"
    assert new_id("Zoe", "character", {"zoe": "Zoë"}) == "zoe_2"
    assert new_id("ZÖE", "character", {"zoe": "Zoë", "zoe_2": "Zoe"}) == "zoe_3"
    # The entry that has "mara" was renamed.
    assert new_id("Mara", "character", {"mara": "Dana"}) == "mara_2"


def test_a_numbered_id_isnt_too_long():
    longest = "a" * MAX_ID_CHARS
    assert new_id(longest, "track", {longest: "Renamed"}) == "a" * (MAX_ID_CHARS - 2) + "_2"


# Projects


def test_a_project_whose_id_another_title_has_gets_a_number():
    assert new_project_id("Zoe", {}.get) == "zoe"
    assert new_project_id("Zoe", {"zoe": "Zoë"}.get) == "zoe-2"
    assert new_project_id("ZÖE", {"zoe": "Zoë", "zoe-2": "Zoe"}.get) == "zoe-3"
    # The project that has "a" was renamed.
    assert new_project_id("A", {"a": "B"}.get) == "a-2"


@pytest.mark.parametrize(("title", "taken", "existing"), [
    ("night signal!", {"night-signal": "Night Signal"}, "Night Signal"),
    # The one that has "a" was renamed, and a new "A" was made since.
    ("a", {"a": "B", "a-2": "A"}, "A"),
])
def test_a_title_a_project_has_is_refused(title, taken, existing):
    with pytest.raises(ValueError) as error:
        new_project_id(title, taken.get)
    assert str(error.value) == f"Project '{existing}' already exists"


def test_a_projects_numbered_id_isnt_too_long():
    longest = "a" * MAX_ID_CHARS
    assert new_project_id(longest, {longest: "Renamed"}.get) == "a" * (MAX_ID_CHARS - 2) + "-2"


@pytest.mark.parametrize("other", ["Zoe", "Zoë"])
def test_a_project_whose_suffix_is_taken_gets_another(other):
    # Whatever the other project's title is, nothing says that there's one.
    suffixes = iter(["abc123", "def456"])
    assert new_project_id("Zoe", {"zoe-abc123": other}.get, lambda: next(suffixes)) == "zoe-def456"
