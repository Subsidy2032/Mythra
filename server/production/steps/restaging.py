"""What of a scene's staging a run stages again, once its script or its set has changed (staging_step.py), and putting
that into the staging there is.

Each of a staging's takes records the script's and the set's take it counts as made from (Take.based_on). Comparing
those with the ones in use says what no longer fits: a shot that's new, or says something else now, and whoever's seat
is gone, with the shots that show them (server/production/still_fits.py). The text model is asked for that alone, and
whatever it writes of the rest is dropped, so every other shot, person, extra and prop stays exactly as it was, and
with them the plates and keyframes drawn from them.

What the script takes out goes from the staging too: a prop that no shot has any more is taken out of it, and once
every shot is staged again, the extras are what the model writes then. Someone of the cast whom no staged shot shows
stays in it and is passed over, deleted or not: nothing is drawn of them, and everyone's place in the cast is their
colour, so taking one out would have the others drawn again.
"""

import json
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from typing import Literal

import pydantic

from server.production.models import Basis, BasisTake, Record, Script, Shot, Take
from server.production.names import in_words
from server.production.outputs import output_key
from server.production.staging import Set, Staging
from server.production.steps.base_step import WHOLE, Step, StepError
from server.production.steps.shot_prompt import has_keyframe
from server.production.steps.staged import (
    SET,
    read_set,
    read_staging,
    set_take,
    set_target,
    shots_at,
    staged_location,
    staged_shots,
)
from server.production.still_fits import Unsettled, another_place, pieces, placed_props, unsettled
from server.production.target import Target

# The headings, in a prompt that asks for part of a staging again, of the JSON that the mock text model reads: the
# staging there is, and who of it to place.
STAGED_HEADING = "The scene is staged already, as JSON:"
PLACE_HEADING = "Who and what to place, as JSON:"


@dataclass(frozen=True)
class Restaging:
    """What of the staging in use a run stages again, the rest staying exactly as it is, and why, in words for the
    person. With none of it, and not whole, the staging is as good as it was."""

    # Whether all of it is staged anew, as if there were none.
    whole: bool = False
    # By ID, in the script's order.
    shots: tuple[str, ...] = ()
    # People of the cast, by ID: in its order, then those it doesn't have yet.
    people: tuple[str, ...] = ()
    # By name.
    extras: tuple[str, ...] = ()
    # Whether the extras are written anew, since every shot is: those there are go, and extras is empty.
    other_extras: bool = False
    # As placed_props tells them apart.
    props: tuple[str, ...] = ()
    # The props that are taken out, by ID.
    gone: tuple[str, ...] = ()
    why: tuple[str, ...] = ()

    @property
    def asks(self) -> bool:
        """Whether the text model is asked for some of it, and the rest stays."""
        return not self.whole and bool(self.shots or self.people or self.extras or self.props)

    @property
    def part(self) -> bool:
        """Whether some of it is changed, by staging it again or taking it out, and the rest stays."""
        return self.asks or (not self.whole and bool(self.gone))

    @property
    def pieces(self) -> frozenset[str]:
        """What a run changes, by the keys its pieces have (still_fits.pieces), and what tells all of it, and the extras
        written anew, from each of their pieces."""
        return frozenset([*(f"shots/{each}" for each in self.shots), *(f"cast/{each}" for each in self.people),
                          *(f"extras/{each}" for each in self.extras), *(f"props/{each}" for each in self.props),
                          *(f"gone/{each}" for each in self.gone), *(["extras"] if self.other_extras else []),
                          *([WHOLE] if self.whole else [])])

    @property
    def reason(self) -> str:
        return "; ".join(self.why)


def told(shot: Shot) -> dict:
    """What the text model is told of a shot to stage it by."""
    return {"id": shot.assigned_id, "visual": shot.visual, "first_frame": shot.first_frame, "camera": shot.camera,
            "characters": shot.characters, "props": shot.props}


def passed_over(ctx, staging: Staging, besides: Collection[str] = ()) -> Staging:
    """The staging without those of its people whom no staged shot shows, or who are deleted from the project: nothing
    is drawn of them, so where they are is nobody's concern, neither as the scene starts nor where a shot moves them.
    besides: shots that count as staged, by ID, though they aren't now."""
    at = {shot.assigned_id for shot in shots_at(ctx, ctx.shots(), staging.location)}.union(besides)
    seen = {each for shot in ctx.shots() if shot.assigned_id in at for each in shot.characters
            if ctx.project.character(each) is not None}
    return staging.model_copy(update={
        "cast": [each for each in staging.cast if each.character in seen],
        "shots": {shot: each.model_copy(update={"moved": [one for one in each.moved if one.character in seen]})
                  for shot, each in staging.shots.items()},
    })


# What a run stages again

# Who still fits a set is asked again for every output that waits for the staging, so the answers are kept, by what
# they're of: the staging, what it's based on, the set in use and the characters of each shot.
_unfit: dict[tuple[str, ...], Unsettled] = {}


def restaging(ctx, step: Step, take: Take, problems: Sequence[str]) -> Restaging:
    """What of a staging take, the scene's in use, a run stages again as things are. All of it when what it was made
    from isn't known, or when hardly anything of it would be left: the scene is staged elsewhere, none of its shots is
    in the script any more, its seed was changed, or its set is another place altogether. problems: what's wrong with it
    for the scene as it is (StagingStep.problems)."""
    staging = read_staging(take)
    anew = Restaging(whole=True, why=tuple(problems) or ("What it was staged from has changed",))
    if staged_location(ctx) != staging.location or take.based_on is None:
        return anew
    if take.based_on.seed != ctx.seed(step, Target.for_scene(ctx.current_scene.number))[0]:
        return Restaging(whole=True, why=("Its seed has changed",))
    made_from = _made_from(ctx, take, staging.location)
    shots = staged_shots(ctx)
    if made_from is None or not any(shot.assigned_id in staging.shots for shot in shots):
        return anew
    script, before, now, earlier = made_from
    if another_place(before, now):
        return Restaging(whole=True, why=("Its set is another place now",))
    gone = _gone(ctx, staging, script, take.based_on)
    # Who and what nobody draws, or is taken out, isn't looked at.
    looked_at = passed_over(ctx, staging)
    people = [each.character for each in looked_at.cast]
    shown = {shot.assigned_id: shot.characters for shot in shots}
    key = (take.content_hash, take.based_on.model_dump_json(), set_take(ctx, staging.location).content_hash,
           str(shown), str(people), str(gone))
    unfit = _unfit.get(key)
    if unfit is None:
        if len(_unfit) >= 128:
            _unfit.clear()
        unfit = unsettled(looked_at, before, now, shown, earlier)
        unfit = _unfit[key] = replace(unfit, props={
            place: why for place, why in unfit.props.items() if prop_of(place) not in gone})
    found = _part(ctx, looked_at, script, shots, unfit, gone)
    # What's wrong with it that staging a part again wouldn't put right.
    return anew if problems and not found.part else found


def _gone(ctx, staging: Staging, script: Script, based_on: Basis) -> dict[str, str]:
    """The placed props that are out of the scene, by ID, each with why in words that follow its name: one that a staged
    shot had in the script the staging is based on, or in an earlier one it was placed for (Basis.kept), and that no
    shot of the place has now; and one that's deleted from the project. Any other that no shot has was put there by
    hand, and stays."""
    def props_of(shots: Sequence[Shot]) -> set[str]:
        # A shot cropped out of another's keyframe isn't staged, but that keyframe shows what's in it.
        return {each for shot in shots if shot.location == staging.location and has_keyframe(ctx, shot)
                for each in shot.props}

    had = props_of(script.shots) | {
        piece.removeprefix(IN_SCRIPT) for piece in based_on.kept if piece.startswith(IN_SCRIPT)}
    has = props_of(ctx.shots())
    elsewhere = {each for shot in ctx.shots() for each in shot.props}
    place = ctx.project.location(staging.location)
    gone = {}
    for prop in dict.fromkeys(each.prop for each in staging.props):
        if ctx.project.prop(prop) is None:
            gone[prop] = "isn't in the project any more"
        elif prop in had and prop not in has:
            there = f" at {place.name}" if prop in elsewhere and place is not None else ""
            gone[prop] = f"is in no shot{there} now"
    return gone


def props_gone(ctx, take: Take) -> dict[str, str]:
    """The props of a staging take that are out of the scene now (_gone)."""
    script = ctx.based_on(take, "script", Target.for_scene(ctx.current_scene.number))
    if take.based_on is None or script is None:
        return {}
    return _gone(ctx, read_staging(take), ctx.read_script(script), take.based_on)


def _made_from(ctx, take: Take, location: str) -> tuple[Script, Set, Set, dict[str, Set]] | None:
    """The script and the set a staging take counts as made from, the set in use, and the earlier sets that pieces of
    it were kept from (Basis.kept); None when one of them isn't known."""
    place, based_on = set_target(location), take.based_on
    script = ctx.based_on(take, "script", Target.for_scene(ctx.current_scene.number))
    set_ = ctx.based_on(take, SET, place)
    if based_on is None or script is None or set_ is None:
        return None
    try:
        earlier = {}
        for piece, basis in based_on.kept.items():
            if piece.startswith(IN_SCRIPT):
                continue
            if (kept := ctx.basis_take(basis, SET, place)) is None:
                return None
            earlier[piece] = read_set(kept)
        return ctx.read_script(script), read_set(set_), read_set(set_take(ctx, location)), earlier
    except (pydantic.ValidationError, StepError):
        return None


# What the key of a prop that the script took out starts with, in what a staging changed by hand keeps (Basis.kept).
IN_SCRIPT = "script/"


def kept_pieces(ctx, take: Take, again: Restaging, made: Staging) -> dict[str, BasisTake]:
    """What a staging made by changing some of this take keeps of it (its pieces, by their keys), with the set each was
    placed for, where that isn't the one in use: they go on being judged by it, not by one they only still fit. None of
    what no longer fits (again, a run of the take): whoever leaves that as it is has seen it so. Nor a shot in which
    someone it shows is placed otherwise now: its view was made in the set in use. Nor extras that are written anew.

    A prop that the script took out, and that a change of something else leaves where it was, is still to be taken out:
    it's kept with the script it was placed for (IN_SCRIPT), or it would count as put there by hand from then on. That
    holds too when all of it was to be staged anew, of which nothing else is kept."""
    staging, based_on = read_staging(take), take.based_on
    if based_on is None:
        return {}
    now, place = set_take(ctx, staging.location), output_key(SET, set_target(staging.location), None)
    then, script = (next(each for each in based_on.takes if each.output == key) for key in (place, "script"))
    before, after = pieces(staging), pieces(made)
    left = {prop_of(place) for place, each in placed_props(staging).items() if after.get(f"props/{place}") == each}
    to_go = {f"{IN_SCRIPT}{each}": based_on.kept.get(f"{IN_SCRIPT}{each}", script)
             for each in props_gone(ctx, take) if each in left}
    if again.whole:
        return to_go
    asked = again.pieces
    shown = {shot.assigned_id: shot.characters for shot in ctx.shots()}

    def alike(piece: str) -> bool:
        kind, _, shot = piece.partition("/")
        if kind == "extras" and again.other_extras:
            return False
        return after.get(piece) == before[piece] and (kind != "shots" or all(
            staging.placed(shot).get(each) == made.placed(shot).get(each) for each in shown.get(shot, ())))

    kept = {piece: based_on.kept.get(piece, then) for piece in before if piece not in asked and alike(piece)}
    return {piece: each for piece, each in kept.items() if each.content_hash != now.content_hash} | to_go


def sets_made_for(ctx, take: Take) -> set[str]:
    """The sets that what's drawn of a staging was made for, by their hashes: the one it's based on, and those that
    pieces of it were kept from."""
    if take.based_on is None:
        return set()
    staging = passed_over(ctx, read_staging(take))
    shots = {shot.assigned_id for shot in shots_at(ctx, ctx.shots(), staging.location)}
    drawn = pieces(staging.model_copy(update={
        "shots": {shot: each for shot, each in staging.shots.items() if shot in shots}}))
    place = output_key(SET, set_target(staging.location), None)
    return {each.content_hash for each in take.based_on.takes if each.output == place} | {
        each.content_hash for piece, each in take.based_on.kept.items() if piece in drawn}


# Why shots are staged again, in the order it's said, in words that follow "Shot 2" and "Shots 2 and 3".
_SHOT_REASONS = {
    "new": ("is new", "are new"),
    "staged": ("is staged now, and wasn't before", "are staged now, and weren't before"),
    "bare": ("has no camera yet", "have no camera yet"),
    "words": ("says something else now", "say something else now"),
    "unfit": ("isn't staged for what it says", "aren't staged for what they say"),
}


def _part(ctx, staging: Staging, script: Script, shots: Sequence[Shot], unfit: Unsettled,
          gone: dict[str, str]) -> Restaging:
    """What of a staging made for a script isn't staged for the shots as they are now, or no longer fits its set.
    gone: the props that are out of it, with why."""
    # Whoever a shot shows and the scene doesn't place yet. One who isn't in the bible is the script's to put right.
    placed = {person.character for person in staging.cast}
    missing = [each for shot in shots for each in shot.characters
               if each not in placed and ctx.project.character(each) is not None]
    people = {**unfit.cast, **dict.fromkeys(missing)}
    before = {shot.assigned_id: told(shot) for shot in shots_at(ctx, script.shots, staging.location)}
    there = {shot.id for shot in script.shots}

    def reason(shot: Shot) -> str | None:
        """Why a shot isn't staged for what the script has of it, whatever its set is."""
        staged = staging.shots.get(shot.assigned_id)
        if shot.assigned_id not in before:
            return "staged" if shot.id in there else "new"
        if staged is None:
            # It was there, or new, when the staging without it was kept as it is.
            return "bare"
        if before[shot.assigned_id] != told(shot):
            return "words"
        # Kept as it is by the person, though it isn't staged for all its words say.
        shown = set(shot.characters)
        unfit_for_it = (not shown.isdisjoint(missing) or set(staged.doing) - shown
                        or {each.character for each in staged.moved} - placed)
        return "unfit" if unfit_for_it else None

    reasons: dict[str, list[str]] = {}
    again = {}
    for shot in shots:
        shot_id, why = shot.assigned_id, reason(shot)
        if why is not None:
            reasons.setdefault(why, []).append(shot_id)
        # Someone placed again is seen where the scene places them, but in a shot that moves them.
        moved = {each.character for each in staging.shots[shot_id].moved} if shot_id in staging.shots else set()
        shows_them = any(each in people and each not in moved for each in shot.characters)
        if why is not None or shows_them or shot_id in unfit.moved or shot_id in unfit.cameras:
            again[shot_id] = ctx.shot_name(shot_id)
    # The extras are the scene's, not a shot's, so they stay while a shot says what it did, wherever its camera goes.
    other_extras = sum(len(each) for each in reasons.values()) == len(shots)
    why = [f"{_shots([again[each] for each in reasons[kind]])} {words[len(reasons[kind]) > 1]}"
           for kind, words in _SHOT_REASONS.items() if kind in reasons]
    why += [f"{_name(ctx, 'prop', each)} {words}" for each, words in gone.items()]
    why += [f"{_name(ctx, 'character', each)} {words}" for each, words in unfit.cast.items()]
    why += [f"{_name(ctx, 'character', each)} {words} in {again[shot_id]}"
            for shot_id, moved in unfit.moved.items() for each, words in moved.items()]
    why += [f"{again[shot_id]}'s camera {words}" for shot_id, words in unfit.cameras.items()]
    why += [f"{each} {words}" for each, words in unfit.extras.items()]
    why += [f"{_name(ctx, 'prop', prop_of(each))} {words}" for each, words in unfit.props.items()]
    return Restaging(shots=tuple(again), people=tuple(people), extras=() if other_extras else tuple(unfit.extras),
                     other_extras=other_extras, props=tuple(unfit.props), gone=tuple(gone),
                     why=tuple(dict.fromkeys(why)))


def changes_in_words(ctx, take: Take, again: Restaging) -> str:
    """What a run changes of the staging take in use, for the person to read before they ask for one."""
    by_hand = take.source != "generated"
    if not again.part:
        # Whether it no longer fits, or it's up to date and another take of it is asked for.
        lost = f", what you changed in it too. Take {take.number} keeps that." if by_hand else "."
        return f"A run stages all of it again{lost}"
    placed = {person.character for person in read_staging(take).cast}
    gone = [_name(ctx, "prop", each) for each in again.gone]
    seen_everywhere = [*again.extras, *dict.fromkeys(_name(ctx, "prop", prop_of(each)) for each in again.props)]
    moved = [_name(ctx, "character", each) for each in again.people if each in placed] + seen_everywhere
    new = [_name(ctx, "character", each) for each in again.people if each not in placed]
    does = [f"takes {in_words(gone)} out"] if gone else []
    does += [f"places {in_words(moved)} again"] if moved else []
    does += [f"gives {in_words(new)} a place"] if new else []
    does += [f"stages {_shots([ctx.shot_name(each) for each in again.shots])} again"] if again.shots else []
    does += ["writes its extras anew"] if again.other_extras else []
    said = f"A run {in_words([*does, 'leaves the rest as it is'])}."
    if not again.asks:
        said += " No model is asked for that."
    if gone or seen_everywhere:
        said += f" Every shot is drawn with {in_words([*gone, *seen_everywhere])}, so they all go out of date."
    return f"{said} Take {take.number} keeps it as you left it." if by_hand else said


def _shots(shots: Sequence[str]) -> str:
    """Shots by their names, together: "Shot 2", "Shots 2 and 4"."""
    return shots[0] if len(shots) == 1 else f"Shots {in_words([shot.removeprefix('Shot ') for shot in shots])}"


def prop_of(place: str) -> str:
    """The ID of the prop that placed_props has by this key."""
    return place.partition("/")[0]


def _name(ctx, kind: Literal["character", "prop"], entry_id: str) -> str:
    """What the bible calls a character or a prop of the staging."""
    entry = ctx.project.asset(kind, entry_id)
    return entry.name if entry is not None else entry_id


# Asking for it, and putting it in


def part_prompt(staging: Staging, again: Restaging) -> str:
    """What a prompt that asks for part of a staging says of it, before the shots to stage: the staging as it is, why
    some of it is staged again, and what the model is to write and what to leave. staging: the one in use, without who
    it passes over (passed_over)."""
    props = placed_props(staging)
    staging = staging.model_copy(update={"props": [each for each in staging.props if each.prop not in again.gone]})
    place = {"cast": again.people, "extras": again.extras, "props": [prop_of(each) for each in again.props]}
    twice = [f"{each.prop!r} at {json.dumps(each.center)}" for each in (props[key] for key in again.props)
             if sum(one.prop == each.prop for one in staging.props) > 1]
    which = f" Of the props that are placed more than once, that's {in_words(twice)}." if twice else ""
    if again.other_extras:
        del place["extras"]
        which += (" In extras, write whoever the place has in the shots below that the script doesn't name, or no "
                  "one: the extras there are go.")
    return f"""{STAGED_HEADING}
{json.dumps(staging.model_dump(mode="json"))}

Only part of it is staged again: {again.reason}. Everyone and everything else stays exactly as it is there, and so \
does every other shot, whatever you write of them: leave them out, and fit what you write to them. In cast, extras \
and props, write those listed here, all of them, and no one and nothing else; in shots, the shots below alone.{which}

{PLACE_HEADING}
{json.dumps(place)}

A shot below that has a camera there was staged for other words, or for the place as it was: keep its camera and \
what's in it as far as its words and the set let you. Someone who isn't listed and is somewhere else in one of these \
shots goes in its moved. A prop of these shots that has no place there gets none: put it in the shot's add.

"""


def restaged(ctx, staging: Staging, reply: Staging | None, again: Restaging) -> Staging:
    """The staging with what was asked for again taken from the model's reply (None when it wasn't asked), what the
    script took out gone, and everything else as it was, whatever the reply says of it, raising StepError for a reply
    that leaves some of it out. Who's new comes last, since everyone's place in the cast is their colour."""
    reply = reply or Staging(location=staging.location)
    shots, props = dict(staging.shots), placed_props(staging)
    for shot_id in again.shots:
        if shot_id not in reply.shots:
            raise StepError(f"The model didn't stage {ctx.shot_name(shot_id)}")
        shots[shot_id] = reply.shots[shot_id]
    return Staging(
        location=staging.location,
        cast=_placed_again({each.character: each for each in staging.cast}, reply.cast, again.people,
                           lambda each: each.character, lambda each: _name(ctx, "character", each)),
        extras=reply.extras if again.other_extras else _placed_again(
            {each.name: each for each in staging.extras}, reply.extras, again.extras, lambda each: each.name, str),
        props=_placed_again({place: each for place, each in props.items() if each.prop not in again.gone},
                            reply.props, again.props, lambda each: each.prop,
                            lambda each: _name(ctx, "prop", each)),
        shots=shots,
    )


def _placed_again[T: Record](
    there: dict[str, T], given: Sequence[T], again: Sequence[str], key: Callable[[T], str], name: Callable[[str], str]
) -> list[T]:
    """Those the staging places, by keys of their own, with the ones asked for again as the model places them now, each
    in the place of the one before it, and then those it didn't place yet. key: whose place the model gives, which two
    of one prop share; one that it writes as another that stays is, is that one. Raises StepError for one the model left
    out."""
    stay = [each for place, each in there.items() if place not in again]
    free = [each for each in given if each not in stay]

    def next_of(place: str) -> T:
        wanted = key(there[place]) if place in there else place
        found = next((each for each in free if key(each) == wanted), None)
        if found is None:
            raise StepError(f"The model didn't place {name(wanted)}")
        free.remove(found)
        return found

    kept = [next_of(place) if place in again else each for place, each in there.items()]
    return kept + [next_of(each) for each in again if each not in there]
