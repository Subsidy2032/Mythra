"""Settings for every project and for the deployment's accounts with providers: providers' API keys, the model each type
defaults to in new projects, and the prices and limits this deployment set over the tracked files'."""

from fastapi import APIRouter

from server.api.deps import CurrentUserDep, PipelineDep
from server.api.schemas import (
    ApiKeyIn,
    ApiKeyOut,
    DefaultModelOut,
    KeyTestIn,
    KeyTestOut,
    LimitIn,
    LimitsOut,
    ModelChoiceIn,
    ModelOut,
    PlanIn,
    PricesOut,
    RatesIn,
)
from server.clients.base_client import BaseClient
from server.constants.ai_platforms import Model, ModelType
from server.deployment.settings import PlanView
from server.production.pipeline import Pipeline

router = APIRouter(prefix="/settings", tags=["settings"])
# Whoever runs Mythra's, so a public demo leaves them out (create_app).
DEPLOYMENT_ONLY = True


@router.get("/default-models")
def default_models(pipeline: PipelineDep) -> list[DefaultModelOut]:
    """The model new projects take for each type, every type in turn; a default that can't run says why."""
    defaults = pipeline.default_models()
    return [
        DefaultModelOut(type=model_type, model=_shown(pipeline, defaults.get(model_type))) for model_type in ModelType
    ]


@router.put("/default-models/{model_type}")
def set_default_model(model_type: ModelType, body: ModelChoiceIn, pipeline: PipelineDep) -> DefaultModelOut:
    """Make a model the one new projects take for its type. It must be of the type and able to run; existing projects
    keep the models they chose."""
    model = pipeline.set_default_model(model_type, body.platform, body.model_id)
    return DefaultModelOut(type=model_type, model=_shown(pipeline, model))


@router.get("/keys")
def api_keys(pipeline: PipelineDep) -> list[ApiKeyOut]:
    """Every platform whose clients take an API key, by name, with whether one is set: never the key itself."""
    stored = pipeline.keys.keys()
    return [
        ApiKeyOut.of(platform, declared, stored.get(platform))
        for platform, declared in BaseClient.key_platforms().items()
    ]


@router.put("/keys/{platform}")
def set_api_key(platform: str, body: ApiKeyIn, pipeline: PipelineDep, user: CurrentUserDep) -> ApiKeyOut:
    """Set the platform's API key, replacing the one before; its models can run from the next call on."""
    stored = pipeline.keys.set(platform, body.key, user_id=user.id)
    return ApiKeyOut.of(platform, BaseClient.key_platforms()[platform], stored)


@router.delete("/keys/{platform}", status_code=204)
def delete_api_key(platform: str, pipeline: PipelineDep, user: CurrentUserDep) -> None:
    """Remove the platform's API key: its models can't run until another is set."""
    pipeline.keys.delete(platform, user_id=user.id)


@router.post("/keys/{platform}/test")
def test_api_key(platform: str, body: KeyTestIn, pipeline: PipelineDep) -> KeyTestOut:
    """Ask the platform's provider whether it takes the key given, or the saved one, with a call that makes nothing and
    costs nothing. A key it refuses is an answer, not an error: works says which."""
    result = pipeline.keys.test(platform, body.key)
    return KeyTestOut(works=result.works, message=result.message)


@router.get("/prices")
def prices(pipeline: PipelineDep) -> PricesOut:
    """Every platform a client runs, with its billing and plan and its models' rates: the file's, this deployment's
    and those in use, and settings that can't be used now."""
    return PricesOut(platforms=pipeline.settings.price_table(), unused=pipeline.settings.unused())


@router.put("/prices/platforms/{platform}", status_code=204)
def set_platform_prices(platform: str, body: PlanIn, pipeline: PipelineDep, user: CurrentUserDep) -> None:
    """Set a platform's billing and plan, replacing the file's entry; calls are priced by it from then on."""
    pipeline.settings.set_platform(platform, body.value(), user_id=user.id)


@router.delete("/prices/platforms/{platform}", status_code=204)
def reset_platform_prices(platform: str, pipeline: PipelineDep, user: CurrentUserDep) -> None:
    """Go back to the file's billing and plan."""
    pipeline.settings.reset("platform_price", platform, user_id=user.id)


# A model's ID can have slashes of its own ("alibaba/happywan" on OpenRouter), which arrive decoded: hence its :path.
@router.put("/prices/models/{platform}/{model_id:path}", status_code=204)
def set_model_rates(platform: str, model_id: str, body: RatesIn, pipeline: PipelineDep, user: CurrentUserDep) -> None:
    """Set a model's rates for a billing, over the file's; they count while its platform is billed so."""
    pipeline.settings.set_rates(f"{platform}/{model_id}", body.billing, body.rates, user_id=user.id)


@router.delete("/prices/models/{platform}/{model_id:path}", status_code=204)
def reset_model_rates(platform: str, model_id: str, pipeline: PipelineDep, user: CurrentUserDep) -> None:
    """Go back to the file's rates, for every billing."""
    pipeline.settings.reset("model_price", f"{platform}/{model_id}", user_id=user.id)


@router.get("/plans")
def plans(pipeline: PipelineDep) -> list[PlanView]:
    """The plan of each platform billed by allowance or whose provider reports one: what it reports (what's left, when
    it renews or ends), its end as entered, and warnings. Reading a provider's report can call it."""
    return pipeline.settings.plan_table()


@router.post("/plans/{platform}/check")
def check_plan(platform: str, pipeline: PipelineDep) -> PlanView:
    """The platform's plan, asking its provider again rather than using the report read lately."""
    return pipeline.settings.check_plan(platform)


@router.get("/limits")
def limits(pipeline: PipelineDep) -> LimitsOut:
    """The groups' limits and every other model's: the file's, this deployment's and those in use."""
    groups, models = pipeline.settings.limit_table()
    return LimitsOut(groups=groups, models=models, unused=pipeline.settings.unused())


@router.put("/limits/groups/{group}", status_code=204)
def set_group_limit(group: str, body: LimitIn, pipeline: PipelineDep, user: CurrentUserDep) -> None:
    """Set a group's limit, the fields given over the file's; workers use it from their next start of a generation."""
    pipeline.settings.set_limit(group, body.model_dump(exclude_unset=True), user_id=user.id)


@router.delete("/limits/groups/{group}", status_code=204)
def reset_group_limit(group: str, pipeline: PipelineDep, user: CurrentUserDep) -> None:
    pipeline.settings.reset("limit", group, user_id=user.id)


@router.put("/limits/models/{platform}/{model_id:path}", status_code=204)
def set_model_limit(platform: str, model_id: str, body: LimitIn, pipeline: PipelineDep, user: CurrentUserDep) -> None:
    """Set a model's own limit (not one in a group), the fields given over the file's."""
    pipeline.settings.set_limit(f"{platform}/{model_id}", body.model_dump(exclude_unset=True), user_id=user.id)


@router.delete("/limits/models/{platform}/{model_id:path}", status_code=204)
def reset_model_limit(platform: str, model_id: str, pipeline: PipelineDep, user: CurrentUserDep) -> None:
    pipeline.settings.reset("limit", f"{platform}/{model_id}", user_id=user.id)


def _shown(pipeline: Pipeline, model: Model | None) -> ModelOut | None:
    return None if model is None else ModelOut.of(model, unavailable=pipeline.unavailable(model))
