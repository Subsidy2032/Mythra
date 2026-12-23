import base64
import io
import json
import urllib.error
import urllib.request
from email.message import Message
from types import SimpleNamespace

import pytest
from conftest import use_api_keys

from server.clients.base_client import BaseClient
from server.clients.byteplus_client import modelark_api
from server.clients.byteplus_client.byteplus_image_client import BytePlusImageClient
from server.clients.payloads import ImageInput
from server.clients.usage import Size
from server.constants.ai_platforms import ModelType

[MODEL] = BytePlusImageClient.MODELS
PNG = b"\x89PNG\r\n\x1a\n made"
REFERENCE = b"\x89PNG\r\n\x1a\n reference"
JPEG = b"\xff\xd8\xff reference"
IMAGES_URL = f"{modelark_api.API_URL}/images/generations"
ANSWER = {
    "model": MODEL.id,
    "created": 0,
    "data": [{"b64_json": base64.b64encode(PNG).decode(), "size": "2048x1152", "output_format": "png",
              "background": "opaque"}],
    "usage": {"generated_images": 1, "input_images": 2, "output_tokens": 9216, "total_tokens": 9216},
}


class Response(io.BytesIO):
    """An HTTP response, as urlopen returns it."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    use_api_keys(monkeypatch, byteplus="test-key")


@pytest.fixture
def api(monkeypatch):
    """Replaces ModelArk: every request is answered with answer (ANSWER unless a test sets another)."""
    fake = SimpleNamespace(requests=[], answer=ANSWER)

    def fake_urlopen(request, timeout):
        fake.requests.append(request)
        return Response(json.dumps(fake.answer).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return fake


def sent_body(api) -> dict:
    return json.loads(api.requests[0].data)


def data_url(media_type: str, data: bytes) -> str:
    return f"data:{media_type};base64,{base64.b64encode(data).decode()}"


def test_registered_for_byteplus_images():
    assert BaseClient.get_client_class("byteplus", ModelType.IMAGE) is BytePlusImageClient
    assert MODEL.id == "dola-seedream-5-5-261028"
    assert (MODEL.max_reference_images, MODEL.supports_seed) == (10, False)
    assert "16:9" in MODEL.aspect_ratios and "21:9" in MODEL.aspect_ratios


def test_asks_for_a_png_of_the_aspect_ratios_size_without_a_watermark(api):
    image = BytePlusImageClient(MODEL).generate(ImageInput("A lighthouse at dusk", aspect_ratio="16:9"))

    [request] = api.requests
    assert (request.full_url, request.get_method()) == (IMAGES_URL, "POST")
    assert request.get_header("Authorization") == "Bearer test-key"
    assert sent_body(api) == {
        "model": "dola-seedream-5-5-261028",
        "prompt": "A lighthouse at dusk",
        "size": "2048x1152",
        "response_format": "b64_json",
        "output_format": "png",
        "background": "opaque",
        "watermark": False,
    }
    assert image == PNG


def test_sends_reference_images_in_order(api):
    BytePlusImageClient(MODEL).generate(ImageInput("Mara at the door", reference_images=(REFERENCE, JPEG)))

    body = sent_body(api)
    assert body["image"] == [data_url("image/png", REFERENCE), data_url("image/jpeg", JPEG)]
    # Without an aspect ratio, a square.
    assert body["size"] == "1536x1536"


def test_reports_the_images_made_and_sent(api):
    client = BytePlusImageClient(MODEL)
    client.generate(ImageInput("A mug"))
    assert client.usage == {"images": 1, "input_images": 2}

    api.answer = {**ANSWER, "usage": None}
    client.generate(ImageInput("A mug"))
    assert client.usage is None


def test_expects_an_image_and_its_references_before_the_call():
    assert BytePlusImageClient(MODEL).expected_usage(Size(chars=40, images=3)) == {"images": 1, "input_images": 3}


def test_an_answer_without_an_image_says_why(api):
    api.answer = {"data": [], "error": {"code": "OutputImageSensitiveContentDetected", "message": "Not allowed"}}

    with pytest.raises(modelark_api.ModelArkApiError, match="without an image: Not allowed") as caught:
        BytePlusImageClient(MODEL).generate(ImageInput("A mug"))
    assert caught.value.kind == "refused"


def test_a_refused_request_is_sorted_by_its_code(monkeypatch):
    def refuse(request, timeout):
        body = json.dumps({"error": {"code": "ModelNotOpen", "message": "Activate the model"}}).encode()
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", Message(), io.BytesIO(body))

    monkeypatch.setattr(urllib.request, "urlopen", refuse)

    with pytest.raises(modelark_api.ModelArkApiError, match=r"Activate the model \(ModelNotOpen\)") as caught:
        BytePlusImageClient(MODEL).generate(ImageInput("A mug"))
    assert caught.value.kind == "setup"
