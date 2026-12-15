"""What kind of deployment this is: whether it's a public demo, and what a guest may use there. Public, since the login
page needs it before anyone logs in (to offer "Try the demo")."""

from fastapi import APIRouter

from server.api.deps import DemoDep
from server.api.schemas import DemoOut, DeploymentOut

router = APIRouter(tags=["deployment"])
# Included without a login: it says nothing about any project or user.
PUBLIC = True


@router.get("/deployment")
def deployment(demo: DemoDep) -> DeploymentOut:
    return DeploymentOut(demo=None if demo is None else DemoOut(**demo.model_dump(
        include={"source_url", "guest_hours", "max_projects", "max_scenes", "max_project_mb"}
    )))
