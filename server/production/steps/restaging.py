"""What of a scene's staging a run stages again, once its script or its set has changed (staging_step.py), and putting
that into the staging there is.

Each of a staging's takes records the script's and the set's take it counts as made from (Take.based_on). Comparing
those with the ones in use says what no longer fits: a shot that's new, or says something else now, and whoever's seat
is gone, with the shots that show them (server/production/still_fits.py). The text model is asked for that alone, and
whatever it writes of the rest is dropped, so every other shot, person, extra and prop stays exactly as it was, and
with them the plates and keyframes drawn from them.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

import pydantic

from server.production.models import BasisTake, Record, Script, Shot, Take
from server.production.names import in_words
from server.production.outputs import output_key
from server.production.staging import Set, Staging
from server.production.steps.base_step import Step, StepError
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
from server.production.still_fits import Unsettled, another_place, pieces, unsettled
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
    # By ID.
    props: tuple[str, ...] = ()
    why: tuple[str, ...] = ()

    @property
    def part(self) -> bool:
        """Whether some of it is staged again, and the rest stays."""
        return not self.whole and bool(self.shots or self.people or self.extras or self.props)

    @property
    def reason(self) -> str:
        return "; ".join(self.why)


def told(shot: Shot) -> dict:
    """What the text model is told of a shot to stage it by."""
    return {"id": shot.assigned_id, "visual": shot.visual, "first_frame": shot.first_frame, "camera": shot.camera,
            "characters": shot.characters, "props": shot.props}


# What a run stages again

# Who still fits a set is asked again for every output that waits for the staging, so the answers are kept, by what
# they're of: the staging, what it's based on, the set in use and the characters of each shot.
_unfit: dict[tuple[str, str, str, str], Unsettled] = {}


def restaging(ctx, step: Step, take: Take, problems: Sequence[str]) -> Restaging:
    """What of a staging take, the scene's in use, a run stages again as things are. All of it when what it was made
    from isn't known, or when hardly anything of it would be left: the scene is staged elsewhere, none of its shots is
    in the script any more, someone in it is gone from the bible, its seed was changed, or its set is another place
    altogether. problems: what's wrong with it for the scene as it is (StagingStep.problems)."""
    staging = read_staging(take)
    anew = Restaging(whole=True, why=tuple(problems) or ("What it was staged from has changed",))
    if staged_location(ctx) != staging.location or take.based_on is None or _missing_entries(ctx, staging):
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
    shown = {shot.assigned_id: shot.characters for shot in shots}
    key = (take.content_hash, take.based_on.model_dump_json(), set_take(ctx, staging.location).content_hash, str(shown))
    unfit = _unfit.get(key)
    if unfit is None:
        if len(_unfit) >= 128:
            _unfit.clear()
        unfit = _unfit[key] = unsettled(staging, before, now, shown, earlier)
    found = _part(ctx, staging, script, shots, unfit)
    # What's wrong with it that staging a part again wouldn't put right.
    return anew if problems and not found.part else found


def _missing_entries(ctx, staging: Staging) -> bool:
    """Whether someone or something the staging places isn't in the bible any more."""
    people = [*staging.cast, *(each for shot in staging.shots.values() for each in shot.moved)]
    return (any(ctx.project.character(each.character) is None for each in people)
            or any(ctx.project.prop(each.prop) is None for each in staging.props))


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
            if (kept := ctx.basis_take(basis, SET, place)) is None:
                return None
            earlier[piece] = read_set(kept)
        return ctx.read_script(script), read_set(set_), read_set(set_take(ctx, location)), earlier
    except (pydantic.ValidationError, StepError):
        return None


def kept_pieces(ctx, take: Take, again: Restaging, made: Staging) -> dict[str, BasisTake]:
    """What a staging made by changing some of this take keeps of it (its pieces, by their keys), with the set each was
    placed for, where that isn't the one in use: they go on being judged by it, not by one they only still fit. None of
    what no longer fits (again, a run of the take): whoever leaves that as it is has seen it so."""
    staging, based_on = read_staging(take), take.based_on
    if again.whole or based_on is None:
        return {}
    now, key = set_take(ctx, staging.location), output_key(SET, set_target(staging.location), None)
    then = next(each for each in based_on.takes if each.output == key)
    asked = {*(f"cast/{each}" for each in again.people), *(f"extras/{each}" for each in again.extras),
             *(f"props/{each}" for each in again.props), *(f"shots/{each}" for each in again.shots)}
    after = pieces(made)
    kept = {piece: based_on.kept.get(piece, then) for piece, each in pieces(staging).items()
            if piece not in asked and after.get(piece) == each}
    return {piece: each for piece, each in kept.items() if each.content_hash != now.content_hash}


# Why shots are staged again, in the order it's said, in words that follow "Shot 2" and "Shots 2 and 3".
_SHOT_REASONS = {
    "new": ("is new", "are new"),
    "staged": ("is staged now, and wasn't before", "are staged now, and weren't before"),
    "words": ("says something else now", "say something else now"),
    "unfit": ("isn't staged for what it says", "aren't staged for what they say"),
}


def _part(ctx, staging: Staging, script: Script, shots: Sequence[Shot], unfit: Unsettled) -> Restaging:
    """What of a staging made for a script isn't staged for the shots as they are now, or no longer fits its set."""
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
        if staged is None or shot.assigned_id not in before:
            return "staged" if shot.id in there else "new"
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
    why = [f"{_shots([again[each] for each in reasons[kind]])} {words[len(reasons[kind]) > 1]}"
           for kind, words in _SHOT_REASONS.items() if kind in reasons]
    why += [f"{_name(ctx, 'character', each)} {words}" for each, words in unfit.cast.items()]
    why += [f"{_name(ctx, 'character', each)} {words} in {again[shot_id]}"
            for shot_id, moved in unfit.moved.items() for each, words in moved.items()]
    why += [f"{again[shot_id]}'s camera {words}" for shot_id, words in unfit.cameras.items()]
    why += [f"{each} {words}" for each, words in unfit.extras.items()]
    why += [f"{_name(ctx, 'prop', each)} {words}" for each, words in unfit.props.items()]
    return Restaging(shots=tuple(again), people=tuple(people), extras=tuple(unfit.extras), props=tuple(unfit.props),
                     why=tuple(why))


def changes_in_words(ctx, take: Take, again: Restaging) -> str:
    """What a run changes of the staging take in use, for the person to read before they ask for one."""
    by_hand = take.source != "generated"
    if not again.part:
        # Whether it no longer fits, or it's up to date and another take of it is asked for.
        lost = f", what you changed in it too. Take {take.number} keeps that." if by_hand else "."
        return f"A run stages all of it again{lost}"
    placed = {person.character for person in read_staging(take).cast}
    seen_everywhere = [*again.extras, *(_name(ctx, "prop", each) for each in again.props)]
    moved = [_name(ctx, "character", each) for each in again.people if each in placed] + seen_everywhere
    new = [_name(ctx, "character", each) for each in again.people if each not in placed]
    does = [f"places {in_words(moved)} again"] if moved else []
    does += [f"gives {in_words(new)} a place"] if new else []
    does += [f"stages {_shots([ctx.shot_name(each) for each in again.shots])} again"] if again.shots else []
    said = f"A run {in_words([*does, 'leaves the rest as it is'])}."
    if seen_everywhere:
        said += f" Every shot is drawn with {in_words(seen_everywhere)}, so they all go out of date."
    return f"{said} Take {take.number} keeps it as you left it." if by_hand else said


def _shots(shots: Sequence[str]) -> str:
    """Shots by their names, together: "Shot 2", "Shots 2 and 4"."""
    return shots[0] if len(shots) == 1 else f"Shots {in_words([shot.removeprefix('Shot ') for shot in shots])}"


def _name(ctx, kind: Literal["character", "prop"], entry_id: str) -> str:
    """What the bible calls a character or a prop of the staging."""
    entry = ctx.project.asset(kind, entry_id)
    return entry.name if entry is not None else entry_id


# Asking for it, and putting it in


def part_prompt(staging: Staging, again: Restaging) -> str:
    """What a prompt that asks for part of a staging says of it, before the shots to stage: the staging as it is, why
    some of it is staged again, and what the model is to write and what to leave."""
    place = {"cast": again.people, "extras": again.extras, "props": again.props}
    return f"""{STAGED_HEADING}
{json.dumps(staging.model_dump(mode="json"))}

Only part of it is staged again: {again.reason}. Everyone and everything else stays exactly as it is there, and so \
does every other shot, whatever you write of them: leave them out, and fit what you write to them. In cast, extras \
and props, write those listed here, all of them, and no one and nothing else; in shots, the shots below alone.

{PLACE_HEADING}
{json.dumps(place)}

A shot below that has a camera there was staged for other words, or for the place as it was: keep its camera and \
what's in it as far as its words and the set let you. Someone who isn't listed and is somewhere else in one of these \
shots goes in its moved. A prop of these shots that has no place there gets none: put it in the shot's add.

"""


def restaged(ctx, staging: Staging, reply: Staging, again: Restaging) -> Staging:
    """The staging with what was asked for again taken from the model's reply, and everything else as it was, whatever
    the reply says of it, raising StepError for a reply that leaves some of it out. Who's new comes last, since
    everyone's place in the cast is their colour."""
    shots = dict(staging.shots)
    for shot_id in again.shots:
        if shot_id not in reply.shots:
            raise StepError(f"The model didn't stage {ctx.shot_name(shot_id)}")
        shots[shot_id] = reply.shots[shot_id]
    return Staging(
        location=staging.location,
        cast=_placed_again(staging.cast, reply.cast, again.people, lambda each: each.character,
                           lambda each: _name(ctx, "character", each)),
        extras=_placed_again(staging.extras, reply.extras, again.extras, lambda each: each.name, str),
        props=_placed_again(staging.props, reply.props, again.props, lambda each: each.prop,
                            lambda each: _name(ctx, "prop", each)),
        shots=shots,
    )


def _placed_again[T: Record](
    there: Sequence[T], given: Sequence[T], again: Sequence[str], key: Callable[[T], str], name: Callable[[str], str]
) -> list[T]:
    """Those the staging places, with the ones asked for again (by key) as the model places them now, each in the place
    of the one before it, and then those it didn't place yet. Raises StepError for one the model left out."""
    placed = {each: [one for one in given if key(one) == each] for each in again}

    def next_of(wanted: str) -> T:
        if not placed[wanted]:
            raise StepError(f"The model didn't place {name(wanted)}")
        return placed[wanted].pop(0)

    kept = [next_of(key(each)) if key(each) in placed else each for each in there]
    new = [each for each in again if each not in {key(one) for one in there}]
    return kept + [next_of(each) for each in new]
