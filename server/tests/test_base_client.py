import pytest

from server.clients import base_client
from server.clients.base_client import BaseClient, InputT, OutputT
from server.constants import ai_platforms

TEXT = ai_platforms.ModelType.TEXT
VIDEO = ai_platforms.ModelType.VIDEO


def make_platform(name):
    """A platform with one text and one video model, independent of the real platform data."""
    return type(
        f"{name.title()}Platform",
        (ai_platforms.AIPlatform,),
        {
            "NAME": name,
            "TEXT_MODEL": ai_platforms.Model(f"{name}-text", TEXT),
            "VIDEO_MODEL": ai_platforms.Model(f"{name}-video", VIDEO),
        },
    )


@pytest.fixture(autouse=True)
def isolated_registry(monkeypatch):
    """Give each test its own copy of the registry so test clients don't leak between tests."""
    monkeypatch.setattr(BaseClient, "_registry", dict(BaseClient._registry))


@pytest.fixture
def platform():
    return make_platform("alpha")


@pytest.fixture
def other_platform():
    return make_platform("beta")


def make_video_client(platform):
    class VideoClient(BaseClient[str, bytes], platform=platform, model_type=VIDEO):
        def generate(self, input_data: str) -> bytes:
            return f"{self.model.id}: {input_data}".encode()

    return VideoClient


def test_subclass_registers_itself(platform):
    client_class = make_video_client(platform)
    assert BaseClient.get_client_class(platform, VIDEO) is client_class


def test_subclass_gets_platform_and_model_type(platform):
    client_class = make_video_client(platform)
    assert client_class.platform is platform
    assert client_class.model_type is VIDEO


def test_same_platform_different_types_register_separately(platform):
    video_class = make_video_client(platform)

    class TextClient(BaseClient, platform=platform, model_type=TEXT):
        def generate(self, input_data):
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
        def generate(self, input_data):
            return input_data

    assert BaseClient.get_client_class(platform, VIDEO) is VideoClient


def test_platform_only_base_sets_platform_but_is_not_registered(platform):
    registry_before = dict(BaseClient._registry)

    class PlatformBase(BaseClient, platform=platform):
        pass

    assert PlatformBase.platform is platform
    assert BaseClient._registry == registry_before


def test_subclass_of_platform_base_inherits_platform_and_registers(platform):
    class PlatformBase(BaseClient[InputT, OutputT], platform=platform):
        def shared(self):
            return "shared platform logic"

    class VideoClient(PlatformBase[str, str], model_type=VIDEO):
        def generate(self, input_data):
            return input_data

    assert VideoClient.platform is platform
    assert BaseClient.get_client_class(platform, VIDEO) is VideoClient
    assert VideoClient(platform.VIDEO_MODEL).shared() == "shared platform logic"


def test_platform_base_cannot_be_instantiated(platform):
    class PlatformBase(BaseClient, platform=platform):
        pass

    with pytest.raises(TypeError):
        PlatformBase(platform.VIDEO_MODEL)


def test_subclass_may_redeclare_the_same_platform(platform):
    class PlatformBase(BaseClient, platform=platform):
        pass

    class VideoClient(PlatformBase, platform=platform, model_type=VIDEO):
        def generate(self, input_data):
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
    client = make_video_client(platform)(platform.VIDEO_MODEL)
    assert client.model is platform.VIDEO_MODEL


def test_client_rejects_model_of_wrong_type(platform):
    with pytest.raises(base_client.ModelMismatchError):
        make_video_client(platform)(platform.TEXT_MODEL)


def test_client_rejects_model_of_wrong_platform(platform, other_platform):
    with pytest.raises(base_client.ModelMismatchError):
        make_video_client(platform)(other_platform.VIDEO_MODEL)


def test_generate_returns_output(platform):
    client = make_video_client(platform)(platform.VIDEO_MODEL)
    assert client.generate("a sunset") == b"alpha-video: a sunset"


def test_base_client_cannot_be_instantiated(platform):
    with pytest.raises(TypeError):
        BaseClient(platform.VIDEO_MODEL)


def test_client_without_generate_cannot_be_instantiated(platform):
    class NoGenerate(BaseClient, platform=platform, model_type=VIDEO):
        pass

    with pytest.raises(TypeError, match="generate"):
        NoGenerate(platform.VIDEO_MODEL)
