import pytest

from server.clients.base_client import BaseClient
from server.clients.local_client import qwen_image
from server.clients.local_client.local_image_client import SIZES, LocalImageClient
from server.clients.payloads import ImageInput
from server.constants.ai_platforms import ModelType

PNG = b"\x89PNG generated"


@pytest.fixture
def model(store):
    """The local image model as seeded in the test database."""
    return store.load_catalog().model("local", "qwen-image-2.1-turbo")


@pytest.fixture
def runs(monkeypatch):
    """Replaces running the model with recording its arguments, so no weights or GPU are needed."""
    calls = []

    def fake_generate(repo, prompt, width, height, reference_images, seed):
        calls.append((repo, prompt, width, height, reference_images, seed))
        return PNG

    monkeypatch.setattr(qwen_image, "generate", fake_generate)
    return calls


def test_registered_for_local_images():
    assert BaseClient.get_client_class("local", ModelType.IMAGE) is LocalImageClient


def test_catalog_ratios_all_have_a_size(model):
    assert model.aspect_ratios
    assert set(model.aspect_ratios) <= SIZES.keys()


def test_sizes_are_multiples_of_32():
    assert all(side % 32 == 0 for size in SIZES.values() for side in size)


def test_runs_the_models_repo_at_the_ratios_size(model, runs):
    references = (b"mara", b"orbit")

    output = LocalImageClient(model).generate(ImageInput("Mara in orbit", references, "16:9"), seed=42)

    assert output == PNG
    assert runs == [("Qwen/Qwen-Image-2.1-Turbo", "Mara in orbit", 1344, 768, references, 42)]


def test_without_a_ratio_or_seed_makes_a_square_with_random_noise(model, runs):
    LocalImageClient(model).generate(ImageInput("Mara in orbit"))

    assert runs == [("Qwen/Qwen-Image-2.1-Turbo", "Mara in orbit", 1024, 1024, (), None)]
