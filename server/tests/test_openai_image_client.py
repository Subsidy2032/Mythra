import base64
import io
import json
import urllib.error
import urllib.request
from email.message import Message

import pytest

from server import config
from server.clients.base_client import BaseClient, MissingApiKeyError
from server.clients.openai_client import openai_api
from server.clients.openai_client.openai_image_client import SIZES, OpenAIImageClient
from server.clients.payloads import ImageInput
from server.clients.usage import Size
from server.constants.ai_platforms import ModelType

SUNBURST, FLARE = OpenAIImageClient.MODELS
PNG = b"\x89PNG\r\n\x1a\n reference"
JPEG = b"\xff\xd8\xff reference"
IMAGE = b"\x89PNG\r\n\x1a\n made by the model"


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


class Response(io.BytesIO):
    """An HTTP response with a JSON body, as urlopen returns it."""

    def __init__(self, answer):
        super().__init__(json.dumps(answer).encode())

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


@pytest.fixture(autouse=True)
def api_key(monkeypatch, tmp_path):
    """OPENAI_API_KEY set to "test-key", and an empty .env instead of the repo's."""
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / ".env")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")


@pytest.fixture
def requests(monkeypatch):
    """Replaces the OpenAI API with recording each request (and its JSON body) and answering with IMAGE."""
    sent = []

    def fake_urlopen(request, timeout):
        sent.append((request, json.loads(request.data)))
        return Response({"created": 0, "data": [{"b64_json": b64(IMAGE)}], "output_format": "png"})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return sent


def refusing(monkeypatch, status, error):
    def refuse(request, timeout):
        raise urllib.error.HTTPError(request.full_url, status, "Refused", Message(), Response({"error": error}))

    monkeypatch.setattr(urllib.request, "urlopen", refuse)


def test_registered_for_openai_images():
    assert BaseClient.get_client_class("openai", ModelType.IMAGE) is OpenAIImageClient
    assert [model.id for model in OpenAIImageClient.MODELS] == ["gpt-image-2.5-sunburst", "gpt-image-2.5-flare"]


def test_a_prompt_alone_is_generated(requests):
    image = OpenAIImageClient(SUNBURST).generate(ImageInput("A lighthouse at dusk", aspect_ratio="16:9"))

    assert image == IMAGE
    [(request, body)] = requests
    assert request.full_url == "https://api.openai.com/v1/images/generations"
    assert request.get_header("Authorization") == "Bearer test-key"
    assert body == {
        "model": "gpt-image-2.5-sunburst",
        "prompt": "A lighthouse at dusk",
        "size": "1536x864",
        "quality": "high",
        "output_format": "png",
        "n": 1,
    }


def test_reference_images_go_to_the_edits_endpoint_in_order(requests):
    OpenAIImageClient(FLARE).generate(ImageInput("Mara holds the bottle", (PNG, JPEG), "9:16"))

    [(request, body)] = requests
    assert request.full_url == "https://api.openai.com/v1/images/edits"
    assert body["model"] == "gpt-image-2.5-flare"
    assert body["size"] == "864x1536"
    assert body["images"] == [
        {"image_url": f"data:image/png;base64,{b64(PNG)}"},
        {"image_url": f"data:image/jpeg;base64,{b64(JPEG)}"},
    ]


def test_without_an_aspect_ratio_it_is_square(requests):
    OpenAIImageClient(SUNBURST).generate(ImageInput("A bottle"))
    assert requests[0][1]["size"] == "1024x1024"


@pytest.mark.parametrize("ratio", SUNBURST.aspect_ratios)
def test_every_size_is_one_the_api_takes(ratio):
    width, height = SIZES[ratio]
    across, down = (int(part) for part in ratio.split(":"))
    assert width % 16 == 0 and height % 16 == 0
    assert width * down == height * across
    assert 655_360 <= width * height <= 8_294_400


def test_an_unknown_image_type_is_refused_before_calling(requests):
    with pytest.raises(ValueError, match="PNG, JPEG and WebP"):
        OpenAIImageClient(SUNBURST).generate(ImageInput("A bottle", (b"GIF89a",)))
    assert not requests


def test_an_answer_without_an_image_fails(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: Response({"created": 0, "data": []}))

    with pytest.raises(openai_api.OpenAIApiError, match="without an image"):
        OpenAIImageClient(SUNBURST).generate(ImageInput("A bottle"))


def test_a_refused_request_gives_the_apis_message_and_code(monkeypatch):
    error = {"message": "Your request was rejected by the safety system.", "code": "moderation_blocked"}
    refusing(monkeypatch, 400, error)

    with pytest.raises(
        openai_api.OpenAIApiError,
        match=r"refused gpt-image-2\.5-sunburst \(HTTP 400\): Your request was rejected .*\(moderation_blocked\)",
    ):
        OpenAIImageClient(SUNBURST).generate(ImageInput("A bottle"))


def test_says_when_the_api_isnt_reachable(monkeypatch):
    def unreachable(request, timeout):
        raise urllib.error.URLError("Name or service not known")

    monkeypatch.setattr(urllib.request, "urlopen", unreachable)

    with pytest.raises(openai_api.OpenAIApiError, match="isn't reachable: Name or service not known"):
        OpenAIImageClient(SUNBURST).generate(ImageInput("A bottle"))


def test_without_a_key_says_where_to_set_it(requests, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")

    with pytest.raises(MissingApiKeyError, match=r"Set OPENAI_API_KEY in \.env to use openai models"):
        OpenAIImageClient(SUNBURST).generate(ImageInput("A bottle"))
    assert not requests


def test_reports_the_tokens_the_answer_says_it_used(monkeypatch):
    def answer(request, timeout):
        return Response({"data": [{"b64_json": b64(IMAGE)}], "usage": {
            "input_tokens": 1300, "input_tokens_details": {"text_tokens": 40, "image_tokens": 1260},
            "output_tokens": 5200, "total_tokens": 6500,
        }})

    monkeypatch.setattr(urllib.request, "urlopen", answer)
    client = OpenAIImageClient(FLARE)
    client.generate(ImageInput("A mug", reference_images=(PNG,)))

    assert client.usage == {"input_text_tokens": 40, "input_image_tokens": 1260, "output_tokens": 5200}


def test_an_answer_without_usage_reports_none(requests):
    client = OpenAIImageClient(FLARE)
    client.generate(ImageInput("A mug"))

    assert client.usage is None


def test_estimates_the_images_tokens_and_leaves_references_to_earlier_calls():
    client = OpenAIImageClient(FLARE)

    assert client.expected_usage(Size(chars=40)) == {
        "input_text_tokens": 10, "output_tokens": 5265, "input_image_tokens": 0,
    }
    assert "input_image_tokens" not in client.expected_usage(Size(chars=40, images=2))
