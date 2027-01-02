"""End cards: a project's graphics (logos, cards), and a scene ending on one, drawn over the end of its picture and
held after it."""

import json
from datetime import timedelta

import av
import numpy as np
import pytest
from conftest import produce, script_dict, shot, states
from test_assembly import RED, audio_of, color_at, mock_clip, near, tone
from test_uploads import sideways_jpeg

from server.clients.mock_client.mock_mp4 import mp4_shape
from server.constants.ai_platforms import ModelType
from server.production import graphics as graphics_module
from server.production.assembly import CARD_MARGIN, SAMPLE_RATE, Bed, Card, Clip, assemble
from server.production.graphics import read_graphic
from server.production.models import Edge, Editing, EndCard
from server.production.steps.assembly_step import AssemblyStep
from server.production.target import Target

BLUE, GREY = (40, 40, 200), (230, 230, 230)
# The left and right of the top row: the mock clips' moving square never gets there.
LEFT, RIGHT = (4, 4), (155, 4)


def image(width: int, height: int, rgba, codec: str = "png") -> bytes:
    """An image of one colour, by PyAV: a PNG (RGBA), or a JPEG (its colour without the alpha)."""
    pixels = np.zeros((height, width, 4), dtype=np.uint8)
    pixels[:] = rgba
    return _encoded(pixels, codec)


def half_logo(width: int = 160, height: int = 90) -> bytes:
    """A PNG whose left half is opaque blue and whose right half is transparent (red, unseen)."""
    pixels = np.zeros((height, width, 4), dtype=np.uint8)
    pixels[:, : width // 2] = (*BLUE, 255)
    pixels[:, width // 2 :] = (255, 0, 0, 0)
    return _encoded(pixels, "png")


def _encoded(pixels: np.ndarray, codec: str) -> bytes:
    context = av.CodecContext.create(codec if codec == "png" else "mjpeg", "w")
    context.height, context.width = pixels.shape[:2]
    if codec == "png":
        context.pix_fmt = "rgba"
        frame = av.VideoFrame.from_ndarray(pixels, format="rgba")
    else:
        context.pix_fmt = "yuvj420p"
        frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(pixels[..., :3]), format="rgb24").reformat(
            format="yuvj420p"
        )
    packets = context.encode(frame) + context.encode(None)
    return b"".join(bytes(packet) for packet in packets)


@pytest.fixture
def files(tmp_path):
    """Writes test files and returns their paths."""

    def write(name, data):
        path = tmp_path / name
        path.write_bytes(data)
        return path

    return write


# Drawing the card


def test_a_card_held_after_the_picture_shows_over_its_background(files):
    red = mock_clip(files, "red.mp4", RED, 2)
    card = Card(files("logo.png", half_logo()), start=2, end=4, background=GREY)
    scene = assemble([Clip(red, 2)], [], [], [], seconds=4, card=card)

    assert mp4_shape(scene) == (4.0, 160, 90)
    assert near(color_at(scene, 1, *LEFT), RED)
    assert near(color_at(scene, 1, *RIGHT), RED)
    # The opaque half shows the card; the transparent half shows its background, not the red under it.
    assert near(color_at(scene, 3, *LEFT), BLUE)
    assert near(color_at(scene, 3, *RIGHT), GREY)


def test_a_card_over_the_picture_shows_it_through_its_transparency(files):
    red = mock_clip(files, "red.mp4", RED, 4)
    card = Card(files("logo.png", half_logo()), start=2, end=4, background=GREY)
    scene = assemble([Clip(red, 4)], [], [], [], seconds=4, card=card)

    assert near(color_at(scene, 1, *LEFT), RED)
    assert near(color_at(scene, 3, *LEFT), BLUE)
    assert near(color_at(scene, 3, *RIGHT), RED)


def test_a_card_fades_in_and_out_to_black(files):
    red = mock_clip(files, "red.mp4", RED, 2)
    card = Card(files("logo.png", half_logo()), start=1, end=4, fade_in=1, fade_out=1, background=GREY)
    scene = assemble([Clip(red, 2)], [], [], [], seconds=5, card=card)

    # The mock clips have 8 frames a second: 1.5 s is frame 12, 4.5 frames into the fade in of 8.
    share = 4.5 / 8
    assert near(color_at(scene, 1.5, *LEFT), tuple(r * (1 - share) + b * share for r, b in zip(RED, BLUE, strict=True)))
    assert near(color_at(scene, 2.5, *LEFT), BLUE)
    # Darker through its fade out, and black after it.
    assert 40 < color_at(scene, 3.5, *RIGHT)[0] < 200
    assert near(color_at(scene, 4.5, *RIGHT), (0, 0, 0))


def test_the_last_clip_fades_out_to_the_cards_background(files):
    red = mock_clip(files, "red.mp4", RED, 2)
    card = Card(files("logo.png", half_logo()), start=2, end=4, background=GREY)
    scene = assemble([Clip(red, 2, fade_out=1)], [], [], [], seconds=4, card=card)

    # Halfway through the fade, half red and half grey, rather than half black.
    middle = color_at(scene, 1.5, *RIGHT)
    assert near(middle, tuple((r + g) / 2 for r, g in zip(RED, GREY, strict=True)), tolerance=30)


def test_a_card_only_over_the_picture_leaves_its_fade_out_to_black(files):
    red = mock_clip(files, "red.mp4", RED, 2)
    card = Card(files("logo.png", half_logo()), start=1, end=2, background=GREY)
    scene = assemble([Clip(red, 2, fade_out=1)], [], [], [], seconds=3, card=card)

    assert color_at(scene, 1.9, *RIGHT)[1] < 40
    assert near(color_at(scene, 2.5, *RIGHT), (0, 0, 0))


def test_a_smaller_card_sits_at_its_position_within_the_margin(files):
    red = mock_clip(files, "red.mp4", RED, 3)
    logo = files("logo.png", image(40, 40, (*BLUE, 255)))
    card = Card(logo, start=0, end=3, size=0.5, position="top_right")
    scene = assemble([Clip(red, 3)], [], [], [], card=card)

    # Fitted into half the frame (80 by 45), so 44 pixels square, against the top and the right, 4 pixels in.
    margin = round(CARD_MARGIN * 90) // 2 * 2
    assert margin == 4
    assert near(color_at(scene, 1, 160 - margin - 2, margin + 2), BLUE)
    assert near(color_at(scene, 1, 160 - margin - 42, margin + 42), BLUE)
    assert near(color_at(scene, 1, 160 - 2, 2), RED)
    assert near(color_at(scene, 1, 160 - margin - 50, margin + 2), RED)


def test_the_beds_play_under_a_card_held_after_the_picture(files):
    red = mock_clip(files, "red.mp4", RED, 2)
    bed = Bed(files("music.wav", tone(4)), 0, loop=False, ducked=False)
    card = Card(files("logo.png", half_logo()), start=2, end=4)
    scene = assemble([Clip(red, 2)], [], [bed], [], seconds=5, card=card)

    sound = audio_of(scene)
    assert np.abs(sound[:, round(3.0 * SAMPLE_RATE) : round(3.8 * SAMPLE_RATE)]).max() > 0.1
    assert np.abs(sound[:, round(4.1 * SAMPLE_RATE) :]).max() < 0.01


# Graphics


def test_graphics_are_kept_as_pngs_with_their_size():
    png = half_logo(60, 40)
    assert read_graphic(png) == (png, 60, 40)
    converted, width, height = read_graphic(image(30, 20, (*BLUE, 255), codec="jpeg"))
    assert converted.startswith(b"\x89PNG") and (width, height) == (30, 20)
    # One stored on its side is turned upright, and its size is what it's shown at.
    assert read_graphic(sideways_jpeg())[1:] == (32, 64)


def test_graphics_must_be_images_and_not_too_large(monkeypatch):
    with pytest.raises(ValueError, match="PNG, JPEG or WebP"):
        read_graphic(b"not an image")
    with pytest.raises(ValueError, match="can't be read"):
        read_graphic(b"\x89PNG broken")
    monkeypatch.setattr(graphics_module, "MAX_GRAPHIC_BYTES", 10)
    with pytest.raises(ValueError, match="at most"):
        read_graphic(half_logo())


def test_graphics_are_saved_with_the_project(pipeline, project_id, store):
    graphic = pipeline.add_graphic(project_id, "Fizz Logo", half_logo(60, 40))

    assert (graphic.id, graphic.name, graphic.width, graphic.height) == ("fizz_logo", "Fizz Logo", 60, 40)
    assert graphic.media_key.startswith(f"{project_id}/graphics/fizz_logo/") and graphic.media_key.endswith(".png")
    assert pipeline.graphic_path(project_id, "fizz_logo").read_bytes() == half_logo(60, 40)
    assert pipeline.load_project(project_id).graphics == [graphic]
    assert graphic.media_key not in store.orphaned_media(min_age=timedelta(0))
    pipeline.rename_graphic(project_id, "fizz_logo", "Logo")
    assert pipeline.load_project(project_id).graphic("fizz_logo").name == "Logo"
    # Its old name is free again, though its ID isn't.
    assert pipeline.add_graphic(project_id, "Fizz Logo", half_logo()).id == "fizz_logo_2"
    with pytest.raises(ValueError, match="Graphic 'Logo' already exists"):
        pipeline.add_graphic(project_id, "logo", half_logo())


def test_replacing_and_deleting_a_graphic_replaces_and_deletes_its_file(pipeline, project_id):
    old = pipeline.add_graphic(project_id, "Logo", half_logo(60, 40))
    old_path = pipeline.graphic_path(project_id, "logo")

    new = pipeline.replace_graphic_file(project_id, "logo", half_logo(80, 40))

    assert (new.id, new.width) == ("logo", 80)
    assert new.content_hash != old.content_hash
    assert not old_path.exists()
    new_path = pipeline.graphic_path(project_id, "logo")
    pipeline.delete_graphic(project_id, "logo")
    assert not new_path.exists()
    assert pipeline.load_project(project_id).graphics == []


def test_api_graphics(client, project_id):
    created = client.post(f"/projects/{project_id}/graphics", data={"name": "Logo"},
                          files={"file": ("logo.png", half_logo(60, 40))})
    assert created.status_code == 201
    assert (created.json()["id"], created.json()["width"]) == ("logo", 60)
    served = client.get(f"/projects/{project_id}/graphics/logo/file")
    assert (served.content, served.headers["content-type"]) == (half_logo(60, 40), "image/png")
    assert client.get(f"/projects/{project_id}").json()["graphics"][0]["name"] == "Logo"
    assert client.patch(f"/projects/{project_id}/graphics/logo", json={"name": "Brand"}).json()["name"] == "Brand"
    replaced = client.put(f"/projects/{project_id}/graphics/logo/file", files={"file": ("l.png", half_logo(80, 40))})
    assert replaced.json()["width"] == 80
    bad = client.post(f"/projects/{project_id}/graphics", data={"name": "Bad"}, files={"file": ("x.png", b"nope")})
    assert bad.status_code == 400
    assert client.delete(f"/projects/{project_id}/graphics/logo").status_code == 204
    assert client.get(f"/projects/{project_id}/graphics/logo/file").status_code == 404
    rules = client.get("/project-rules").json()
    assert (rules["max_end_card_seconds"], rules["card_margin"], rules["card_positions"][4]) == (10, 0.05, "center")


# A scene's end card

# Kit voices last 3 s and kit clips 4 s, so the scene's picture runs 8 s.
SCENE = script_dict(
    shots=[
        shot("Rain hits the square", location="town", line="Nobody expected him back."),
        shot("An empty street", location="town"),
    ],
    music_needed=True,
)


@pytest.fixture
def scene(pipeline, project_id, kit):
    """A scene made from SCENE, put together, and a logo in its project."""
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(SCENE)
    number = pipeline.new_scene(project_id)
    produce(pipeline, project_id, number, marked=True)
    pipeline.add_graphic(project_id, "Logo", half_logo())
    return number


def with_card(**card) -> Editing:
    return Editing(end_card=EndCard(graphic="logo", **card))


def assembly_state(pipeline, project_id, scene):
    return states(pipeline, project_id, scene, "assembly")[("assembly", None)]


def test_a_scene_ends_on_its_card(pipeline, project_id, scene):
    pipeline.edit_scene(project_id, scene, with_card(over_seconds=1, after_seconds=2, background="#e6e6e6"))

    # Only the scene goes out of date: the captions don't depend on its length.
    assert assembly_state(pipeline, project_id, scene) == "stale"
    assert states(pipeline, project_id, scene, "subtitles") == {("subtitles", None): "done"}
    timeline = pipeline.timeline(project_id, scene)
    assert (timeline.picture_end, timeline.card_start, timeline.card_end, timeline.seconds) == (8, 7, 10, 10)
    # The music plays on under the card.
    assert (timeline.music.place.end, timeline.music.place.fade_out) == (10, 1.0)
    pipeline.run(project_id, scene, "assembly")
    data = pipeline.read_take(project_id, scene, "assembly")
    assert mp4_shape(data) == (10.0, 160, 90)
    assert near(color_at(data, 7.5, *LEFT), BLUE)
    assert near(color_at(data, 9, *RIGHT), GREY)


def test_a_card_with_a_fade_out_of_its_own_fades_the_music_with_it(pipeline, project_id, scene):
    pipeline.edit_scene(project_id, scene, with_card(after_seconds=3, fade_out_seconds=2))
    place = pipeline.timeline(project_id, scene).music.place
    assert (place.end, place.fade_out) == (11, 2)


def test_black_after_the_scene_comes_after_its_card(pipeline, project_id, scene):
    editing = with_card(after_seconds=2).model_copy(update={"ending": Edge(fade_seconds=1, black_seconds=1.5)})
    pipeline.edit_scene(project_id, scene, editing)
    timeline = pipeline.timeline(project_id, scene)
    assert (timeline.card_end, timeline.seconds) == (10, 11.5)


def test_changing_the_card_or_its_graphic_makes_the_scene_stale(pipeline, project_id, scene):
    pipeline.edit_scene(project_id, scene, with_card())
    pipeline.run(project_id, scene, "assembly")
    assert assembly_state(pipeline, project_id, scene) == "done"

    pipeline.replace_graphic_file(project_id, "logo", half_logo(80, 40))
    assert assembly_state(pipeline, project_id, scene) == "stale"
    pipeline.run(project_id, scene, "assembly")
    pipeline.edit_scene(project_id, scene, with_card(position="bottom"))
    assert assembly_state(pipeline, project_id, scene) == "stale"


def test_the_card_is_in_the_plan_only_when_the_scene_has_one(pipeline, project_id, scene):
    def params():
        ctx = pipeline._context(project_id, scene)
        return AssemblyStep().plan(ctx, Target.for_scene(scene)).params

    assert "end_card" not in params()
    pipeline.edit_scene(project_id, scene, with_card(over_seconds=1, after_seconds=2))
    graphic = pipeline.load_project(project_id).graphic("logo")
    assert params()["end_card"] == {
        "graphic": "logo", "graphic_hash": graphic.content_hash, "start": 7, "end": 10, "fade_in": 0.5,
        "fade_out": 0, "size": 1, "position": "center", "background": "#000000",
    }
    assert params()["seconds"] == 10


@pytest.mark.parametrize(("card", "problem"), [
    ({"graphic": "missing"}, "The end card's graphic 'missing' isn't in the film"),
    ({"after_seconds": 0}, "The end card isn't shown"),
    ({"over_seconds": 5}, "comes in 5s before the picture ends, but Shot 2, the last shot, plays 4s"),
    ({"after_seconds": 1, "fade_in_seconds": 1, "fade_out_seconds": 0.5}, "but it's shown for 1s"),
])
def test_a_card_that_doesnt_fit_is_refused(pipeline, project_id, scene, card, problem):
    editing = Editing(end_card=EndCard.model_validate({"graphic": "logo", **card}))
    with pytest.raises(ValueError, match=problem):
        pipeline.edit_scene(project_id, scene, editing)
    assert pipeline.load_scene(project_id, scene).editing.end_card is None


def test_deleting_the_cards_graphic_keeps_the_scene_from_being_put_together(pipeline, project_id, scene):
    pipeline.edit_scene(project_id, scene, with_card())
    pipeline.delete_graphic(project_id, "logo")
    assert pipeline.timeline(project_id, scene).problems == [
        "The end card's graphic 'logo' isn't in the film; choose another, or remove the card"
    ]


def test_end_card_colours_are_checked():
    with pytest.raises(ValueError):
        EndCard(graphic="logo", background="white")
    with pytest.raises(ValueError):
        EndCard(graphic="logo", after_seconds=11)

