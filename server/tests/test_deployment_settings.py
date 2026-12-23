"""The prices and limits a deployment sets over the tracked files' (server/deployment/settings.py)."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from server.clients.base_client import BaseClient
from server.clients.usage import Subscription
from server.costs.plans import Plans
from server.costs.prices import Priced
from server.db.tables import ChargeRow, DeploymentSettingRow
from server.deployment.settings import SETTINGS_CHECK_SECONDS, DeploymentSettings, UnknownSettingError
from server.production.limits import Limit
from server.production.pipeline import Pipeline


def model(name):
    return next(each for each in BaseClient.declared_models() if str(each) == name)


KLING = "kling/kling-4.0"
SEEDANCE = "byteplus/dreamina-seedance-2-5-260628"


@pytest.fixture
def settings(db_sessions):
    return DeploymentSettings(db_sessions)


def test_with_nothing_set_the_files_are_used(settings):
    assert settings.current_prices().rates(KLING) == {"seconds": 0.157}
    assert settings.current_limits().limit_for(model("sync/sync-3")) == Limit("sync", at_once=1)
    assert settings.own() == [] and settings.unused() == []


def test_the_process_that_saves_a_change_sees_it_at_once(settings):
    settings.current_prices()

    settings.set_rates(KLING, "per_use", {"seconds": 0.12}, user_id=None)

    assert settings.current_prices().cost(model(KLING), {"seconds": 5}) == Priced(Decimal("0.60"))


def test_other_processes_see_a_change_once_they_check_again(db_sessions, settings):
    now = [100.0]
    other = DeploymentSettings(db_sessions, clock=lambda: now[0])
    assert other.current_limits().limit_for(model("sync/sync-3")).at_once == 1

    settings.set_limit("sync", {"at_once": 3})

    now[0] += SETTINGS_CHECK_SECONDS - 0.5
    assert other.current_limits().limit_for(model("sync/sync-3")).at_once == 1
    now[0] += 0.5
    assert other.current_limits().limit_for(model("sync/sync-3")).at_once == 3


def test_settings_are_read_again_only_when_their_version_moved(db_sessions, monkeypatch):
    now = [100.0]
    other = DeploymentSettings(db_sessions, clock=lambda: now[0])
    first = other.current_prices()
    now[0] += SETTINGS_CHECK_SECONDS
    assert other.current_prices() is first


def test_a_resource_pack_prices_its_model_in_its_own_tokens(settings):
    settings.set_platform("byteplus", {"billing": "allowance", "plan_price": 32, "allowance": 5_000_000})
    settings.set_rates(SEEDANCE, "allowance", {"tokens": 1})

    # 38,830 of the pack's 5 million tokens, at $32 for the lot.
    assert settings.current_prices().cost(model(SEEDANCE), {"tokens": 38_830}) == Priced(Decimal("0.248512"))

    # Back on the account's balance, the file's list price counts again, and the pack's rate is kept for later.
    settings.reset("platform_price", "byteplus")
    assert settings.current_prices().rates(SEEDANCE) == {"tokens": 0.0000107}
    [kept] = settings.own("model_price")
    assert kept.value == {"allowance": {"tokens": 1}}


def test_switching_billing_without_rates_for_it_prices_nothing(settings):
    settings.set_platform("kling", {"billing": "allowance", "plan_price": 100, "allowance": 1000})

    priced = settings.current_prices().cost(model(KLING), {"seconds": 5})

    assert priced.cost is None
    assert priced.reason == "No price is set for kling/kling-4.0 billed by allowance: set one in Settings"


def test_no_rates_for_a_billing_go_back_to_the_files(settings):
    settings.set_rates(KLING, "per_use", {"seconds": 0.12})
    settings.set_rates(KLING, "per_use", {})

    assert settings.own() == []
    assert settings.current_prices().rates(KLING) == {"seconds": 0.157}


def test_what_cant_be_set(settings):
    with pytest.raises(ValueError, match="cost nothing"):
        settings.set_platform("local", {"billing": "per_use"})
    with pytest.raises(ValueError, match="per_use or by allowance here, not fake"):
        settings.set_platform("kling", {"billing": "fake"})
    with pytest.raises(ValueError, match="an allowance needs plan_prices or plan_price"):
        settings.set_platform("kling", {"billing": "allowance"})
    with pytest.raises(UnknownSettingError):
        settings.set_platform("nowhere", {"billing": "per_use"})
    with pytest.raises(ValueError, match="isn't charged by seconds; its meters are frames"):
        settings.set_rates("sync/sync-3", "per_use", {"seconds": 1})
    with pytest.raises(UnknownSettingError):
        settings.set_rates("kling/kling-9", "per_use", {"seconds": 1})
    with pytest.raises(ValueError, match="shares the sync group's limit"):
        settings.set_limit("sync/sync-3", {"at_once": 2})
    with pytest.raises(UnknownSettingError):
        settings.set_limit("cloud", {"at_once": 2})
    assert settings.own() == []


def test_a_limits_null_clears_the_files_field(settings):
    settings.set_limit("anthropic/claude-haiku-5-5", {"per_minute": None, "at_once": 4})

    assert settings.current_limits().limit_for(model("anthropic/claude-haiku-5-5")) == Limit(
        "anthropic/claude-haiku-5-5", at_once=4
    )


def test_a_stored_setting_that_cant_be_used_is_left_out_and_listed(settings, db_sessions):
    with db_sessions.begin() as session:
        session.add(DeploymentSettingRow(kind="limit", name="old-group", value={"at_once": 2}))
    settings.set_limit("sync", {"at_once": 2})

    [unused] = settings.unused()
    assert (unused.kind, unused.name) == ("limit", "old-group")
    assert "No group 'old-group'" in unused.reason
    assert settings.current_limits().limit_for(model("sync/sync-3")).at_once == 2


def test_a_change_of_prices_doesnt_ask_providers_for_their_plans_again(db_sessions):
    asked = []

    def subscription_of(model):
        asked.append(model.platform)
        return Subscription("creator", 100_000)

    settings = DeploymentSettings(db_sessions, plans=Plans(subscription_of))
    speech = model("elevenlabs/eleven_v4")
    assert settings.current_prices().cost(speech, {"credits": 1000}) == Priced(Decimal("0.22"))

    settings.set_platform("elevenlabs", {"billing": "allowance", "plan_prices": {"creator": 11}})

    assert settings.current_prices().cost(speech, {"credits": 1000}) == Priced(Decimal("0.11"))
    assert asked == ["elevenlabs"]


def test_the_tables_say_where_each_value_comes_from(settings, users):
    user = users.create_user("owner", "owner-password")
    settings.set_rates(KLING, "per_use", {"seconds": 0.12}, user_id=user.id)
    settings.set_limit("sync", {"at_once": 3})

    kling = next(each for each in settings.price_table() if each.platform == "kling")
    [video] = kling.models
    [seconds] = video.meters
    assert (kling.provider, kling.editable, kling.own, kling.plan and kling.plan.billing) == (
        "Kling", True, None, "per_use",
    )
    assert (seconds.meter, seconds.per, seconds.file, seconds.own, seconds.rate) == ("seconds", 1, 0.157, 0.12, 0.12)
    assert (video.own_billings, video.updated_by) == (["per_use"], "owner")
    local = next(each for each in settings.price_table() if each.platform == "local")
    assert (local.provider, local.editable) == ("Local", False)
    opus = next(each for each in settings.price_table() if each.platform == "anthropic").models[0]
    assert [(meter.meter, meter.per) for meter in opus.meters] == [
        ("input_tokens", 1_000_000), ("output_tokens", 1_000_000),
    ]

    groups, models = settings.limit_table()
    sync = next(each for each in groups if each.name == "sync")
    assert (sync.models, sync.file and sync.file.at_once, sync.own, sync.limit.at_once) == (
        ["sync/lipsync-2", "sync/lipsync-2-pro", "sync/sync-3"], 1, {"at_once": 3}, 3,
    )
    assert "sync/sync-3" not in {each.name for each in models}
    unlisted = next(each for each in models if each.name == KLING)
    assert (unlisted.file, unlisted.limit.at_once) == (None, 1)


def test_a_call_keeps_the_price_it_was_made_at_and_estimates_follow_a_change(store, keys, db_sessions, tmp_path):
    # The mock's text model, priced per use (the tracked file has it fake, which can't be changed).
    prices_file = tmp_path / "prices.toml"
    prices_file.write_text('[platforms.mock]\nbilling = "per_use"\n')
    settings = DeploymentSettings(db_sessions, prices_file=prices_file)
    pipeline = Pipeline(store, keys=keys, settings=settings)
    settings.set_rates("mock/mock-text", "per_use", {"input_tokens": 0.001, "output_tokens": 0.002})
    project_id = pipeline.create_project("Priced", "A keeper hears a signal").id
    pipeline.run(project_id, pipeline.new_scene(project_id), "script")
    with db_sessions() as session:
        made_at = session.scalars(select(ChargeRow)).one().cost
    assert made_at is not None and made_at > 0

    settings.set_rates("mock/mock-text", "per_use", {"input_tokens": 0.01, "output_tokens": 0.02})

    with db_sessions() as session:
        assert session.scalars(select(ChargeRow)).one().cost == made_at
    assert pipeline.ledger.project_spending(project_id).total.cost == made_at
    assert pipeline.prices.current_prices().rates("mock/mock-text") == {"input_tokens": 0.01, "output_tokens": 0.02}


# Plans


def plans_reporting(subscription):
    def subscription_of(model):
        if isinstance(subscription, Exception):
            raise subscription
        return subscription if model.platform == "elevenlabs" else None

    return Plans(subscription_of)


def plan_of(settings, platform, today=date(2027, 1, 1)):
    return next(each for each in settings.plan_table(today) if each.platform == platform)


def test_a_plan_says_what_its_provider_reports_and_warns_when_little_is_left(db_sessions):
    renews = datetime(2027, 1, 15, tzinfo=UTC)
    plan = Subscription("creator", 100_000, used=95_000, renews_at=renews)
    settings = DeploymentSettings(db_sessions, plans=plans_reporting(plan))

    eleven = plan_of(settings, "elevenlabs")

    assert eleven.reported is not None
    assert (eleven.billing, eleven.reported.name, eleven.reported.left, eleven.price) == (
        "allowance", "creator", 5_000, 22,
    )
    assert eleven.warnings == ["ElevenLabs reports 5,000 of 100,000 left; it renews on 2027-01-15."]


def test_a_plan_that_cant_be_read_says_so_without_the_providers_words(db_sessions):
    settings = DeploymentSettings(db_sessions, plans=plans_reporting(RuntimeError("missing user_read")))

    eleven = plan_of(settings, "elevenlabs")

    assert eleven.reported is None
    assert eleven.report_error is not None and eleven.report_error.startswith("ElevenLabs's plan couldn't be read")
    assert "user_read" not in eleven.report_error


def test_a_pack_that_ends_is_warned_of_and_one_that_ended_says_its_calls_arent_priced(db_sessions):
    settings = DeploymentSettings(db_sessions, plans=plans_reporting(None))
    settings.set_platform("byteplus", {
        "billing": "allowance", "plan_price": 32, "allowance": 5_000_000, "ends_on": "2027-01-05",
    })

    soon = plan_of(settings, "byteplus", date(2027, 1, 1))
    assert soon.ends_on == date(2027, 1, 5)
    assert soon.warnings == [
        "The plan ends on 2027-01-05.",
        "No rates are set by allowance for dola-seedream-5-5-261028, dreamina-seedance-2-5-260628.",
    ]
    settings.set_rates(SEEDANCE, "allowance", {"tokens": 1})
    ended = plan_of(settings, "byteplus", date(2027, 1, 6))
    # Seedream's images aren't in Seedance's pack, so they have no rate in it.
    assert ended.warnings == [
        "The plan ended on 2027-01-05: calls aren't priced until it's switched to per use or the new plan is entered.",
        "No rates are set by allowance for dola-seedream-5-5-261028.",
    ]


def test_a_plan_whose_reported_name_isnt_priced_says_so(db_sessions):
    settings = DeploymentSettings(db_sessions, plans=plans_reporting(Subscription("enterprise", 5_000_000, used=0)))

    enterprise = plan_of(settings, "elevenlabs")
    assert enterprise.warnings == ["The account is on the enterprise plan, whose price isn't set."]
    assert enterprise.price is None


def test_a_reported_end_is_the_plans_unless_one_was_entered(db_sessions):
    package = Subscription("Trial pack", 64, used=10, ends_at=datetime(2027, 1, 9, 9, 44, tzinfo=UTC))
    plans = Plans(lambda model: package if model.platform == "kling" else None)
    settings = DeploymentSettings(db_sessions, plans=plans)
    settings.set_platform("kling", {"billing": "allowance", "plan_price": 0})
    settings.set_rates(KLING, "allowance", {"seconds": 1})

    assert plan_of(settings, "kling", date(2027, 1, 5)).warnings == ["Kling says it ends on 2027-01-09."]
    assert plan_of(settings, "kling", date(2027, 1, 10)).warnings == [
        "Kling says the plan ended on 2027-01-09: calls aren't priced until it's switched to per use or the new plan "
        "is entered.",
    ]


def test_platforms_billed_per_use_without_reports_have_no_plan(settings):
    assert "sync" not in {each.platform for each in settings.plan_table(date(2027, 1, 1))}


def test_checking_a_plan_asks_its_provider_again(db_sessions):
    asked = []

    def subscription_of(model):
        asked.append(model.platform)
        return Subscription("creator", 100_000, used=0)

    settings = DeploymentSettings(db_sessions, plans=Plans(subscription_of))
    settings.plan_table(date(2027, 1, 1))
    settings.plan_table(date(2027, 1, 1))
    assert asked.count("elevenlabs") == 1

    settings.check_plan("elevenlabs")
    assert asked.count("elevenlabs") == 2
