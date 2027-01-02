import base64
import functools
import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from anthropic.types.beta import BetaMessage
from conftest import PROVIDERS_WORDS, use_api_keys

from server.clients.anthropic_client import anthropic_text_client
from server.clients.anthropic_client.anthropic_client import AnthropicClient
from server.clients.anthropic_client.anthropic_text_client import (
    FALLBACK_BETA,
    MAX_TOKENS,
    AnthropicTextClient,
    ClaudeApiError,
    ClaudeRefusalError,
)
from server.clients.base_client import BaseClient, MissingApiKeyError
from server.clients.logged_client import Call, LoggedClient
from server.clients.payloads import TextInput
from server.constants.ai_platforms import ModelType
from server.production.failures import failure_of

OPUS_5_6, OPUS, HAIKU = AnthropicTextClient.MODELS
REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def message(*content, stop_reason="end_turn", stop_details=None, model="claude-opus-5-5", usage=None):
    return BetaMessage.model_validate({
        "id": "msg_1", "type": "message", "role": "assistant", "model": model, "content": list(content),
        "stop_reason": stop_reason, "stop_sequence": None, "stop_details": stop_details,
        "usage": usage or {"input_tokens": 10, "output_tokens": 5},
    })


THINKING = {"type": "thinking", "thinking": "", "signature": "sig"}


def text(value):
    return {"type": "text", "text": value}


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    """anthropic's API key is "test-key"."""
    use_api_keys(monkeypatch, anthropic="test-key")


@pytest.fixture
def claude(monkeypatch):
    """Replaces the SDK's client with one that records each request and answers with answer (a message, or an error
    to raise)."""

    class FakeClaude:
        requests: list[dict] = []
        keys: list[str] = []
        answer: object = message(THINKING, text("A reply"))

        def __init__(self, api_key, middleware):
            FakeClaude.keys.append(api_key)
            self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self.stream))

        def stream(self, **params):
            FakeClaude.requests.append(params)
            if isinstance(FakeClaude.answer, Exception):
                raise FakeClaude.answer
            return Stream(FakeClaude.answer)

    class Stream:
        def __init__(self, answer):
            self.answer = answer

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def get_final_message(self):
            return self.answer

    monkeypatch.setattr(anthropic_text_client.anthropic, "Anthropic", FakeClaude)
    return FakeClaude


def test_registered_for_anthropic_text_with_its_models():
    assert BaseClient.get_client_class("anthropic", ModelType.TEXT) is AnthropicTextClient
    assert [model.id for model in AnthropicTextClient.MODELS] == [
        "claude-opus-5-6", "claude-opus-5-5", "claude-haiku-5-5",
    ]
    assert not any(model.supports_seed for model in AnthropicTextClient.MODELS)


def test_opus_reasons_at_high_effort_with_fallbacks(claude):
    reply = AnthropicTextClient(OPUS).generate(TextInput("Write a scene", reasoning=True))

    assert reply == "A reply"
    assert claude.keys == ["test-key"]
    assert claude.requests == [{
        "model": "claude-opus-5-5",
        "max_tokens": MAX_TOKENS,
        "output_config": {"effort": "high"},
        "messages": [{"role": "user", "content": "Write a scene"}],
        "betas": [FALLBACK_BETA],
        "fallbacks": "default",
    }]


def test_opus_5_6_is_asked_as_opus_5_5_is(claude):
    claude.answer = message(text("A reply"), model="claude-opus-5-6")

    AnthropicTextClient(OPUS_5_6).generate(TextInput("Write a scene", reasoning=True))

    [params] = claude.requests
    assert params["model"] == "claude-opus-5-6"
    assert (params["output_config"], params["betas"], params["fallbacks"]) == ({"effort": "high"}, [FALLBACK_BETA],
                                                                                "default")


def test_haiku_has_no_fallbacks_and_short_requests_use_low_effort(claude):
    claude.answer = message(text("A title"), model="claude-haiku-5-5")

    assert AnthropicTextClient(HAIKU).generate(TextInput("Suggest a title")) == "A title"

    params = claude.requests[0]
    assert params["model"] == "claude-haiku-5-5"
    assert params["output_config"] == {"effort": "low"}
    assert "fallbacks" not in params and "betas" not in params


def test_the_reply_is_its_text_blocks_without_thinking(claude):
    claude.answer = message(THINKING, text("First part, "), THINKING, text("second part."))

    assert AnthropicTextClient(OPUS).generate(TextInput("Write")) == "First part, second part."


def test_a_refusal_says_why(claude):
    claude.answer = message(stop_reason="refusal", stop_details={
        "type": "refusal", "category": "bio", "explanation": "Dual-use biology",
    })

    with pytest.raises(ClaudeRefusalError, match=r"claude-opus-5-5 declined the request \(bio: Dual-use biology\)"):
        AnthropicTextClient(OPUS).generate(TextInput("Write"))


def test_a_refusal_without_details_still_fails(claude):
    claude.answer = message(stop_reason="refusal")

    with pytest.raises(ClaudeRefusalError, match=r"declined the request$"):
        AnthropicTextClient(OPUS).generate(TextInput("Write"))


@pytest.mark.parametrize("stop_reason", ["max_tokens", "model_context_window_exceeded"])
def test_a_cut_off_reply_fails_instead_of_returning_half(claude, stop_reason):
    claude.answer = message(text('{"shots": ['), stop_reason=stop_reason)

    with pytest.raises(ClaudeRefusalError, match=f"cut off \\({stop_reason}\\)"):
        AnthropicTextClient(OPUS).generate(TextInput("Write"))


def test_a_reply_without_text_fails(claude):
    claude.answer = message(THINKING)

    with pytest.raises(ClaudeRefusalError, match="gave no text"):
        AnthropicTextClient(OPUS).generate(TextInput("Write"))


def test_a_refused_request_gives_the_apis_message(claude):
    response = httpx2.Response(400, request=REQUEST)
    claude.answer = anthropic.BadRequestError("max_tokens: too large", response=response, body=None)

    with pytest.raises(ClaudeApiError, match=r"refused claude-opus-5-5 \(HTTP 400\): max_tokens: too large"):
        AnthropicTextClient(OPUS).generate(TextInput("Write"))


def test_running_out_of_credit_is_mythras_setup_though_it_comes_as_a_400(claude):
    response = httpx2.Response(400, request=REQUEST)
    low = "Your credit balance is too low to access the Anthropic API."
    claude.answer = anthropic.BadRequestError(low, response=response, body=None)

    with pytest.raises(ClaudeApiError) as caught:
        AnthropicTextClient(OPUS).generate(TextInput("Write"))
    assert (caught.value.kind, caught.value.out_of_credit) == ("setup", True)
    assert caught.value.message == "Claude can't be used right now: Mythra's account with it is out of credit."


@pytest.mark.parametrize(("status", "said", "key", "out_of_credit"), [
    (401, "invalid x-api-key", "refused", False),
    # What the key may do, and an account without credit, aren't the key itself.
    (403, "Your API key does not have permission to use the specified resource", None, False),
    (401, "Your credit balance is too low to access the Anthropic API.", None, True),
])
def test_only_a_401_says_the_key_itself_is_refused(claude, status, said, key, out_of_credit):
    claude.answer = anthropic.APIStatusError(said, response=httpx2.Response(status, request=REQUEST), body=None)

    with pytest.raises(ClaudeApiError) as caught:
        AnthropicTextClient(OPUS).generate(TextInput("Write"))
    error = caught.value
    assert (error.kind, error.api_key, error.out_of_credit) == ("setup", key, out_of_credit)


def test_says_when_the_api_isnt_reachable(claude):
    claude.answer = anthropic.APIConnectionError(request=REQUEST)

    with pytest.raises(ClaudeApiError, match="isn't reachable"):
        AnthropicTextClient(OPUS).generate(TextInput("Write"))


def test_without_a_key_says_where_to_set_it(claude, monkeypatch):
    use_api_keys(monkeypatch)

    with pytest.raises(MissingApiKeyError) as caught:
        AnthropicTextClient(OPUS).generate(TextInput("Write"))
    assert caught.value.message == "Anthropic's API key isn't set. Add it in Settings to use its models."
    assert not claude.requests


def test_reports_the_tokens_billed(claude):
    client = AnthropicTextClient(OPUS)
    client.generate(TextInput("Write"))

    assert client.usage == {"input_tokens": 10, "output_tokens": 5}


def test_a_refused_reply_still_reports_its_tokens(claude):
    claude.answer = message(stop_reason="refusal", usage={"input_tokens": 900, "output_tokens": 40})
    client = AnthropicTextClient(OPUS)

    with pytest.raises(ClaudeRefusalError):
        client.generate(TextInput("Write"))
    assert client.usage == {"input_tokens": 900, "output_tokens": 40}


def test_cache_tokens_are_reported_only_when_there_are_any(claude):
    claude.answer = message(text("Hi"), usage={
        "input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 300, "cache_read_input_tokens": 0,
    })
    client = AnthropicTextClient(OPUS)
    client.generate(TextInput("Write"))

    assert client.usage == {"input_tokens": 10, "output_tokens": 5, "cache_write_tokens": 300}


def test_images_go_before_the_prompt_each_labelled_with_its_number(claude):
    png, jpeg = b"\x89PNG\r\n\x1a\n one", b"\xff\xd8\xff two"
    AnthropicTextClient(OPUS).generate(TextInput("Build the set", images=(png, jpeg)))

    [request] = claude.requests
    assert request["messages"][0]["content"] == [
        {"type": "text", "text": "Image 1:"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                     "data": base64.b64encode(png).decode()}},
        {"type": "text", "text": "Image 2:"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                     "data": base64.b64encode(jpeg).decode()}},
        {"type": "text", "text": "Build the set"},
    ]


# Answers that are cut off, through the real SDK


@pytest.fixture
def claude_api(monkeypatch):
    """Answers the SDK's requests with status and body, whose parts are sent in turn, the errors among them raised as
    httpx2 raises them while the body is read; the requests are recorded, and what the SDK sleeps."""
    api = SimpleNamespace(status=200, type="text/event-stream", body=[], requests=[], slept=[])

    def sent():
        for part in api.body:
            if isinstance(part, Exception):
                raise part
            yield part

    def answer(request):
        api.requests.append(request)
        return httpx2.Response(api.status, headers={"content-type": api.type}, content=sent())

    http_client = httpx2.Client(transport=httpx2.MockTransport(answer))
    monkeypatch.setattr(anthropic, "Anthropic", functools.partial(anthropic.Anthropic, http_client=http_client))
    monkeypatch.setattr("anthropic._base_client.time.sleep", api.slept.append)
    return api


def event(type_, **data) -> bytes:
    return f"event: {type_}\ndata: {json.dumps({'type': type_, **data})}\n\n".encode()


# A reply as the API streams it, up to half its text, and the rest of it.
HALF = [
    event("message_start", message={
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "content": [],
        "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 900, "output_tokens": 1},
    }),
    event("content_block_start", index=0, content_block=text("")),
    event("content_block_delta", index=0, delta={"type": "text_delta", "text": "Half"}),
]
REST = [
    event("content_block_delta", index=0, delta={"type": "text_delta", "text": " and half"}),
    event("content_block_stop", index=0),
    event("message_delta", delta={"stop_reason": "end_turn", "stop_sequence": None}, usage={"output_tokens": 5}),
    event("message_stop"),
]


def cut_off(api) -> ClaudeApiError:
    """The error of a reply that's cut off, which was asked for only once."""
    with pytest.raises(ClaudeApiError) as caught:
        AnthropicTextClient(OPUS).generate(TextInput("Write"))
    error = caught.value
    # Sent again, or started over by the worker, it could be paid for twice.
    assert [request.method for request in api.requests] == ["POST"]
    assert api.slept == []
    assert (error.kind, error.rate_limit) == ("busy", None)
    assert error.message == "Claude is busy or can't be reached right now. Try again in a few minutes."
    assert failure_of(error).expected
    return error


def test_a_streamed_reply_is_read_whole(claude_api):
    claude_api.body = [*HALF, *REST]
    client = AnthropicTextClient(OPUS)

    assert client.generate(TextInput("Write")) == "Half and half"
    assert client.usage == {"input_tokens": 900, "output_tokens": 5}


@pytest.mark.parametrize("problem", [
    # As h11 says it, with the answer's own words.
    httpx2.RemoteProtocolError(f"illegal chunk header: {PROVIDERS_WORDS!r}"),
    httpx2.ReadError("Connection reset by peer"),
    httpx2.ReadTimeout("The read operation timed out"),
    httpx2.DecodingError("Error -3 while decompressing data"),
], ids=lambda problem: type(problem).__name__)
def test_a_reply_whose_connection_drops_is_busy_and_never_asked_for_again(claude_api, problem):
    claude_api.body = [*HALF, problem]

    assert str(cut_off(claude_api)) == f"The Claude API stopped partway through its answer: {type(problem).__name__}"


def test_a_refusal_that_is_cut_off_is_busy(claude_api):
    claude_api.status, claude_api.type = 400, "application/json"
    claude_api.body = [b'{"type": "error"', httpx2.RemoteProtocolError("peer closed connection")]

    assert "stopped partway through its answer" in str(cut_off(claude_api))


@pytest.mark.parametrize("garbled", [
    b'event: content_block_delta\ndata: {"type": "content_blo\n\n',
    b'event: content_block_delta\ndata: {"type": "\xff"}\n\n',
], ids=["not JSON", "not text"])
def test_a_reply_that_cant_be_read_is_busy(claude_api, garbled):
    claude_api.body = [*HALF, garbled, *REST]

    assert "gave an answer that can't be read" in str(cut_off(claude_api))


def test_a_reply_that_ends_early_without_an_error_fails_instead_of_returning_half(claude_api):
    claude_api.body = HALF

    assert str(cut_off(claude_api)) == "The Claude API ended its reply to claude-opus-5-5 before it was finished"


def test_a_reply_that_ends_early_is_recorded_with_the_tokens_it_began_with(claude_api):
    claude_api.body = HALF
    calls = []

    with pytest.raises(ClaudeApiError):
        LoggedClient(AnthropicTextClient(OPUS), on_call=calls.append).generate(TextInput("Write"))
    assert calls == [Call(OPUS, {"input_tokens": 900, "output_tokens": 1}, ok=False, refusal=None)]


def test_checking_a_key_whose_answer_cant_be_read_is_busy(claude_api):
    claude_api.type, claude_api.body = "application/json", [b'{"data": [{"id": "claude-op']

    with pytest.raises(ClaudeApiError, match="gave an answer that can't be read") as caught:
        AnthropicClient.check_key("key")
    assert caught.value.kind == "busy"
