"""Media files that no take points to, such as files from a job whose worker was killed before saving them."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Query

from server.api.deps import PipelineDep
from server.production.store import ORPHAN_MIN_AGE

router = APIRouter(tags=["media"])
# Every project's files, so a public demo leaves these out (create_app); its workers delete orphans themselves.
DEPLOYMENT_ONLY = True

# The hours of one day more than an age can be counted in: an age is a timedelta, which holds 999999999 days and
# what's short of one more.
AGE_HOURS_LIMIT = (timedelta.max.days + 1) * 24
# Newer files are skipped: a run writes its file just before saving the take that points to it. The age is a number
# of hours from 0 to under the limit. Hours from the limit on can't be made into an age, nor can infinity or "nan":
# they'd fail as the route makes one, rather than find no file that old, so they're refused like an age below 0.
MinAgeHours = Annotated[
    float,
    Query(ge=0, lt=AGE_HOURS_LIMIT, allow_inf_nan=False, description="Skip files newer than this many hours"),
]
DEFAULT_MIN_AGE_HOURS = ORPHAN_MIN_AGE.total_seconds() / 3600


@router.get("/media/orphans")
def orphaned_media(pipeline: PipelineDep, min_age_hours: MinAgeHours = DEFAULT_MIN_AGE_HOURS) -> list[str]:
    """Keys of the orphaned media files that DELETE would remove."""
    return pipeline.store.orphaned_media(timedelta(hours=min_age_hours))


@router.delete("/media/orphans")
def delete_orphaned_media(pipeline: PipelineDep, min_age_hours: MinAgeHours = DEFAULT_MIN_AGE_HOURS) -> list[str]:
    """Delete orphaned media files and the folders they leave empty, returning the deleted keys."""
    return pipeline.store.delete_orphaned_media(timedelta(hours=min_age_hours))
