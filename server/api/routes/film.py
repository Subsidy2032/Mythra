"""The whole film: the project's scenes put together, in story order, as one video with its captions, for workflows
whose scenes make one story (see server/production/steps/film_step.py).

Its outputs are the project's own, not a scene's, so their slots are under the project: /projects/{id}/slots/{step},
for the film's video (film) and its captions (film_subtitles).
"""

from fastapi import APIRouter
from fastapi.responses import FileResponse, Response

from server.api.deps import CurrentUserDep, PipelineDep, ProjectOutputFree, QueueDep
from server.api.routes.scenes import take_response
from server.api.schemas import OutputCostsOut, TakeChoice
from server.production.jobs import Job
from server.production.models import Slot
from server.production.pipeline import CaptionFormat, SlotStatus

router = APIRouter(tags=["film"])
FILM = "/projects/{project_id}/film"
SLOT = "/projects/{project_id}/slots/{step}"


@router.get(FILM)
def film(project_id: str, pipeline: PipelineDep) -> list[SlotStatus]:
    """The status of the film's outputs, its captions before its video; none when the project's workflow doesn't put
    its scenes together as one. While one needs work, waits_for lists the scenes' assembled videos that aren't done."""
    return pipeline.film(project_id)


@router.post(FILM + "/jobs", status_code=202)
def make_film(project_id: str, pipeline: PipelineDep, queue: QueueDep, user: CurrentUserDep) -> Job:
    """Queue a job that makes the film's outputs that need work: 409 naming the scenes that aren't put together
    first, 400 when it's up to date or the workflow doesn't offer a film."""
    pipeline.check_film_job(project_id)
    return queue.enqueue_film(project_id, user_id=user.id)


@router.get(SLOT)
def get_slot(project_id: str, step: str, pipeline: PipelineDep) -> Slot:
    return pipeline.slot(project_id, None, step)


@router.put(SLOT + "/selected", status_code=204, dependencies=[ProjectOutputFree])
def select_take(project_id: str, step: str, body: TakeChoice, pipeline: PipelineDep) -> None:
    pipeline.select_take(project_id, None, step, body.take)


@router.post(SLOT + "/accept", status_code=204, dependencies=[ProjectOutputFree])
def accept(project_id: str, step: str, pipeline: PipelineDep) -> None:
    """Keep the selected take even though its inputs changed, so it's no longer stale."""
    pipeline.accept(project_id, None, step)


@router.get(SLOT + "/costs")
def output_costs(project_id: str, step: str, pipeline: PipelineDep, user: CurrentUserDep) -> OutputCostsOut:
    """What each take of the output cost (nothing: it's made without a model)."""
    return OutputCostsOut.of(pipeline.output_costs(project_id, None, step, user_id=user.id))


@router.get(SLOT + "/file", response_class=FileResponse)
def take_file(
    project_id: str,
    step: str,
    pipeline: PipelineDep,
    take: int | None = None,
    download: bool = False,
    format: CaptionFormat | None = None,
) -> Response:
    """A take's file, the selected take by default. download=true has the browser save it, named after the project
    (its title where its ID can't say it); format=srt converts the captions to SubRip."""
    return take_response(pipeline.take_file(project_id, None, step, take=take, format=format), download)
