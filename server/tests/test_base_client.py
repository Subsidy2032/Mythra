import pytest
from conftest import use_api_keys

from server.clients import base_client
from server.clients.api_keys import ApiKey, KeyCheck, UnreadableApiKeyError
from server.clients.base_client import BaseClient, InputT, OutputT
from server.constants import ai_platforms

TEXT = ai_platforms.ModelType.TEXT
VIDEO = ai_platforms.ModelType.VIDEO
# The real lookup of a client's libraries, which every test but one has replaced (conftest.missing_libraries).
real_importable = base_client._importable


def text_model(platform):
    return ai_platforms.Model(platform, f"{platform}-text", TEXT)


def video_model(platform):
    return ai_platforms.Model(platform, f"{platform}-video", VIDEO)


@pytest.fixture(autouse=True)
def isolated_registry(monkeypatch):
    """Give each test its own copy of the registries so test clients don't leak between tests."""
    monkeypatch.setattr(BaseClient, "_registry", dict(BaseClient._registry))
    monkeypatch.setattr(BaseClient, "_platforms", dict(BaseClient._platforms))
    monkeypatch.setattr(BaseClient, "_api_keys", dict(BaseClient._api_keys))


@pytest.fixture
def platform():
    return "alpha"


@pytest.fixture
def other_platform():
    return "beta"


def make_video_client(platform):
    class VideoClient(BaseClient[str, bytes], platform=platform, model_type=VIDEO):
        def generate(self, input_data: str, seed: int | None = None) -> bytes:
            return f"{self.model.id}: {input_data}".encode()

    return VideoClient


def test_subclass_registers_itself(platform):
    client_class = make_video_client(platform)
    assert BaseClient.get_client_class(platform, VIDEO) is client_class


def test_subclass_gets_platform_and_model_type(platform):
    client_class = make_video_client(platform)
    assert client_class.platform == platform
    assert client_class.model_type is VIDEO


def test_same_platform_different_types_register_separately(platform):
    video_class = make_video_client(platform)

    class TextClient(BaseClient, platform=platform, model_type=TEXT):
        def generate(self, input_data, seed=None):
            return input_data

    assert BaseClient.get_client_class(platform, VIDEO) is video_class
    assert BaseClient.get_client_class(platform, TEXT) is TextClient


def test_same_type_different_platforms_register_separately(platform, other_platform):
    client_class = make_video_client(platform)
    other_client_class = make_video_client(other_platform)

    assert BaseClient.get_client_class(platform, VIDEO) is client_class
    assert BaseClient.get_client_class(other_platform, VIDEO) is other_client_class


def test_intermediate_base_is_not_registered_but_its_subclass_is(platform):
    registry_before = dict(BaseClient._registry)

    class IntermediateBase(BaseClient):
        pass

    assert BaseClient._registry == registry_before

    class VideoClient(IntermediateBase, platform=platform, model_type=VIDEO):
        def generate(self, input_data, seed=None):
            return input_data

    assert BaseClient.get_client_class(platform, VIDEO) is VideoClient


def test_platform_only_base_sets_platform_but_is_not_registered(platform):
    registry_before = dict(BaseClient._registry)

    class PlatformBase(BaseClient, platform=platform):
        pass

    assert PlatformBase.platform == platform
    assert BaseClient._registry == registry_before


def test_subclass_of_platform_base_inherits_platform_and_registers(platform):
    class PlatformBase(BaseClient[InputT, OutputT], platform=platform):
        def shared(self):
            return "shared platform logic"

    class VideoClient(PlatformBase[str, str], model_type=VIDEO):
        def generate(self, input_data, seed=None):
            return input_data

    assert VideoClient.platform == platform
    assert BaseClient.get_client_class(platform, VIDEO) is VideoClient
    assert VideoClient(video_model(platform)).shared() == "shared platform logic"


def test_platform_base_cannot_be_instantiated(platform):
    class PlatformBase(BaseClient, platform=platform):
        pass

    with pytest.raises(TypeError):
        PlatformBase(video_model(platform))  # pyright: ignore[reportAbstractUsage]


def test_subclass_may_redeclare_the_same_platform(platform):
    class PlatformBase(BaseClient, platform=platform):
        pass

    class VideoClient(PlatformBase, platform=platform, model_type=VIDEO):
        def generate(self, input_data, seed=None):
            return input_data

    assert BaseClient.get_client_class(platform, VIDEO) is VideoClient


def test_subclass_declaring_a_different_platform_fails(platform, other_platform):
    class PlatformBase(BaseClient, platform=platform):
        pass

    with pytest.raises(base_client.PlatformMismatchError):
        type("Mismatched", (PlatformBase,), {}, platform=other_platform, model_type=TEXT)


def test_model_type_without_any_platform_fails():
    with pytest.raises(base_client.MissingPlatformError):
        type("NoPlatform", (BaseClient,), {}, model_type=VIDEO)


def test_duplicate_registration_fails_and_keeps_original(platform):
    original = make_video_client(platform)

    with pytest.raises(base_client.DuplicateClientError):
        type("Duplicate", (BaseClient,), {}, platform=platform, model_type=VIDEO)

    assert BaseClient.get_client_class(platform, VIDEO) is original


def test_duplicate_through_platform_base_fails(platform):
    make_video_client(platform)

    class PlatformBase(BaseClient, platform=platform):
        pass

    with pytest.raises(base_client.DuplicateClientError):
        type("Duplicate", (PlatformBase,), {}, model_type=VIDEO)


def test_lookup_of_unregistered_pair_fails(platform):
    with pytest.raises(base_client.ClientNotFoundError):
        BaseClient.get_client_class(platform, ai_platforms.ModelType.IMAGE)


def test_client_accepts_matching_model(platform):
    client = make_video_client(platform)(video_model(platform))
    assert client.model == video_model(platform)


def test_client_rejects_model_of_wrong_type(platform):
    with pytest.raises(base_client.ModelMismatchError):
        make_video_client(platform)(text_model(platform))


def test_client_rejects_model_of_wrong_platform(platform, other_platform):
    with pytest.raises(base_client.ModelMismatchError):
        make_video_client(platform)(video_model(other_platform))


def test_generate_returns_output(platform):
    client = make_video_client(platform)(video_model(platform))
    assert client.generate("a sunset") == b"alpha-video: a sunset"


def test_a_client_without_its_libraries_isnt_installed(platform, missing_libraries):
    class NeedsAlpha(BaseClient[str, bytes], platform=platform, model_type=VIDEO):
        LIBRARIES = ("alpha_engine",)
        WITHOUT_LIBRARIES = "Needs alpha's engine"

        def generate(self, input_data: str, seed: int | None = None) -> bytes:
            return b""

    class NeedsNothing(BaseClient[str, str], platform=platform, model_type=TEXT):
        def generate(self, input_data: str, seed: int | None = None) -> str:
            return ""

    assert BaseClient.not_installed(platform, VIDEO) is None
    NeedsAlpha(video_model(platform))

    missing_libraries.add("alpha_engine")
    assert BaseClient.not_installed(platform, VIDEO) == "Needs alpha's engine"
    with pytest.raises(base_client.NotInstalledError, match="Needs alpha's engine"):
        NeedsAlpha(video_model(platform))
    assert BaseClient.not_installed(platform, TEXT) is None
    NeedsNothing(text_model(platform))
    assert BaseClient.not_installed("nobody", VIDEO) is None


def test_libraries_are_found_where_they_would_be_imported_from(platform, other_platform, monkeypatch):
    monkeypatch.setattr(base_client, "_importable", real_importable)

    class NeedsJson(BaseClient[str, bytes], platform=platform, model_type=VIDEO):
        LIBRARIES = ("json",)

        def generate(self, input_data: str, seed: int | None = None) -> bytes:
            return b""

    class NeedsNoSuchLibrary(BaseClient[str, bytes], platform=other_platform, model_type=VIDEO):
        LIBRARIES = ("mythra_no_such_library",)

        def generate(self, input_data: str, seed: int | None = None) -> bytes:
            return b""

    assert BaseClient.not_installed(platform, VIDEO) is None
    assert BaseClient.not_installed(other_platform, VIDEO) == BaseClient.WITHOUT_LIBRARIES


def test_a_demo_says_its_own_reason_first(platform, other_platform, missing_libraries):
    class NeedsAlpha(BaseClient[str, bytes], platform=other_platform, model_type=VIDEO):
        LIBRARIES = ("alpha_engine",)

        def generate(self, input_data: str, seed: int | None = None) -> bytes:
            return b""

    missing_libraries.add("alpha_engine")
    BaseClient.use_platforms({platform}, "Not here")
    with pytest.raises(base_client.PlatformNotRunError, match="Not here") as caught:
        NeedsAlpha(video_model(other_platform))
    assert type(caught.value) is base_client.PlatformNotRunError


def test_base_client_cannot_be_instantiated(platform):
    with pytest.raises(TypeError):
        BaseClient(video_model(platform))  # pyright: ignore[reportAbstractUsage]


def test_client_without_generate_cannot_be_instantiated(platform):
    class NoGenerate(BaseClient, platform=platform, model_type=VIDEO):
        pass

    with pytest.raises(TypeError, match="generate"):
        NoGenerate(video_model(platform))  # pyright: ignore[reportAbstractUsage]


# Declared models and platform details


def client_listing(platform, *models, model_type=VIDEO, name="Listing"):
    return type(name, (BaseClient,), {"MODELS": models, "generate": lambda self, input_data, seed=None: input_data},
                platform=platform, model_type=model_type)


def test_declared_models_and_their_platforms(platform, other_platform):
    class PlatformBase(BaseClient, platform=platform, default_voice="calm", api_key=ApiKey("Alpha")):
        pass

    type("AlphaVideo", (PlatformBase,), {"MODELS": (video_model(platform),)}, model_type=VIDEO)
    type("AlphaText", (PlatformBase,), {"MODELS": (text_model(platform),)}, model_type=TEXT)
    client_listing(other_platform, video_model(other_platform))

    declared = BaseClient.declared_models()
    assert {text_model(platform), video_model(platform), video_model(other_platform)} <= set(declared)
    assert declared == sorted(declared, key=lambda model: (model.platform, model.id))
    platforms = {p.name: p for p in BaseClient.declared_platforms()}
    assert platforms[platform] == ai_platforms.Platform(platform, default_voice="calm")
    assert platforms[other_platform] == ai_platforms.Platform(other_platform)


def test_a_platform_without_models_isnt_declared(platform):
    make_video_client(platform)
    assert platform not in {p.name for p in BaseClient.declared_platforms()}


def test_listing_a_model_of_another_type_or_platform_fails(platform, other_platform):
    with pytest.raises(base_client.DeclaredModelError, match="lists alpha/alpha-text"):
        client_listing(platform, text_model(platform))
    with pytest.raises(base_client.DeclaredModelError, match="lists beta/beta-video"):
        client_listing(platform, video_model(other_platform))
    assert (platform, VIDEO) not in BaseClient._registry


def test_a_client_runs_the_models_it_lists(platform, other_platform):
    client_listing(platform, video_model(platform))

    assert BaseClient.has_client(video_model(platform))
    assert not BaseClient.has_client(ai_platforms.Model(platform, "dropped", VIDEO))
    # No client is registered for these: another type's, and another platform's.
    assert not BaseClient.has_client(text_model(platform))
    assert not BaseClient.has_client(video_model(other_platform))


def test_retired_and_default_are_left_to_the_database(platform):
    for model in (ai_platforms.Model(platform, "old", VIDEO, retired=True),
                  ai_platforms.Model(platform, "chosen", VIDEO, is_default=True)):
        with pytest.raises(base_client.DeclaredModelError, match="the database decides"):
            client_listing(platform, model)


def test_a_model_id_is_listed_once_per_platform(platform):
    with pytest.raises(base_client.DeclaredModelError, match="already has that ID"):
        client_listing(platform, video_model(platform), video_model(platform))

    client_listing(platform, ai_platforms.Model(platform, "shared", VIDEO))
    with pytest.raises(base_client.DeclaredModelError, match="already has that ID"):
        client_listing(platform, ai_platforms.Model(platform, "shared", TEXT), model_type=TEXT, name="Text")


def test_platform_details_need_a_declared_platform(platform):
    class PlatformBase(BaseClient, platform=platform):
        pass

    with pytest.raises(base_client.PlatformDetailsError, match="without declaring its platform"):
        type("Detailed", (PlatformBase,), {}, default_voice="calm")


def test_clients_may_repeat_but_not_change_platform_details(platform):
    type("First", (BaseClient,), {}, platform=platform, api_key=ApiKey("Alpha"), default_voice="calm")
    type("Repeating", (BaseClient,), {}, platform=platform, api_key=ApiKey("Alpha"), default_voice="calm")

    with pytest.raises(base_client.PlatformDetailsError, match="Alpha Inc"):
        type("OtherKey", (BaseClient,), {}, platform=platform, api_key=ApiKey("Alpha Inc"))
    with pytest.raises(base_client.PlatformDetailsError, match="default voice loud"):
        type("OtherVoice", (BaseClient,), {}, platform=platform, default_voice="loud")


def keyed_client(platform, check=None):
    class PlatformBase(BaseClient[InputT, OutputT], platform=platform, api_key=ApiKey("Alpha", "A test key")):
        pass

    bases = (PlatformBase, KeyCheck) if check else (PlatformBase,)
    methods: dict[str, object] = {"generate": lambda self, input_data, seed=None: input_data}
    if check:
        methods["check_key"] = classmethod(lambda cls, key: check(key))
    VideoClient = type("VideoClient", bases, methods, model_type=VIDEO)
    return VideoClient(video_model(platform))


def test_api_key_comes_from_the_key_source(platform, monkeypatch):
    use_api_keys(monkeypatch, alpha="saved-key")
    assert keyed_client(platform).api_key() == "saved-key"


def test_a_missing_api_key_says_to_set_it_in_settings(platform):
    with pytest.raises(base_client.MissingApiKeyError) as caught:
        keyed_client(platform).api_key()
    assert (caught.value.kind, caught.value.api_key) == ("setup", "missing")
    assert caught.value.message == "Alpha's API key isn't set. Add it in Settings to use its models."


def test_a_key_that_cant_be_read_says_to_enter_it_again(platform, monkeypatch):
    class Unreadable:
        def key_for(self, platform):
            raise UnreadableApiKeyError("encrypted with another secret key file")

    monkeypatch.setattr(BaseClient, "_key_source", Unreadable())
    with pytest.raises(base_client.MissingApiKeyError) as caught:
        keyed_client(platform).api_key()
    assert caught.value.api_key == "unreadable"
    assert "Enter it again in Settings" in caught.value.message


def test_a_platform_that_takes_no_key_says_so(platform):
    with pytest.raises(base_client.MissingApiKeyError, match="api_key"):
        make_video_client(platform)(video_model(platform)).api_key()


def test_the_platforms_that_take_keys_and_how_to_check_one(platform, other_platform):
    checked = []
    keyed_client(platform, check=checked.append)
    make_video_client(other_platform)

    assert BaseClient.key_platforms()[platform] == ApiKey("Alpha", "A test key")
    assert other_platform not in BaseClient.key_platforms()
    check = BaseClient.key_check(platform)
    assert check is not None
    check("typed-key")
    assert checked == ["typed-key"]
    assert BaseClient.key_check(other_platform) is None


def test_every_platform_that_takes_a_key_can_check_it():
    assert set(BaseClient.key_platforms()) == {
        "anthropic", "byteplus", "elevenlabs", "google", "kling", "openai", "openrouter", "sync",
    }
    assert all(BaseClient.key_check(platform) for platform in BaseClient.key_platforms())
