"""Workflows: which steps a project runs and in what order, which step makes each kind of sound, what its script
writes, what its project and scenes are called, and the options it offers. Each is a tracked TOML file in
server/workflows/, named by its ID (see docs/workflows.md); a project names its workflow and the options it picked.

    workflow = workflow_file(project.workflow).resolve(project.workflow_choices)
    workflow.steps                  # the steps the project runs, in order
    workflow.maker("effect")        # the step that makes sound effects, or None
    workflow.in_picture("effect")   # whether that's the step that makes the picture, so they're in its clip

Every file is checked when it's loaded, with every combination of its options, so a workflow that can't run fails
when the server starts rather than in the middle of a scene.
"""

import itertools
import logging
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from pydantic import Field

from server.config_files import read_toml, validate
from server.logs import log_event
from server.paths import WORKFLOWS_DIR
from server.production.models import DEFAULT_WORKFLOW, Id, Record
from server.production.names import Names
from server.production.steps.base_step import SOUND_KINDS, SoundKind, Step
from server.production.steps.registry import all_steps

logger = logging.getLogger(__name__)

# What [sounds] says for a kind of sound no step makes.
NONE = "none"


class WorkflowError(ValueError):
    """A workflow file is invalid, or a project names one that doesn't exist."""


class Sounds(Record):
    """The step that makes each kind of sound (one whose MAKES has it), or "none" for a workflow without it."""

    line: str = NONE
    effect: str = NONE
    ambience: str = NONE
    music: str = NONE


class ScriptRules(Record):
    """What the script is asked to write, besides the sounds the workflow makes."""

    # Whether a line can be a narrator's, heard over the picture; without, every line is said on screen.
    narration: bool = True
    # Whether a line can be said on screen by a character in the shot; without, every line is a voice-over, and no
    # mouth needs matching to it.
    dialogue: bool = True
    # The most shots a scene can have; None for as many as the story needs.
    max_shots: int | None = Field(default=None, ge=1)
    # Whether a shot can go without a keyframe, its video made from its description and reference images; without,
    # every shot's video starts from one.
    optional_keyframes: bool = False


class SoundsChange(Record):
    """What an option changes in [sounds]: the kinds it sets."""

    line: str | None = None
    effect: str | None = None
    ambience: str | None = None
    music: str | None = None


class ScriptChange(Record):
    """What an option changes in [script]: the rules it sets."""

    narration: bool | None = None
    dialogue: bool | None = None
    max_shots: int | None = Field(default=None, ge=1)
    optional_keyframes: bool | None = None


class Option(Record):
    """One of a choice's options: what it's called, and what it changes in the workflow."""

    label: str = Field(min_length=1)
    description: str = ""
    sounds: SoundsChange = SoundsChange()
    script: ScriptChange = ScriptChange()
    # Steps of the workflow the option leaves out.
    leave_out: list[str] = []


class Choice(Record):
    """Something a project of the workflow chooses, such as how its lines are spoken; each option changes the fields
    it sets, and a new project starts with the default."""

    label: str = Field(min_length=1)
    description: str = ""
    default: Id
    options: dict[Id, Option] = Field(min_length=1)


class WorkflowFile(Record):
    id: Id
    name: str = Field(min_length=1)
    description: str = ""
    # Every step the workflow runs, in the order the scene page offers them; options can leave some out.
    steps: list[str] = Field(min_length=1)
    names: Names = Names()
    sounds: Sounds = Sounds()
    script: ScriptRules = ScriptRules()
    choices: dict[Id, Choice] = {}

    def combinations(self) -> Iterator[dict[str, str]]:
        """Every combination of the options of its choices."""
        ids = list(self.choices)
        for picked in itertools.product(*(self.choices[choice].options for choice in ids)):
            yield dict(zip(ids, picked, strict=True))

    def defaults(self) -> dict[str, str]:
        return {choice_id: choice.default for choice_id, choice in self.choices.items()}

    def picked(self, choices: Mapping[str, str]) -> dict[str, str]:
        """The option of each choice: the one given, or the default for a choice given none or an option the file
        doesn't offer (any more)."""
        picked = {}
        for choice_id, choice in self.choices.items():
            option = choices.get(choice_id)
            if option not in choice.options:
                if option is not None:
                    log_event(logger, logging.WARNING, "workflow option not offered", workflow=self.id,
                              choice=choice_id, option=option, default=choice.default)
                option = choice.default
            picked[choice_id] = option
        return picked

    def resolve(self, choices: Mapping[str, str] | None = None) -> "Workflow":
        """The workflow a project runs with the options it picked (see picked)."""
        picked = self.picked(choices or {})
        sounds = self.sounds.model_dump()
        script = self.script.model_dump()
        left_out: set[str] = set()
        for choice_id, option_id in picked.items():
            option = self.choices[choice_id].options[option_id]
            sounds |= option.sounds.model_dump(exclude_none=True)
            script |= option.script.model_dump(exclude_none=True)
            left_out |= set(option.leave_out)
        steps = all_steps()
        return Workflow(
            id=self.id,
            name=self.name,
            description=self.description,
            names=self.names,
            choices=picked,
            steps=tuple(steps[name] for name in self.steps if name not in left_out),
            makers={kind: None if sounds[kind] == NONE else steps[sounds[kind]] for kind in SOUND_KINDS},
            script=ScriptRules(**script),
        )


@dataclass(frozen=True, eq=False)
class Workflow:
    """A workflow as a project runs it, with the options it picked."""

    id: str
    name: str
    description: str
    names: Names
    choices: Mapping[str, str]
    # The steps the project runs, in order.
    steps: tuple[Step, ...]
    # The step that makes each kind of sound; None for a kind the workflow doesn't have.
    makers: Mapping[SoundKind, Step | None]
    script: ScriptRules

    def uses(self, name: str) -> bool:
        return any(step.NAME == name for step in self.steps)

    def step(self, name: str) -> Step:
        """One of the steps the project runs, raising ValueError for one it doesn't."""
        for step in self.steps:
            if step.NAME == name:
                return step
        if name not in all_steps():
            raise ValueError(f"Unknown step {name!r}")
        raise ValueError(f"{all_steps()[name].LABEL} isn't part of this {self.names.project}'s workflow ({self.name})")

    @property
    def picture(self) -> Step:
        """The step that makes each shot's picture (its video); every workflow has one."""
        return next(step for step in self.steps if step.PICTURE)

    def maker(self, kind: SoundKind) -> Step | None:
        """The step that makes the kind of sound, or None for a kind the workflow doesn't have."""
        return self.makers[kind]

    def in_picture(self, kind: SoundKind) -> bool:
        """Whether the kind of sound is made with the picture, so it's part of each shot's clip."""
        maker = self.makers[kind]
        return maker is not None and maker.PICTURE

    def made_alone(self, kind: SoundKind) -> Step | None:
        """The step that makes the kind of sound on its own, as an output of its own; None for a kind made with the
        picture, or not at all."""
        maker = self.makers[kind]
        return None if maker is None or maker.PICTURE else maker

    def picture_sounds(self) -> list[SoundKind]:
        """The kinds of sound made with the picture, in SOUND_KINDS's order."""
        return [kind for kind in SOUND_KINDS if self.in_picture(kind)]

    @property
    def speaking_step(self) -> Step | None:
        """The step whose model speaks the lines, whose voices speakers choose from; None without lines."""
        return self.makers["line"]


# Loading


def workflow_files() -> dict[str, WorkflowFile]:
    """Every workflow, by ID, in the order to offer them (the default first, then by name)."""
    return load_workflows(WORKFLOWS_DIR)


def workflow_file(workflow_id: str) -> WorkflowFile:
    """The workflow with the ID, raising WorkflowError when there's no such file."""
    files = workflow_files()
    if workflow_id not in files:
        raise WorkflowError(
            f"No workflow {workflow_id!r}; the workflows are {', '.join(files)}. Restore its file in "
            f"{WORKFLOWS_DIR.name}/, or choose another workflow"
        )
    return files[workflow_id]


@cache
def load_workflows(directory: Path) -> dict[str, WorkflowFile]:
    """Every workflow file in the directory, checked (see check), by ID. Raises WorkflowError for the first file
    with problems, naming it and listing them."""
    found = {}
    for path in sorted(directory.glob("*.toml")):
        data = read_toml(path, WorkflowError)
        if "id" in data:
            raise WorkflowError(f"{path.name}: id: a workflow's ID is its file's name; leave it out")
        try:
            file = validate(WorkflowFile, {**data, "id": path.stem}, WorkflowError)
        except WorkflowError as error:
            raise WorkflowError(f"{path.name}: {error}") from error
        problems = check(file)
        if problems:
            raise WorkflowError(f"{path.name}: {'; '.join(problems)}")
        found[file.id] = file
    if DEFAULT_WORKFLOW not in found:
        raise WorkflowError(f"There's no {DEFAULT_WORKFLOW}.toml in {directory}, the workflow new projects default to")
    order = sorted(found, key=lambda workflow_id: (workflow_id != DEFAULT_WORKFLOW, found[workflow_id].name))
    return {workflow_id: found[workflow_id] for workflow_id in order}


def check(file: WorkflowFile) -> list[str]:
    """What keeps a workflow file from running, each problem as "field: message"; for the steps and sounds, with
    every combination of its options."""
    problems = []
    steps = all_steps()
    for index, name in enumerate(file.steps):
        if name not in steps:
            problems.append(f"steps: {name!r} isn't a step; the steps are {', '.join(sorted(steps))}")
        elif name in file.steps[:index]:
            problems.append(f"steps: {name!r} is listed twice")
    makers = [("sounds", file.sounds)] + [
        (f"choices.{choice_id}.options.{option_id}.sounds", option.sounds)
        for choice_id, choice in file.choices.items()
        for option_id, option in choice.options.items()
    ]
    for where, sounds in makers:
        for kind, name in sounds.model_dump(exclude_none=True).items():
            if name != NONE and name not in steps:
                problems.append(f"{where}.{kind}: {name!r} isn't a step, or {NONE!r}")
    for choice_id, choice in file.choices.items():
        if choice.default not in choice.options:
            problems.append(f"choices.{choice_id}.default: {choice.default!r} isn't one of its options")
        for option_id, option in choice.options.items():
            for name in option.leave_out:
                if name not in file.steps:
                    problems.append(f"choices.{choice_id}.options.{option_id}.leave_out: {name!r} isn't in steps")
    if problems:
        return problems
    seen = set()
    for combination in file.combinations() if file.choices else [{}]:
        workflow = file.resolve(combination)
        for problem in check_workflow(workflow):
            if problem in seen:
                continue
            seen.add(problem)
            options = ", ".join(f"{choice} = {option}" for choice, option in combination.items())
            problems.append(f"{problem} (with {options})" if options else problem)
    return problems


def check_workflow(workflow: Workflow) -> list[str]:
    """What keeps a workflow, with the options it picked, from running."""
    problems = []
    names = [step.NAME for step in workflow.steps]
    pictures = [step.NAME for step in workflow.steps if step.PICTURE]
    if len(pictures) != 1:
        made = f"{len(pictures)} do ({', '.join(pictures)})" if pictures else "none does"
        problems.append(f"steps: one step has to make the picture, and {made}")
    for kind in SOUND_KINDS:
        maker = workflow.maker(kind)
        if maker is None:
            continue
        if maker.NAME not in names:
            problems.append(f"sounds.{kind}: {maker.NAME} makes it, but isn't one of the steps")
        elif kind not in maker.MAKES:
            can = [other.NAME for other in all_steps().values() if kind in other.MAKES]
            problems.append(f"sounds.{kind}: {maker.NAME} can't make it; {', '.join(can) or 'no step'} can")
    if workflow.maker("line") is not None and not workflow.script.narration and not workflow.script.dialogue:
        problems.append("script: a line is narration or dialogue, and both are turned off; set the line maker to none")
    for index, step in enumerate(workflow.steps):
        for required in step.REQUIRES:
            if required not in names:
                problems.append(f"steps: {step.NAME} needs {required}")
            elif names.index(required) > index:
                problems.append(f"steps: {required} has to come before {step.NAME}")
        made = [kind for kind in SOUND_KINDS if workflow.maker(kind) is step]
        if step.MAKES and not step.PICTURE and not made:
            kinds = " or ".join(sorted(step.MAKES))
            problems.append(f"steps: {step.NAME} makes {kinds}, which another step makes or the workflow doesn't "
                            "have; leave it out")
        problem = step.check_workflow(workflow)
        if problem is not None:
            problems.append(f"steps: {step.NAME}: {problem}")
    return problems
