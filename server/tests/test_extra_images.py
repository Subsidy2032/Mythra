import json
from datetime import timedelta

import pytest
from conftest import kit_png, script_dict, shot, states

from server.constants.ai_platforms import Model, ModelType
from server.production.pipeline import StepFailedError, StepNotReadyError
from server.production.steps.reference_image_step import DESCRIPTION_FIRST, DESCRIPTION_FIRST_STYLED, drawn_with_main
from server.production.steps.shot_prompt import ONE_PICTURE, before_one_picture
from server.production.suggestions import SuggestionRequest
from server.production.target import Action, Target


@pytest.fixture
def hero(pipeline, project_id):
    """A character with a side view besides the main image."""
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    pipeline.add_extra_image(project_id, "character", "hero", "Side view")
    return "hero"


def scene_with(pipeline, project_id, kit, *shots) -> int:
    """A scene whose script is these shots, with the bible as it is."""
    script = script_dict(list(shots), new_characters=[], new_locations=[])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    return scene


def image_prompts(kit):
    return [request.prompt for request in kit.calls_of(ModelType.IMAGE)]


# The bible


def test_extra_images_are_added_with_a_label_and_an_id(pipeline, project_id, hero):
    back = pipeline.add_extra_image(project_id, "character", hero, " Back ", image_id="rear")

    assert (back.id, back.label) == ("rear", "Back")
    images = pipeline.load_project(project_id).character(hero).extra_images
    assert [(image.id, image.label) for image in images] == [("side_view", "Side view"), ("rear", "Back")]
    assert pipeline.update_extra_image(project_id, "character", hero, "rear", "From behind").label == "From behind"


def test_extra_images_can_be_described_in_full(pipeline, project_id, hero):
    hooded = pipeline.add_extra_image(project_id, "character", hero, "Hooded", description=" A traveller, hood up ")
    assert (hooded.label, hooded.description) == ("Hooded", "A traveller, hood up")
    assert pipeline.load_project(project_id).character(hero).extra_image("side_view").description == ""

    # Each is changed on its own; what's left out stays as it was.
    pipeline.update_extra_image(project_id, "character", hero, "hooded", description="A traveller, soaked")
    pipeline.update_extra_image(project_id, "character", hero, "hooded", "Soaked")
    image = pipeline.load_project(project_id).character(hero).extra_image("hooded")
    assert (image.label, image.description) == ("Soaked", "A traveller, soaked")
    pipeline.update_extra_image(project_id, "character", hero, "hooded", description="")
    assert pipeline.load_project(project_id).character(hero).extra_image("hooded").description == ""


@pytest.mark.parametrize(("label", "image_id", "error"), [
    ("side-view", None, "Image 'Side view' already exists"),
    ("Main", None, "Image 'main' already exists"),
    ("Profile", "side_view", "already has an image 'side_view'"),
    ("  ", None, "needs a label"),
])
def test_extra_images_need_a_label_and_a_new_id(pipeline, project_id, hero, label, image_id, error):
    with pytest.raises(ValueError, match=error):
        pipeline.add_extra_image(project_id, "character", hero, label, image_id=image_id)


def test_each_image_has_its_own_takes(pipeline, project_id, kit, hero):
    pipeline.generate_asset(project_id, "character", hero)
    pipeline.generate_asset(project_id, "character", hero, image="side_view")
    pipeline.upload_asset(project_id, "character", hero, kit_png("side"), image="side_view")

    assert image_prompts(kit) == [
        "Character reference of Hero: A tired traveller. Full body, neutral pose, plain background."
        f"{DESCRIPTION_FIRST}\n{ONE_PICTURE}",
        f"{drawn_with_main('Hero', False)}Character reference of Hero: A tired traveller. Showing: Side view. Full"
        f" body, neutral pose, plain background.{DESCRIPTION_FIRST}\n{ONE_PICTURE}",
    ]
    assert len(pipeline.asset_slot(project_id, "character", hero).takes) == 1
    side = pipeline.asset_slot(project_id, "character", hero, image="side_view")
    assert [take.source for take in side.takes] == ["generated", "uploaded"]
    assert side.takes[0].media_key.startswith(f"{project_id}/assets/character/hero/reference_image/side_view/")
    assert pipeline.asset_take_path(project_id, "character", hero, image="side_view").read_bytes() == kit_png("side")


def test_a_described_image_is_drawn_from_its_own_description(pipeline, project_id, kit, hero):
    pipeline.add_location(project_id, "Office", "A counter under a lamp, a rainy window behind it")
    pipeline.add_extra_image(project_id, "location", "office", "Customer side", description="A glass door, a bench")
    pipeline.add_extra_image(project_id, "character", hero, "Hooded", description="A tired traveller, hood up")

    pipeline.generate_asset(project_id, "location", "office", image="customer_side")
    pipeline.upload_asset(project_id, "character", hero, kit_png("main"))
    pipeline.generate_asset(project_id, "character", hero, image="hooded")

    # The hooded hero keeps the face, not the clothes, which the description says.
    assert image_prompts(kit) == [
        "Reference image of Office, Customer side: A glass door, a bench. No people. Style: Muted film look"
        f"{DESCRIPTION_FIRST_STYLED}\n{ONE_PICTURE}",
        f"{drawn_with_main('Hero', True)}Character reference of Hero, Hooded: A tired traveller, hood up. Full body,"
        f" neutral pose, plain background.{DESCRIPTION_FIRST}\n{ONE_PICTURE}",
    ]
    assert "and age, in a new reference image" in image_prompts(kit)[1]


def test_what_the_description_asks_of_the_picture_comes_before_a_locations_style(pipeline, project_id, kit):
    pipeline.add_location(project_id, "Office", "A counter under a lamp, drawn in pencil")
    pipeline.generate_asset(project_id, "location", "office")
    [request] = kit.calls_of(ModelType.IMAGE)
    assert request.prompt.endswith(
        f"Style: Muted film look Where the description says how the picture should be (its background, pose, "
        f"framing or look), follow it over the rest of this, the style included.\n{ONE_PICTURE}"
    )

    # An image made before it said so is as current as one made since.
    step, ctx, target, plan = planned(pipeline, project_id, "location", "office")
    [before] = step.older_plans(ctx, target, plan)
    assert before.hash_basis == before_one_picture(plan.prompt).removesuffix(DESCRIPTION_FIRST_STYLED)
    assert before.hash_basis.endswith("Style: Muted film look")


def planned(pipeline, project_id, kind, asset_id, image=None):
    """The reference image step, with what it plans for an entry's image."""
    ctx = pipeline._context(project_id)
    step = ctx.workflow.step("reference_image")
    target = Target.for_asset(kind, asset_id, image)
    return step, ctx, target, ctx.plan(step, target)


def test_a_new_style_leaves_characters_and_props_images_as_they_are(pipeline, project_id, kit, hero):
    pipeline.add_prop(project_id, "Box", "A cardboard box")
    pipeline.add_location(project_id, "Office", "A counter under a lamp")
    entries = [("character", hero), ("prop", "box"), ("location", "office")]
    for kind, asset_id in entries:
        pipeline.generate_asset(project_id, kind, asset_id)
    assert ["Style:" in prompt for prompt in image_prompts(kit)] == [False, False, True]

    pipeline.update_project(project_id, style="Pastel cartoon")

    assert [pipeline.asset_status(project_id, *entry).state for entry in entries] == ["done", "done", "stale"]


def test_images_made_when_characters_were_told_the_style_stay_as_they_are(pipeline, project_id, hero):
    pipeline.upload_asset(project_id, "character", hero, kit_png("main"))
    words = "Character reference of Hero: A tired traveller. Full body, neutral pose, plain background."
    side = words.replace("traveller.", "traveller. Showing: Side view.")
    style = " Style: Muted film look"

    step, ctx, target, plan = planned(pipeline, project_id, "character", hero)
    assert [older.hash_basis for older in step.older_plans(ctx, target, plan)] == [
        f"{words}{style}{DESCRIPTION_FIRST_STYLED}", words, f"{words}{style}",
    ]
    step, ctx, target, plan = planned(pipeline, project_id, "character", hero, "side_view")
    older = [(bool(each.files), each.hash_basis) for each in step.older_plans(ctx, target, plan)]
    main = drawn_with_main("Hero", False)
    assert older == [
        (True, f"{main}{side}{style}{DESCRIPTION_FIRST_STYLED}"),
        (False, f"{main}{side}{DESCRIPTION_FIRST}"),
        (False, f"{main}{side}{style}{DESCRIPTION_FIRST_STYLED}"),
        (False, f"{side}{DESCRIPTION_FIRST}"),
        (False, f"{side}{style}{DESCRIPTION_FIRST_STYLED}"),
        (False, side),
        (False, f"{side}{style}"),
    ]


def test_a_new_description_makes_only_its_image_stale(pipeline, project_id, kit, hero):
    pipeline.generate_asset(project_id, "character", hero)
    pipeline.generate_asset(project_id, "character", hero, image="side_view")

    pipeline.update_extra_image(project_id, "character", hero, "side_view", description="A tired traveller, in profile")

    assert pipeline.asset_status(project_id, "character", hero, image="side_view").state == "stale"
    assert pipeline.asset_status(project_id, "character", hero).state == "done"


def test_relabelling_an_image_makes_only_it_stale(pipeline, project_id, kit, hero):
    pipeline.generate_asset(project_id, "character", hero)
    pipeline.generate_asset(project_id, "character", hero, image="side_view")

    pipeline.update_extra_image(project_id, "character", hero, "side_view", "Profile")

    assert pipeline.asset_status(project_id, "character", hero, image="side_view").state == "stale"
    assert pipeline.asset_status(project_id, "character", hero).state == "done"


def test_a_characters_extra_image_is_drawn_with_the_main_image(pipeline, project_id, kit, hero):
    status = pipeline.asset_status(project_id, "character", hero, image="side_view")
    assert not status.ready and status.waits_for == [Action("reference_image", Target.for_asset("character", hero))]
    with pytest.raises(StepNotReadyError, match="can't run yet"):
        pipeline.generate_asset(project_id, "character", hero, image="side_view")

    pipeline.upload_asset(project_id, "character", hero, kit_png("main"))
    pipeline.generate_asset(project_id, "character", hero, image="side_view")
    [request] = kit.calls_of(ModelType.IMAGE)
    assert request.reference_images == (kit_png("main"),)
    assert request.prompt.startswith("Image 1 is the main reference image of Hero. Keep them the same person")
    assert pipeline.asset_status(project_id, "character", hero, image="side_view").state == "done"

    # Another face puts it out of date.
    pipeline.upload_asset(project_id, "character", hero, kit_png("another main"))
    assert pipeline.asset_status(project_id, "character", hero, image="side_view").state == "stale"


def test_a_places_and_a_props_extra_images_are_drawn_from_words(pipeline, project_id, kit):
    pipeline.add_location(project_id, "Office", "A counter under a lamp")
    pipeline.add_extra_image(project_id, "location", "office", "Customer side")
    pipeline.add_prop(project_id, "Box", "A cardboard box")
    pipeline.add_extra_image(project_id, "prop", "box", "Opened")

    pipeline.generate_asset(project_id, "location", "office", image="customer_side")
    pipeline.generate_asset(project_id, "prop", "box", image="opened")
    assert [request.reference_images for request in kit.calls_of(ModelType.IMAGE)] == [(), ()]


def test_without_an_image_model_that_takes_one_its_drawn_from_words(pipeline, project_id, kit, store, hero):
    store.add_model(Model("kit", "kit-image-none", ModelType.IMAGE, aspect_ratios=("16:9", "1:1")))
    pipeline.set_model(project_id, "reference_image", "kit", "kit-image-none")
    pipeline.generate_asset(project_id, "character", hero, image="side_view")
    [request] = kit.calls_of(ModelType.IMAGE)
    assert request.prompt.startswith("Character reference of Hero") and request.reference_images == ()

    # Made then, it stays as it is once a model that takes one draws the main image.
    pipeline.set_model(project_id, "reference_image", "kit", "kit-image")
    pipeline.generate_asset(project_id, "character", hero)
    assert pipeline.asset_status(project_id, "character", hero, image="side_view").state == "done"


def test_an_image_uploaded_before_the_main_one_stays_as_it_is(pipeline, project_id, kit, hero):
    pipeline.upload_asset(project_id, "character", hero, kit_png("side"), image="side_view")
    pipeline.generate_asset(project_id, "character", hero)
    assert pipeline.asset_status(project_id, "character", hero, image="side_view").state == "done"


def test_unknown_images_are_refused(pipeline, project_id, hero):
    with pytest.raises(LookupError, match="Hero has no image 'back'"):
        pipeline.generate_asset(project_id, "character", hero, image="back")
    with pytest.raises(LookupError, match="has no image"):
        pipeline.update_extra_image(project_id, "character", hero, "back", "Back")


def test_must_match_props_images_are_all_uploaded(pipeline, project_id, kit):
    pipeline.add_prop(project_id, "Fizz", "A red can", must_match=True)
    pipeline.add_extra_image(project_id, "prop", "fizz", "Open can")

    with pytest.raises(ValueError, match="must match the real object"):
        pipeline.generate_asset(project_id, "prop", "fizz", image="open_can")
    pipeline.upload_asset(project_id, "prop", "fizz", kit_png("open"), image="open_can")
    assert pipeline.asset_status(project_id, "prop", "fizz", image="open_can").state == "done"


def test_deleting_an_image_deletes_its_takes(pipeline, project_id, store, hero):
    pipeline.upload_asset(project_id, "character", hero, kit_png("main"))
    pipeline.upload_asset(project_id, "character", hero, kit_png("side"), image="side_view")
    side = pipeline.asset_take_path(project_id, "character", hero, image="side_view")

    pipeline.delete_extra_image(project_id, "character", hero, "side_view")

    assert pipeline.load_project(project_id).character(hero).extra_images == []
    assert not side.exists()
    assert pipeline.asset_status(project_id, "character", hero).state == "done"
    with pytest.raises(LookupError, match="has no image 'side_view'"):
        pipeline.delete_extra_image(project_id, "character", hero, "side_view")


def test_extra_images_and_their_takes_are_not_orphans(pipeline, project_id, store, hero):
    pipeline.upload_asset(project_id, "character", hero, kit_png("side"), image="side_view")
    key = pipeline.asset_slot(project_id, "character", hero, image="side_view").takes[0].media_key
    assert key not in store.orphaned_media(min_age=timedelta(0))


# Shots


@pytest.fixture
def uploaded(pipeline, project_id, hero):
    """The hero's main image and side view, uploaded, so keyframe requests show which one they got."""
    pipeline.upload_asset(project_id, "character", hero, kit_png("main"))
    pipeline.upload_asset(project_id, "character", hero, kit_png("side"), image="side_view")


def keyframe_references(kit):
    return [request.reference_images for request in kit.calls_of(ModelType.IMAGE) if request.reference_images]


def test_shots_use_the_images_the_script_chose(pipeline, project_id, kit, hero, uploaded):
    scene = scene_with(
        pipeline, project_id, kit,
        shot("Hero in profile", characters=[hero], images={hero: ["side_view"]}),
        shot("Hero turns", characters=[hero], images={hero: ["main", "side_view"]}),
        shot("Hero waits", characters=[hero]),
    )

    pipeline.run(project_id, scene, "keyframe")

    assert keyframe_references(kit) == [(kit_png("side"),), (kit_png("main"), kit_png("side")), (kit_png("main"),)]


def test_one_entrys_images_dont_crowd_out_another(pipeline, project_id, kit, hero, uploaded):
    pipeline.add_character(project_id, "Guide", "An old guide")
    pipeline.upload_asset(project_id, "character", "guide", kit_png("guide"))
    scene = scene_with(
        pipeline, project_id, kit,
        shot("Hero turns to the guide", characters=[hero, "guide"], images={hero: ["main", "side_view"]}),
    )

    for step in ("voice", "keyframe", "video"):
        pipeline.run(project_id, scene, step)

    [keyframe] = kit.calls_of(ModelType.IMAGE)
    assert keyframe.reference_images == (kit_png("main"), kit_png("side"), kit_png("guide"))
    assert keyframe.prompt.endswith(
        f"\nReference images, in order:\n1. Hero\n2. Hero, Side view\n3. Guide\n{ONE_PICTURE}"
    )
    # The kit video model takes two: the guide's only image goes in before the hero's second.
    [video] = kit.calls_of(ModelType.VIDEO)
    assert video.reference_images == (kit_png("main"), kit_png("guide"))
    assert video.prompt.endswith("\nReference images, in order:\n1. Hero\n2. Guide")


def test_shots_describe_what_their_chosen_images_show(pipeline, project_id, kit, hero):
    pipeline.update_extra_image(project_id, "character", hero, "side_view", description="A tired traveller in profile")
    pipeline.add_extra_image(project_id, "character", hero, "Back")
    for image in (None, "side_view", "back"):
        pipeline.upload_asset(project_id, "character", hero, kit_png("image"), image=image)
    scene = scene_with(
        pipeline, project_id, kit,
        shot("Hero in profile", characters=[hero], images={hero: ["side_view"]}),
        shot("Hero turns", characters=[hero], images={hero: ["main", "side_view"]}),
        # The main image and one without a description of its own: the hero's description, once.
        shot("Hero leaves", characters=[hero], images={hero: ["main", "back"]}),
    )

    pipeline.run(project_id, scene, "keyframe")

    described = [prompt.split("\n")[1] for prompt in image_prompts(kit)]
    assert described == [
        "Hero: Side view: A tired traveller in profile",
        "Hero: A tired traveller. Side view: A tired traveller in profile.",
        "Hero: A tired traveller",
    ]


def test_a_new_description_makes_the_shots_that_chose_its_image_stale(pipeline, project_id, kit, hero, uploaded):
    scene = scene_with(
        pipeline, project_id, kit,
        shot("Hero in profile", characters=[hero], images={hero: ["side_view"]}),
        shot("Hero waits", characters=[hero]),
    )
    pipeline.run(project_id, scene, "keyframe")

    pipeline.update_extra_image(project_id, "character", hero, "side_view", description="A tired traveller in profile")

    assert states(pipeline, project_id, scene, "keyframe") == {
        ("keyframe", "shot_01"): "stale", ("keyframe", "shot_02"): "done",
    }


def test_scripts_whose_shots_chose_a_deleted_image_go_stale(pipeline, project_id, kit, hero, uploaded):
    profile = shot("Hero in profile", characters=[hero], images={hero: ["side_view"]})
    scene = scene_with(pipeline, project_id, kit, profile)
    pipeline.run(project_id, scene, "keyframe")

    pipeline.delete_extra_image(project_id, "character", hero, "side_view")

    [script] = [status for status in pipeline.status(project_id, scene) if status.step == "script"]
    assert (script.state, script.message) == (
        "stale", "The script uses image 'side_view' of character 'hero', which was deleted",
    )
    # Its keyframe waits for the script to be redone.
    assert states(pipeline, project_id, scene, "keyframe") == {("keyframe", "shot_01"): "stale"}


def test_scene_runs_make_the_images_its_shots_use(pipeline, project_id, kit, hero):
    scene = scene_with(
        pipeline, project_id, kit,
        shot("Hero in profile", characters=[hero], images={hero: ["side_view"]}),
        shot("Hero turns", characters=[hero], images={hero: ["main", "side_view"]}),
    )

    # The side view is drawn with the main image, so the main image comes before it.
    images = [status.target for status in pipeline.status(project_id, scene) if status.step == "reference_image"]
    assert images == [Target.for_asset("character", hero), Target.for_asset("character", hero, "side_view")]


def test_a_new_image_makes_only_the_shots_that_use_it_stale(pipeline, project_id, kit, hero, uploaded):
    scene = scene_with(
        pipeline, project_id, kit,
        shot("Hero in profile", characters=[hero], images={hero: ["side_view"]}),
        shot("Hero waits", characters=[hero]),
    )
    pipeline.run(project_id, scene, "keyframe")

    pipeline.upload_asset(project_id, "character", hero, kit_png("new side"), image="side_view")

    assert states(pipeline, project_id, scene, "keyframe") == {
        ("keyframe", "shot_01"): "stale", ("keyframe", "shot_02"): "done",
    }


@pytest.mark.parametrize(("shots", "error"), [
    ([shot("Empty room", images={"hero": ["side_view"]})], "chooses images of 'hero', which isn't in the shot"),
    ([shot("Hero", characters=["hero"], images={"hero": ["back"]})], "image 'back' of 'hero', which has no such"),
])
def test_the_scripts_image_choices_are_checked(pipeline, project_id, kit, hero, shots, error):
    with pytest.raises(StepFailedError, match=error):
        scene_with(pipeline, project_id, kit, *shots)


def test_characters_the_script_adds_have_only_a_main_image(pipeline, project_id, kit):
    newcomer = {"id": "kid", "name": "Kid", "description": "A curious child"}
    script = script_dict([shot("Kid", characters=["kid"], images={"kid": ["main"]})], new_characters=[newcomer])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    pipeline.run(project_id, pipeline.new_scene(project_id), "script")

    script["shots"][0]["images"] = {"kid": ["side_view"]}
    with pytest.raises(StepFailedError, match="has no such image"):
        pipeline.run(project_id, pipeline.new_scene(project_id), "script")


def test_the_script_is_told_about_the_other_images(pipeline, project_id, kit, hero):
    scene_with(pipeline, project_id, kit, shot("Hero waits", characters=[hero]))

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert "- hero: Hero, A tired traveller (other images: side_view: Side view)\n" in prompt
    assert '"images": {' in prompt


def test_the_script_is_told_what_described_images_show(pipeline, project_id, kit, hero):
    pipeline.add_extra_image(project_id, "character", hero, "Hooded", description="A tired traveller, hood up")

    scene_with(pipeline, project_id, kit, shot("Hero waits", characters=[hero]))

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert (
        "- hero: Hero, A tired traveller (other images: side_view: Side view; hooded: Hooded, A tired traveller, "
        "hood up)\n"
    ) in prompt
    assert "An image listed with a description shows the entry as that says" in prompt


@pytest.mark.parametrize(("keyframe_model", "video_model", "rule"), [
    # The kit image model takes four, the kit video model two.
    ("kit-image", "kit-video", "Only 2 reference images are sure to reach a shot's pictures"),
    # A model that takes none doesn't count.
    ("kit-image", "kit-video-basic", "Only 4 reference images are sure to reach a shot's pictures"),
    ("kit-image-none", "kit-video-basic", "The image and video models take no reference images"),
])
def test_the_script_is_told_how_many_images_reach_a_shot(pipeline, project_id, kit, store, hero, keyframe_model,
                                                         video_model, rule):
    store.add_model(Model("kit", "kit-image-none", ModelType.IMAGE, aspect_ratios=("16:9",)))
    pipeline.set_model(project_id, "keyframe", "kit", keyframe_model)
    pipeline.set_model(project_id, "video", "kit", video_model)

    scene_with(pipeline, project_id, kit, shot("Hero waits", characters=[hero]))

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert rule in prompt


# Images the script asks for


BACK = {"kind": "character", "entry": "hero", "id": "back", "label": "Seen from behind"}


def test_a_script_can_ask_for_an_image_an_entry_hasnt_got(pipeline, project_id, kit, hero):
    other_side = {"kind": "location", "entry": "town", "id": "from_the_well", "label": "From the well",
                  "description": "The square seen from the well, the inn behind"}
    script = script_dict(
        [shot("Hero walks away", characters=[hero], location="town",
              images={hero: ["back"], "town": ["from_the_well"]}),
         shot("Hero waits", characters=[hero])],
        new_characters=[],
    ) | {"new_images": [BACK, other_side]}
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    # Added to the entries with the script, the town as the script brings it, and made for the shot that chose them.
    project = pipeline.load_project(project_id)
    assert [(image.id, image.label) for image in project.character(hero).extra_images] == [
        ("side_view", "Side view"), ("back", "Seen from behind"),
    ]
    assert project.location("town").extra_image("from_the_well").description == other_side["description"]
    images = [status.target for status in pipeline.status(project_id, scene) if status.step == "reference_image"]
    assert Target.for_asset("character", hero, "back") in images
    assert Target.for_asset("location", "town", "from_the_well") in images
    [prompt] = kit.calls_of(ModelType.TEXT)
    assert "ask for that image in new_images" in prompt and '"new_images": [' in prompt

    # Written again, it asks for the same image, which is the one the entry has now.
    pipeline.redo(project_id, scene, "script")
    assert [image.id for image in pipeline.load_project(project_id).character(hero).extra_images] == [
        "side_view", "back",
    ]


def test_a_script_change_can_ask_for_an_image(pipeline, project_id, kit, hero):
    scene = scene_with(pipeline, project_id, kit, shot("Hero waits", characters=[hero]))
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps({
        "shots": [{"number": 1, **shot("Hero walks away", characters=[hero], images={hero: ["back"]})}],
        "new_images": [BACK],
    })
    action = pipeline.change_action(project_id, scene, "script", 1, change="Show him from behind")
    pipeline.change_take(project_id, scene, action, take=1, change="Show him from behind")

    assert pipeline.load_project(project_id).character(hero).extra_image("back") is not None
    [prompt] = kit.calls_of(ModelType.TEXT)[1:]
    assert '"new_images": [' in prompt


@pytest.mark.parametrize(("asked", "error"), [
    (BACK | {"entry": "ghost"}, "an image of unknown character 'ghost'"),
    (BACK | {"id": "main"}, "called 'main'"),
    (BACK | {"label": " "}, "without saying what it shows"),
])
def test_the_images_a_script_asks_for_are_checked(pipeline, project_id, kit, hero, asked, error):
    script = script_dict([shot("Hero", characters=[hero])], new_characters=[]) | {"new_images": [asked]}
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    with pytest.raises(StepFailedError, match=error):
        pipeline.run(project_id, pipeline.new_scene(project_id), "script")
    assert pipeline.load_project(project_id).character(hero).extra_image("back") is None


def test_a_script_cant_ask_for_an_image_twice_or_of_a_must_match_prop(pipeline, project_id, kit, hero):
    pipeline.add_prop(project_id, "Fizz", "A red can", must_match=True)
    for asked, error in [
        ([BACK, BACK], "image 'back' of 'hero' twice"),
        ([{"kind": "prop", "entry": "fizz", "id": "open", "label": "Opened"}], "Fizz, which must match exactly"),
    ]:
        script = script_dict([shot("Hero", characters=[hero])], new_characters=[]) | {"new_images": asked}
        kit.handlers[ModelType.TEXT] = lambda prompt, script=script: json.dumps(script)
        with pytest.raises(StepFailedError, match=error):
            pipeline.run(project_id, pipeline.new_scene(project_id), "script")


def test_a_script_isnt_told_to_ask_for_images_no_model_takes(pipeline, project_id, kit, store, hero):
    store.add_model(Model("kit", "kit-image-none", ModelType.IMAGE, aspect_ratios=("16:9",)))
    pipeline.set_model(project_id, "keyframe", "kit", "kit-image-none")
    pipeline.set_model(project_id, "video", "kit", "kit-video-basic")

    scene_with(pipeline, project_id, kit, shot("Hero waits", characters=[hero]))

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert "new_images" not in prompt


# Suggestions


def test_suggested_images_can_show_an_extra_images_label(pipeline, project_id, kit):
    draft = {"style": "Noir", "characters": [{"name": "Hero", "description": "Tired"}]}
    request = SuggestionRequest.model_validate({
        "field": "image", "draft": draft, "entry": {"kind": "character", "index": 0}, "image_label": "Side view",
        "project_id": project_id,
    })

    pipeline.suggest(request)

    assert "Hero: Tired. Showing: Side view." in image_prompts(kit)[0]
    with pytest.raises(ValueError, match="only for images"):
        SuggestionRequest.model_validate({"field": "title", "draft": draft, "image_label": "Side view"})


def test_suggested_images_can_show_an_extra_images_description(pipeline, project_id, kit):
    draft = {"style": "Noir", "locations": [{"name": "Office", "description": "A counter under a lamp"}]}
    request = SuggestionRequest.model_validate({
        "field": "image", "draft": draft, "entry": {"kind": "location", "index": 0}, "image_label": "Back room",
        "image_description": " Endless shelves under hanging lamps ", "project_id": project_id,
    })

    pipeline.suggest(request)

    [prompt] = image_prompts(kit)
    assert prompt.startswith("Reference image of Office, Back room: Endless shelves under hanging lamps. No people.")
    with pytest.raises(ValueError, match="only for images"):
        SuggestionRequest.model_validate({"field": "title", "draft": draft, "image_description": "Shelves"})


# API


def test_api_extra_images(client, project_id, kit, worker, hero):
    asset = f"/projects/{project_id}/assets/character/{hero}"
    added = client.post(asset + "/images", json={"label": "Back"})
    assert (added.status_code, added.json()) == (201, {"id": "back", "label": "Back", "description": ""})
    assert client.patch(asset + "/images/back", json={"label": "From behind"}).json()["label"] == "From behind"
    described = client.patch(asset + "/images/back", json={"description": "A tired traveller, from behind"}).json()
    assert described == {"id": "back", "label": "From behind", "description": "A tired traveller, from behind"}
    hooded = client.post(asset + "/images", json={"label": "Hooded", "description": "A tired traveller, hood up"})
    assert hooded.json() == {"id": "hooded", "label": "Hooded", "description": "A tired traveller, hood up"}
    assert client.delete(asset + "/images/hooded").status_code == 204
    assert client.post(asset + "/images", json={"label": "from behind"}).status_code == 400

    uploaded = client.post(asset + "/takes", params={"image": "back"}, files={"file": ("b.png", kit_png("back"))})
    assert len(uploaded.json()["takes"]) == 1
    assert client.get(asset + "/file", params={"image": "back"}).content == kit_png("back")
    status = client.get(asset, params={"image": "back"}).json()["status"]
    assert (status["state"], status["target"]["image"]) == ("done", "back")
    assert client.get(asset).json()["slot"]["takes"] == []

    # The side view is drawn with the main image, which it waits for.
    client.post(asset + "/takes", files={"file": ("m.png", kit_png("main"))})
    job = client.post(asset + "/jobs", params={"image": "side_view"}).json()
    assert job["asset_image"] == "side_view"
    worker.run_once()
    assert client.get(f"/jobs/{job['id']}").json()["progress"] == [
        {"step": "reference_image", "asset_kind": "character", "asset_id": "hero", "image": "side_view"},
    ]
    assert len(client.get(asset, params={"image": "side_view"}).json()["slot"]["takes"]) == 1

    assert client.get(asset, params={"image": "nope"}).status_code == 404
    assert client.post(asset + "/jobs", params={"image": "nope"}).status_code == 400

    assert client.delete(asset + "/images/back").status_code == 204
    assert client.get(asset, params={"image": "back"}).status_code == 404
    assert client.delete(asset + "/images/back").status_code == 404


def test_api_shot_references(client, project_id, hero):
    client.post(f"/projects/{project_id}/characters", json={"name": "Guide", "description": "An old guide"})
    shots = [
        {"characters": [hero, "guide"], "images": {hero: ["main", "side_view"]}},
        {"location": "nowhere"},
        {},
    ]

    response = client.post(f"/projects/{project_id}/shot-references", json={"shots": shots})

    # The kit image model takes four, the kit video model two: the guide's only image before the hero's second.
    assert response.json() == {
        "limits": [
            {"step": "keyframe", "label": "Keyframe", "max_reference_images": 4},
            {"step": "end_frame", "label": "End frame", "max_reference_images": 4},
            {"step": "video", "label": "Video", "max_reference_images": 2},
        ],
        "shots": [
            [
                {"kind": "character", "id": "hero", "image": None, "steps": ["keyframe", "video"]},
                {"kind": "character", "id": "hero", "image": "side_view", "steps": ["keyframe"]},
                {"kind": "character", "id": "guide", "image": None, "steps": ["keyframe", "video"]},
            ],
            # Not in the bible (yet): a location the script would add.
            [{"kind": "location", "id": "nowhere", "image": None, "steps": ["keyframe", "video"]}],
            [],
        ],
        # None of them ends on an end frame.
        "pictured_by": [["keyframe", "video"]] * 3,
    }
    assert client.post(f"/projects/{project_id}/shot-references", json={"shots": [{"visual": "x"}]}).status_code == 422
    assert client.post("/projects/nope/shot-references", json={"shots": []}).status_code == 404
