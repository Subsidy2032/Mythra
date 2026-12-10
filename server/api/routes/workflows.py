"""Workflows (server/workflows/): which steps a project runs, what makes each kind of sound, what its projects and
scenes are called, and the choices it offers; and the one each project runs."""

from fastapi import APIRouter, Request

from server.api.deps import Editable, PipelineDep
from server.api.schemas import ResolvedWorkflowOut, WorkflowChoiceIn, WorkflowOut
from server.production.workflow import workflow_file

router = APIRouter(tags=["workflows"])
PROJECT = "/projects/{project_id}"


@router.get("/workflows")
def list_workflows(pipeline: PipelineDep) -> list[WorkflowOut]:
    """Every workflow a project can run, the default first."""
    return [WorkflowOut.of(file) for file in pipeline.workflows()]


@router.get("/workflows/{workflow_id}/resolved")
def resolved_workflow(workflow_id: str, request: Request) -> ResolvedWorkflowOut:
    """The workflow as a project would run it with the options given as query parameters (?lines=video), the
    defaults for its other choices: the steps it runs and what makes each kind of sound, for a form to show the
    models and voices they need."""
    return ResolvedWorkflowOut.of(workflow_file(workflow_id).resolve(dict(request.query_params)))


@router.get(PROJECT + "/workflow")
def project_workflow(project_id: str, pipeline: PipelineDep) -> ResolvedWorkflowOut:
    """The workflow the project runs, with the options it picked."""
    return ResolvedWorkflowOut.of(pipeline.workflow(project_id))


@router.put(PROJECT + "/workflow", dependencies=[Editable])
def set_project_workflow(project_id: str, body: WorkflowChoiceIn, pipeline: PipelineDep) -> ResolvedWorkflowOut:
    """Change the workflow the project runs, or the options it picked. Nothing is deleted: takes of steps it no
    longer runs come back if it runs them again, and outputs whose requests change go stale."""
    pipeline.set_workflow(project_id, body.workflow, body.choices)
    return ResolvedWorkflowOut.of(pipeline.workflow(project_id))
