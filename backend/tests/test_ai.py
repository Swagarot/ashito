"""The AI provider layer (ashito/ai): config, the three adapters, the fake,
/ai/status and the check command. No real model is called: Ollama and the
OpenAI-compatible server are faked at the HTTP session, Anthropic at the SDK
client (with real SDK response types)."""
import json

import anthropic
import httpx2
import pytest
import requests
from anthropic.types.beta import BetaMessage

from ashito import ai
from ashito.ai import check
from ashito.ai.anthropic_provider import AnthropicProvider, FALLBACK_BETA
from ashito.ai.base import END, MAX_TOKENS, REFUSAL, TOOL_CALLS, Message, ProviderError, Tool
from ashito.ai.fake import FakeProvider
from ashito.ai.ollama import OllamaProvider
from ashito.ai.openai_compat import OpenAICompatProvider

WEATHER = Tool("get_weather", "Current weather for a city.", {
    "type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"],
})


# --- Config ------------------------------------------------------------------------

def test_ai_is_off_without_a_provider():
    assert ai.build_provider({}) is None
    assert ai.build_provider({"AI_PROVIDER": "  "}) is None


@pytest.mark.parametrize("config, message", [
    ({"AI_PROVIDER": "gemini"}, "AI_PROVIDER must be one of"),
    ({"AI_PROVIDER": "ollama", "AI_MODEL": "qwen3"}, "AI_BASE_URL is required"),
    ({"AI_PROVIDER": "openai", "AI_BASE_URL": "http://x/v1"}, "AI_MODEL is required"),
    ({"AI_PROVIDER": "ollama", "AI_BASE_URL": "localhost:11434", "AI_MODEL": "q"}, "must start with http"),
    ({"AI_PROVIDER": "anthropic", "AI_API_KEY": "k", "AI_EFFORT": "extreme"}, "AI_EFFORT must be one of"),
])
def test_bad_config_explains_itself(config, message):
    with pytest.raises(ai.ConfigError, match=message):
        ai.build_provider(config)


def test_builds_each_provider():
    ollama = ai.build_provider({"AI_PROVIDER": "Ollama", "AI_BASE_URL": "http://h:11434/", "AI_MODEL": "qwen3:8b",
                                "AI_NUM_CTX": 32768})
    assert isinstance(ollama, OllamaProvider)
    assert (ollama.url, ollama.model, ollama.num_ctx) == ("http://h:11434/api/chat", "qwen3:8b", 32768)

    openai = ai.build_provider({"AI_PROVIDER": "openai", "AI_BASE_URL": "http://h:1234/v1", "AI_MODEL": "m",
                                "AI_API_KEY": "secret", "AI_MAX_TOKENS": 2000})
    assert isinstance(openai, OpenAICompatProvider)
    assert (openai.url, openai.api_key, openai.max_tokens) == ("http://h:1234/v1/chat/completions", "secret", 2000)

    claude = ai.build_provider({"AI_PROVIDER": "anthropic", "AI_API_KEY": "k", "AI_EFFORT": "High"})
    assert isinstance(claude, AnthropicProvider)
    assert (claude.model, claude.effort, claude.max_tokens) == ("claude-opus-5-5", "high", 16000)
    assert claude.fallbacks is True


def test_fallbacks_only_on_models_that_take_them():
    assert AnthropicProvider("claude-sonnet-5-5", api_key="k").fallbacks
    assert not AnthropicProvider("claude-haiku-5-5", api_key="k").fallbacks
    assert not AnthropicProvider("claude-opus-5-5", api_key="k", fallbacks=False).fallbacks


def test_messages_round_trip_through_json():
    call = FakeProvider().call("get_weather", city="Kyoto").message
    call.raw = {"provider": "anthropic", "content": [{"type": "thinking", "thinking": "", "signature": "s"}]}
    history = [Message.user("hi"), call, Message.tool_result(call.tool_calls[0], "18 C", is_error=True)]
    stored = json.loads(json.dumps([m.to_dict() for m in history]))
    assert [Message.from_dict(d) for d in stored] == history


# --- Fake HTTP for Ollama and OpenAI-compatible ------------------------------------

class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self._body = status, body
        self.reason, self.text = "Reason", json.dumps(body) if body is not None else "not json"

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


@pytest.fixture
def http(monkeypatch):
    """Queue replies with http.replies.append(...); requests land in http.sent."""
    class Recorder:
        replies, sent = [], []
    rec = Recorder()

    def post(url, json=None, headers=None, timeout=None):
        rec.sent.append({"url": url, "body": json, "headers": headers, "timeout": timeout})
        reply = rec.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(ai.http.session, "post", post)
    return rec


def ollama_reply(message, done_reason="stop", prompt=100, out=20):
    return FakeResponse(200, {"message": message, "done_reason": done_reason,
                              "prompt_eval_count": prompt, "eval_count": out})


def test_ollama_tool_call_round_trip(http):
    provider = OllamaProvider("http://h:11434", "qwen3:8b", num_ctx=8192, timeout=60)
    http.replies.append(ollama_reply({
        "role": "assistant", "content": "", "thinking": "need weather",
        # Older Ollama: no call id, arguments already an object.
        "tool_calls": [{"function": {"name": "get_weather", "arguments": {"city": "Kyoto"}}}],
    }))
    first = provider.chat("You plan trips.", [Message.user("Weather in Kyoto?")], [WEATHER])

    sent = http.sent[0]
    assert sent["url"] == "http://h:11434/api/chat" and sent["timeout"] == 60
    body = sent["body"]
    assert body["options"] == {"num_ctx": 8192} and body["stream"] is False
    assert body["messages"][0] == {"role": "system", "content": "You plan trips."}
    assert body["tools"][0]["function"]["name"] == "get_weather"
    assert first.stop == TOOL_CALLS
    call = first.message.tool_calls[0]
    assert (call.id, call.name, call.arguments) == ("call_0", "get_weather", {"city": "Kyoto"})
    assert first.usage == {"input_tokens": 100, "output_tokens": 20, "near_context_limit": False}

    http.replies.append(ollama_reply({"role": "assistant", "content": "18 C and rainy."}))
    history = [Message.user("Weather in Kyoto?"), first.message, Message.tool_result(call, '{"temp": 18}')]
    second = provider.chat("You plan trips.", history, [WEATHER])
    replayed = http.sent[1]["body"]["messages"]
    # The assistant turn goes back as Ollama sent it (thinking included).
    assert replayed[2]["thinking"] == "need weather"
    assert replayed[2]["tool_calls"][0]["function"]["arguments"] == {"city": "Kyoto"}
    assert replayed[3] == {"role": "tool", "content": '{"temp": 18}', "tool_name": "get_weather"}
    assert (second.stop, second.message.content) == (END, "18 C and rainy.")


def test_ollama_flags_a_full_context_and_length_stops(http):
    provider = OllamaProvider("http://h:11434", "m", num_ctx=4096)
    http.replies.append(ollama_reply({"role": "assistant", "content": "cut"}, done_reason="length", prompt=4090))
    reply = provider.chat("s", [Message.user("x")], [])
    assert reply.stop == MAX_TOKENS and reply.usage["near_context_limit"] is True
    assert "tools" not in http.sent[0]["body"]


def test_ollama_assistant_from_another_provider_is_rebuilt(http):
    provider = OllamaProvider("http://h:11434", "m")
    other = FakeProvider().call("get_weather", city="Oslo").message
    other.raw = {"provider": "anthropic", "content": []}
    http.replies.append(ollama_reply({"role": "assistant", "content": "ok"}))
    provider.chat("s", [Message.user("x"), other], [])
    assert http.sent[0]["body"]["messages"][2] == {
        "role": "assistant", "content": "",
        "tool_calls": [{"function": {"name": "get_weather", "arguments": {"city": "Oslo"}}}],
    }


@pytest.mark.parametrize("reply, retryable, text", [
    (FakeResponse(404, {"error": "model 'qwen9' not found"}), False, "404: model 'qwen9' not found"),
    (FakeResponse(500, {"error": "out of memory"}), True, "500: out of memory"),
    (FakeResponse(200, None), True, "isn't JSON"),
    (requests.ConnectionError("refused"), True, "Can't reach Ollama"),
    (requests.Timeout("slow"), True, "didn't answer within"),
])
def test_ollama_errors(http, reply, retryable, text):
    http.replies.append(reply)
    with pytest.raises(ProviderError, match=text) as e:
        OllamaProvider("http://h:11434", "qwen9").chat("s", [Message.user("x")], [])
    assert e.value.retryable is retryable


def openai_reply(message, finish="stop"):
    return FakeResponse(200, {"choices": [{"message": message, "finish_reason": finish}],
                              "usage": {"prompt_tokens": 50, "completion_tokens": 5}})


def test_openai_tool_call_round_trip(http):
    provider = OpenAICompatProvider("http://h:1234/v1/", "local-model", api_key="secret", max_tokens=1000)
    http.replies.append(openai_reply({"role": "assistant", "content": None, "reasoning_content": "hmm", "tool_calls": [
        {"id": "abc", "type": "function", "function": {"name": "get_weather", "arguments": '{"city": "Kyoto"}'}},
    ]}, finish="tool_calls"))
    first = provider.chat("sys", [Message.user("Weather?")], [WEATHER])

    sent = http.sent[0]
    assert sent["url"] == "http://h:1234/v1/chat/completions"
    assert sent["headers"] == {"Authorization": "Bearer secret"}
    assert sent["body"]["max_tokens"] == 1000
    assert sent["body"]["tools"][0] == {"type": "function", "function": {
        "name": "get_weather", "description": WEATHER.description, "parameters": WEATHER.parameters}}
    assert first.stop == TOOL_CALLS and first.usage == {"input_tokens": 50, "output_tokens": 5}
    call = first.message.tool_calls[0]
    assert (call.id, call.arguments, call.error) == ("abc", {"city": "Kyoto"}, None)

    http.replies.append(openai_reply({"role": "assistant", "content": "Rainy."}))
    failed = Message.tool_result(call, "no data", is_error=True)
    provider.chat("sys", [Message.user("Weather?"), first.message, failed], [])
    replayed = http.sent[1]["body"]["messages"]
    # Rebuilt without reasoning_content; arguments back as a JSON string.
    assert replayed[2] == {"role": "assistant", "content": None, "tool_calls": [
        {"id": "abc", "type": "function", "function": {"name": "get_weather", "arguments": '{"city": "Kyoto"}'}}]}
    assert replayed[3] == {"role": "tool", "tool_call_id": "abc", "content": "Error: no data"}
    assert "tools" not in http.sent[1]["body"]


def test_openai_bad_arguments_and_odd_finish_reasons(http):
    provider = OpenAICompatProvider("http://h/v1", "m")
    # A call with broken JSON, and finish_reason "stop" despite the call.
    http.replies.append(openai_reply({"role": "assistant", "content": "", "tool_calls": [
        {"id": "1", "function": {"name": "get_weather", "arguments": "{city: Kyoto"}},
        {"id": "2", "function": {"name": "get_weather", "arguments": "[1]"}},
    ]}))
    reply = provider.chat("s", [Message.user("x")], [WEATHER])
    assert reply.stop == TOOL_CALLS
    assert [c.error for c in reply.message.tool_calls] == ["The arguments weren't valid JSON.",
                                                           "The arguments must be a JSON object."]
    assert http.sent[0]["headers"] == {}

    http.replies.append(openai_reply({"role": "assistant", "content": ""}, finish="content_filter"))
    assert provider.chat("s", [Message.user("x")], []).stop == REFUSAL
    http.replies.append(openai_reply({"role": "assistant", "content": "cut"}, finish="length"))
    assert provider.chat("s", [Message.user("x")], []).stop == MAX_TOKENS
    http.replies.append(FakeResponse(200, {"choices": []}))
    with pytest.raises(ProviderError, match="no choices"):
        provider.chat("s", [Message.user("x")], [])
    http.replies.append(FakeResponse(401, {"error": {"message": "Invalid API key"}}))
    with pytest.raises(ProviderError, match="401: Invalid API key") as e:
        provider.chat("s", [Message.user("x")], [])
    assert not e.value.retryable


# --- Anthropic (SDK client faked, real response types) -----------------------------

class FakeAnthropicClient:
    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []
        self.beta = self
        self.messages = self

    def create(self, **kwargs):
        self.sent.append(json.loads(json.dumps(kwargs)))  # a snapshot, like the wire
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return BetaMessage.model_validate({
            "id": "msg_1", "type": "message", "role": "assistant", "model": kwargs["model"],
            "stop_sequence": None, "usage": {"input_tokens": 30, "output_tokens": 7, "cache_read_input_tokens": 12},
            **reply,
        })


THINKING = {"type": "thinking", "thinking": "", "signature": "sig-abc"}


def test_anthropic_tool_call_round_trip():
    client = FakeAnthropicClient(
        {"stop_reason": "tool_use", "content": [
            THINKING, {"type": "text", "text": "Checking."},
            {"type": "tool_use", "id": "tu_1", "name": "get_weather", "input": {"city": "Kyoto"}},
            {"type": "tool_use", "id": "tu_2", "name": "get_weather", "input": {"city": "Osaka"}},
        ]},
        {"stop_reason": "end_turn", "content": [THINKING, {"type": "text", "text": "Both rainy."}]},
    )
    provider = AnthropicProvider("claude-opus-5-5", effort="low", client=client)
    first = provider.chat("You plan trips.", [Message.user("Kyoto and Osaka?")], [WEATHER])

    sent = client.sent[0]
    assert sent["system"] == "You plan trips." and sent["max_tokens"] == 16000
    assert sent["tools"] == [
        {"name": "get_weather", "description": WEATHER.description, "input_schema": WEATHER.parameters},
    ]
    assert sent["output_config"] == {"effort": "low"}
    assert sent["cache_control"] == {"type": "ephemeral"}
    assert sent["betas"] == [FALLBACK_BETA] and sent["fallbacks"] == "default"
    assert "thinking" not in sent  # the model's default (adaptive)
    assert first.stop == TOOL_CALLS and first.message.content == "Checking."
    assert [c.arguments["city"] for c in first.message.tool_calls] == ["Kyoto", "Osaka"]
    assert first.usage == {"input_tokens": 30, "output_tokens": 7, "cache_read_input_tokens": 12}

    a, b = first.message.tool_calls
    history = [Message.user("Kyoto and Osaka?"), first.message,
               Message.tool_result(a, "rain"), Message.tool_result(b, "timeout", is_error=True)]
    second = provider.chat("You plan trips.", history, [WEATHER])
    sent = client.sent[1]["messages"]
    # Assistant content goes back unchanged, thinking block and signature included.
    assert sent[1] == {"role": "assistant", "content": [
        THINKING, {"type": "text", "text": "Checking."},
        {"type": "tool_use", "id": "tu_1", "name": "get_weather", "input": {"city": "Kyoto"}},
        {"type": "tool_use", "id": "tu_2", "name": "get_weather", "input": {"city": "Osaka"}},
    ]}
    # Both results in one user message.
    assert sent[2] == {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "tu_1", "content": "rain"},
        {"type": "tool_result", "tool_use_id": "tu_2", "content": "timeout", "is_error": True},
    ]}
    assert len(sent) == 3
    assert (second.stop, second.message.content) == (END, "Both rainy.")


def test_anthropic_without_fallbacks_and_stop_reasons():
    client = FakeAnthropicClient(
        {"stop_reason": "refusal", "content": []},
        {"stop_reason": "max_tokens", "content": [{"type": "text", "text": "cut"}]},
        {"stop_reason": "model_context_window_exceeded", "content": []},
    )
    provider = AnthropicProvider("claude-haiku-5-5", client=client)
    assert provider.chat("s", [Message.user("x")], []).stop == REFUSAL
    assert provider.chat("s", [Message.user("x")], []).stop == MAX_TOKENS
    assert provider.chat("s", [Message.user("x")], []).stop == MAX_TOKENS
    assert "betas" not in client.sent[0] and "fallbacks" not in client.sent[0]
    assert "tools" not in client.sent[0] and "output_config" not in client.sent[0]


def test_anthropic_rebuilds_turns_from_other_providers():
    client = FakeAnthropicClient({"stop_reason": "end_turn", "content": [{"type": "text", "text": "ok"}]})
    turn = FakeProvider().call("get_weather", text="Let me look.", city="Oslo").message
    turn.raw = {"provider": "ollama", "message": {}}
    AnthropicProvider("claude-opus-5-5", client=client).chat("s", [Message.user("x"), turn], [])
    assert client.sent[0]["messages"][1] == {"role": "assistant", "content": [
        {"type": "text", "text": "Let me look."},
        {"type": "tool_use", "id": turn.tool_calls[0].id, "name": "get_weather", "input": {"city": "Oslo"}},
    ]}


def api_error(cls, status):
    response = httpx2.Response(status, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    return cls("boom", response=response, body=None)


@pytest.mark.parametrize("error, retryable, text", [
    (api_error(anthropic.AuthenticationError, 401), False, "rejected the API key"),
    (api_error(anthropic.NotFoundError, 404), False, "doesn't know the model"),
    (api_error(anthropic.BadRequestError, 400), False, "rejected the request"),
    (api_error(anthropic.RateLimitError, 429), True, "rate limit"),
    (api_error(anthropic.InternalServerError, 500), True, "returned 500"),
    (anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com")), True, "Can't reach"),
])
def test_anthropic_errors(error, retryable, text):
    provider = AnthropicProvider("claude-opus-5-5", client=FakeAnthropicClient(error))
    with pytest.raises(ProviderError, match=text) as e:
        provider.chat("s", [Message.user("x")], [])
    assert e.value.retryable is retryable


# --- Fake provider, /ai/status, check command ---------------------------------------

def test_fake_provider_plays_back_and_records():
    fake = FakeProvider()
    fake.replies = [fake.call("get_weather", city="Kyoto"), lambda msgs: fake.text(f"{len(msgs)} messages")]
    first = fake.chat("s", [Message.user("x")], [WEATHER])
    assert first.message.tool_calls[0].arguments == {"city": "Kyoto"}
    assert fake.chat("s", [Message.user("x"), first.message], []).message.content == "2 messages"
    assert fake.calls[0][0] == "s" and fake.calls[0][2] == [WEATHER]
    with pytest.raises(AssertionError, match="ran out"):
        fake.chat("s", [], [])


def test_status_when_off_on_and_misconfigured(client, alice, app, monkeypatch):
    assert client.get("/ai/status").status_code == 401
    assert client.get("/ai/status", headers=alice).json == {"enabled": False}

    monkeypatch.setitem(app.extensions, "ai", FakeProvider(model="qwen3:8b"))
    assert client.get("/ai/status", headers=alice).json == {"enabled": True, "provider": "fake", "model": "qwen3:8b"}

    monkeypatch.setitem(app.extensions, "ai", None)
    monkeypatch.setitem(app.extensions, "ai_error", "AI_BASE_URL is required with AI_PROVIDER=ollama.")
    body = client.get("/ai/status", headers=alice).json
    assert body["enabled"] is False and "set up incorrectly" in body["error"]
    assert "AI_BASE_URL" not in body["error"]  # details stay in the server log


def test_bad_ai_config_turns_ai_off_not_the_app():
    # (A bare Flask app: a second create_app would register metrics twice.)
    from flask import Flask
    app = Flask("test")
    app.config["AI_PROVIDER"] = "ollama"
    ai.init_app(app)
    assert app.extensions["ai"] is None
    assert "AI_BASE_URL is required" in app.extensions["ai_error"]


def test_check_command(monkeypatch, capsys):
    fake = FakeProvider(model="qwen3:8b")
    fake.replies = [fake.call("get_weather", city="Kyoto"), fake.text("18 C with light rain.")]
    monkeypatch.setattr(check, "build_provider", lambda settings: fake)
    assert check.main() == 0
    assert "OK: tool calling works." in capsys.readouterr().out
    # The second turn carried the call and its result.
    assert [m.role for m in fake.calls[1][1]] == ["user", "assistant", "tool"]

    fake.replies = [fake.text("It's probably sunny.")]
    assert check.main() == 1
    assert "may not support tool calling" in capsys.readouterr().out

    monkeypatch.setattr(check, "build_provider", lambda settings: None)
    assert check.main() == 1
    assert "AI_PROVIDER isn't set" in capsys.readouterr().out
