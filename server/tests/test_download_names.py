"""The names downloads are saved under (server/production/download_names.py): a project's ID where it says the title,
the title where it's in a script an ID can't say, and the header that gives a browser both."""

import json
from urllib.parse import unquote

import pytest
from conftest import kit_project, produce, script_dict, shot

from server.constants.ai_platforms import ModelType
from server.production.download_names import MAX_NAME_BYTES, download_name


@pytest.mark.parametrize(("title", "project_id", "rest", "expected"), [
    ("Night Signal", "night-signal", "-scene-1.mp4", "night-signal-scene-1.mp4"),
    ("Zoë", "zoe", ".mp4", "zoe.mp4"),
    # Whatever the ID is: one the project was given, or the one it had before it was renamed.
    ("Night Signal", "ep1", ".mp4", "ep1.mp4"),
    ("Night Signal", "project-2642b4", ".srt", "project-2642b4.srt"),
])
def test_a_title_an_id_says_leaves_the_name_to_the_id(title, project_id, rest, expected):
    assert download_name(title, project_id, rest) == expected


@pytest.mark.parametrize(("title", "rest", "expected"), [
    ("לילה", "-scene-1.mp4", "לילה-scene-1.mp4"),
    ("Mara דנה", ".srt", "Mara דנה.srt"),
    ("東京", ".vtt", "東京.vtt"),
    # Whatever the ID is: one the project was given says less than its title.
    ("לילה", "-scene-1-shot_02-voice.mp3", "לילה-scene-1-shot_02-voice.mp3"),
])
def test_a_title_in_another_script_names_the_file(title, rest, expected):
    assert download_name(title, "laila", rest) == expected


@pytest.mark.parametrize(("title", "expected"), [
    ('לילה/דנה: "לילה"?', "לילה דנה 'לילה'.mp4"),
    ("לילה\\*<>|דנה", "לילה דנה.mp4"),
    # An abbreviation written with a quote stays one word.
    ('דנה"ל', "דנה'ל.mp4"),
])
def test_what_a_files_name_cant_hold_is_taken_out(title, expected):
    assert download_name(title, "project-2642b4", ".mp4") == expected


@pytest.mark.parametrize(("title", "expected"), [
    # The marks of a text's direction, which would turn the rest of the name around, and what breaks a line.
    ("\u202eלילה\u200f\tדנה\n", "לילה דנה"),
    ("\ufeffלילה\u200b\x00\x7f", "לילה"),
    # Persian spells words with a joiner that isn't seen, and it stays.
    ("\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645", "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645"),
    # An accent written as a mark of its own is joined to its letter.
    ("לילה e\u0301", "לילה \u00e9"),
    # A space of any kind is one plain space.
    ("לילה\u00a0\u3000 דנה", "לילה דנה"),
])
def test_invisible_characters_are_dropped(title, expected):
    assert download_name(title, "project-2642b4", ".mp4") == expected + ".mp4"


def test_dots_and_spaces_come_off_the_ends():
    assert download_name(" ..לילה. ", "project-2642b4", ".mp4") == "לילה.mp4"


@pytest.mark.parametrize(("title", "expected"), [
    ("CON.לילה", "_CON.לילה.mp4"),
    ("lpt1 . לילה", "_lpt1 . לילה.mp4"),
    # Only up to the first dot is the device's name.
    ("Con לילה", "Con לילה.mp4"),
    ("לילה.con", "לילה.con.mp4"),
    # A device's name only once the title is cut: what follows it here is more joiners than fit, which come off the end.
    ("nul" + "\u200d" * 70 + "לילה", "_nul.mp4"),
    ("COM1" + "\u200c" * 70 + "לילה", "_COM1.mp4"),
])
def test_a_windows_device_name_gets_a_mark_before_it(title, expected):
    assert download_name(title, "project-2642b4", ".mp4") == expected


def test_a_long_title_is_cut_between_characters():
    # Three bytes each, and the room isn't a multiple of three: the character that's cut through is left out.
    assert (MAX_NAME_BYTES - len(".mp4")) % 3
    assert download_name("東" * 100, "project-130016", ".mp4") == "東" * ((MAX_NAME_BYTES - len(".mp4")) // 3) + ".mp4"
    assert len(download_name("ל" * 300, "project-2642b4", "-scene-1.mp4").encode()) == MAX_NAME_BYTES

    # Cut right after a space, the name ends without it.
    rest = "-scene-12.mp4"
    whole = (MAX_NAME_BYTES - len(rest) - 1) // 2
    assert (MAX_NAME_BYTES - len(rest) - 1) % 2 == 0
    assert download_name("ל" * whole + " " + "ל" * 100, "project-2642b4", rest) == "ל" * whole + rest


@pytest.mark.parametrize("title", ["!!!", "", "\u200f", "❤"])
def test_a_title_without_a_letter_falls_back_to_the_id(title):
    assert download_name(title, "project-2642b4", "-scene-1.mp4") == "project-2642b4-scene-1.mp4"


def test_a_title_theres_no_room_for_falls_back_to_the_id():
    rest = "-" + "a" * MAX_NAME_BYTES + ".mp4"
    assert download_name("לילה", "project-2642b4", rest) == "project-2642b4" + rest


# Through the API


@pytest.fixture
def film(pipeline, kit, kit_catalog):
    """A project titled in Hebrew, with a scene of one narrated shot and the film, all made; its ID, which is a few
    digits of a hash, and nothing a test should count on."""
    project_id = kit_project(pipeline, "לילה")
    script = script_dict(shots=[shot("The town at dawn", location="town", line="Nobody expected him back.")])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    produce(pipeline, project_id, pipeline.new_scene(project_id))
    for action in pipeline.film_actions(project_id):
        pipeline.run_target(project_id, None, action)
    return project_id


def names(response):
    """The names a download's header gives: the plain one, and the one in any script (None without one)."""
    plain, _, encoded = response.headers["content-disposition"].partition("; filename*=utf-8''")
    return plain.removeprefix('attachment; filename="').removesuffix('"'), unquote(encoded) if encoded else None


def test_a_hebrew_titled_projects_downloads_are_named_after_its_title(client, pipeline, film):
    scene, download = f"/projects/{film}/scenes/1", {"download": True}

    video = client.get(scene + "/slots/assembly/file", params=download)
    assert names(video) == (f"{film}-scene-1.mp4", "לילה-scene-1.mp4")
    # The header holds plain letters alone: the title goes percent-encoded, after the name in IDs.
    assert video.headers["content-disposition"] == (
        f"attachment; filename=\"{film}-scene-1.mp4\"; filename*=utf-8''%D7%9C%D7%99%D7%9C%D7%94-scene-1.mp4"
    )
    assert video.content == pipeline.read_take(film, 1, "assembly")
    assert video.headers["content-type"] == "video/mp4"
    assert names(client.get(scene + "/slots/subtitles/file", params=download)) == (
        f"{film}-scene-1.vtt", "לילה-scene-1.vtt"
    )
    # Converted captions, which are sent from memory rather than from a file, say their name the same way.
    srt = client.get(scene + "/slots/subtitles/file", params={**download, "format": "srt"})
    assert srt.headers["content-disposition"] == (
        f"attachment; filename=\"{film}-scene-1.srt\"; filename*=utf-8''%D7%9C%D7%99%D7%9C%D7%94-scene-1.srt"
    )
    voice = client.get(scene + "/slots/voice/file", params={**download, "shot": "shot_01"})
    assert names(voice) == (f"{film}-scene-1-shot_01-voice.mp3", "לילה-scene-1-shot_01-voice.mp3")

    # The whole film's.
    slots = f"/projects/{film}/slots"
    assert names(client.get(slots + "/film/file", params=download)) == (f"{film}.mp4", "לילה.mp4")
    assert names(client.get(slots + "/film_subtitles/file", params=download)) == (f"{film}.vtt", "לילה.vtt")
    srt = client.get(slots + "/film_subtitles/file", params={**download, "format": "srt"})
    assert (names(srt), srt.text[:2]) == ((f"{film}.srt", "לילה.srt"), "1\n")

    # Played rather than saved without download.
    assert "content-disposition" not in client.get(scene + "/slots/assembly/file").headers
    assert "content-disposition" not in client.get(slots + "/film_subtitles/file", params={"format": "srt"}).headers


def test_a_download_follows_the_title_as_it_is_now(client, film):
    def saved(title):
        assert client.patch(f"/projects/{film}", json={"title": title}).status_code == 200
        return client.get(f"/projects/{film}/slots/film_subtitles/file", params={"download": True, "format": "srt"})

    assert names(saved('לילה/דנה: "לילה"?')) == (f"{film}.srt", "לילה דנה 'לילה'.srt")
    plain, long = names(saved("ל" * 300))
    assert (plain, long) == (f"{film}.srt", "ל" * ((MAX_NAME_BYTES - len(".srt")) // 2) + ".srt")
    # A title that an ID can say, or that says nothing, leaves the one name there was: the ID the project has, even
    # though it's a hash's digits.
    for title in ("!!!", "Night Signal"):
        assert saved(title).headers["content-disposition"] == f'attachment; filename="{film}.srt"'
