"""Choosing a model per chat: GET /ai/models, the model on a new session, and
switching mid-chat; and the thinking switch (Ollama's thinking models). With
Ollama the list is what's installed on its server; here that server is faked
at the HTTP session."""
import pytest
import requests

from ashito import ai
from ashito.ai.base import ProviderError
from ashito.ai.fake import FakeProvider
from ashito.ai.ollama import OllamaProvider

TAGS = {"models": [
    {"name": "qwen3:8b", "details": {"parameter_size": "8.2B"}, "capabilities": ["completion", "tools"]},
    {"name": "gemma4:12b", "details": {"parameter_size": "11.9B"}, "capabilities": ["completion", "tools", "thinking"]},
    {"name": "llama2:7b", "details": {"parameter_size": "7B"}, "capabilities": ["completion"]},
    {"name": "nomic-embed-text", "capabilities": ["embedding"]},
]}


class Response:
    def __init__(self, body, status=200):
        self.body, self.status_code, self.reason, self.text = body, status, "", ""

    def json(self):
        return self.body


class Picky(FakeProvider):
    """A scripted provider with several models; remembers which one answered."""
    name = "picky"
    names = ("fake-qwen", "fake-gemma")
    used = []

    def models(self):
        if isinstance(self.names, Exception):
            raise self.names
        return [{"name": n, "size": None} for n in self.names]

    thinks = True
    thought = []

    def with_model(self, model):
        other = Picky(model=model)
        other.replies, other.calls, other.thinks = self.replies, self.calls, self.thinks
        return other

    def with_think(self, think):
        other = Picky(model=self.model)
        other.replies, other.calls, other.thinks = self.replies, self.calls, think
        return other

    def chat(self, system, messages, tools):
        Picky.used.append(self.model)
        Picky.thought.append(self.thinks)
        return super().chat(system, messages, tools)


@pytest.fixture
def picky(app, monkeypatch):
    fake = Picky(model="fake-qwen")
    monkeypatch.setattr(Picky, "used", [])
    monkeypatch.setattr(Picky, "thought", [])
    monkeypatch.setattr(Picky, "names", ("fake-qwen", "fake-gemma"))
    monkeypatch.setitem(app.extensions, "ai", fake)
    ai.clear_models()
    yield fake
    ai.clear_models()


def test_ollama_lists_installed_models_that_can_call_tools(monkeypatch):
    seen = []

    def get(url, headers=None, timeout=None):
        seen.append(url)
        return Response(TAGS)
    monkeypatch.setattr(ai.http.session, "get", get)
    ollama = OllamaProvider("http://h:11434/", "qwen3:8b")
    assert ollama.models() == [{"name": "gemma4:12b", "size": "11.9B", "thinking": True},
                               {"name": "qwen3:8b", "size": "8.2B", "thinking": False}]
    assert seen == ["http://h:11434/api/tags"]

    # An older server doesn't say what a model can do: everything is listed.
    old = {"models": [{"name": "llama2:7b"}, {"name": "qwen3:8b"}]}
    monkeypatch.setattr(ai.http.session, "get", lambda url, headers=None, timeout=None: Response(old))
    assert [m["name"] for m in ollama.models()] == ["llama2:7b", "qwen3:8b"]


def test_ollama_other_model_keeps_the_settings():
    ollama = OllamaProvider("http://h:11434", "qwen3:8b", num_ctx=32768, timeout=60)
    other = ollama.with_model("gemma4:12b")
    assert (other.model, other.url, other.num_ctx, other.timeout) == ("gemma4:12b", ollama.url, 32768, 60)
    assert ollama.model == "qwen3:8b" and ollama.with_model("qwen3:8b") is ollama


def test_ollama_unreachable_is_a_provider_error(monkeypatch):
    def down(url, headers=None, timeout=None):
        raise requests.ConnectionError()
    monkeypatch.setattr(ai.http.session, "get", down)
    with pytest.raises(ProviderError, match="Can't reach Ollama"):
        OllamaProvider("http://h:11434", "qwen3:8b").models()


def test_models_endpoint(client, alice, app, monkeypatch, picky):
    assert client.get("/ai/models").status_code == 401
    assert client.get("/ai/models", headers=alice).json == {
        "default": "fake-qwen", "think": True,
        "models": [{"name": "fake-qwen", "size": None}, {"name": "fake-gemma", "size": None}]}

    # AI_MODELS narrows the list; the default stays first either way.
    monkeypatch.setitem(app.config, "AI_MODELS", "fake-gemma, something-else")
    assert [m["name"] for m in client.get("/ai/models", headers=alice).json["models"]] == ["fake-qwen", "fake-gemma"]
    monkeypatch.setitem(app.config, "AI_MODELS", "fake-qwen")
    assert [m["name"] for m in client.get("/ai/models", headers=alice).json["models"]] == ["fake-qwen"]


def test_models_endpoint_without_a_choice(client, alice, app, monkeypatch):
    ai.clear_models()
    assert client.get("/ai/models", headers=alice).json == {"default": None, "models": [], "think": True}
    monkeypatch.setitem(app.extensions, "ai", FakeProvider(model="only-one"))
    assert client.get("/ai/models", headers=alice).json == {
        "default": "only-one", "models": [{"name": "only-one"}], "think": True}
    ai.clear_models()


def test_list_failure_leaves_the_default_and_is_asked_again(client, alice, monkeypatch, picky):
    monkeypatch.setattr(Picky, "names", ProviderError("Can't reach it", retryable=True))
    assert client.get("/ai/models", headers=alice).json["models"] == [{"name": "fake-qwen"}]
    monkeypatch.setattr(Picky, "names", ("fake-qwen", "fake-gemma"))
    assert len(client.get("/ai/models", headers=alice).json["models"]) == 2


def test_a_chat_uses_the_model_it_was_started_with(client, alice, picky):
    session = client.post("/ai/sessions", json={"model": "fake-gemma"}, headers=alice)
    assert session.status_code == 201 and session.json["model"] == "fake-gemma"
    picky.replies.append(picky.text("Hello"))
    client.post(f"/ai/sessions/{session.json['id']}/messages", json={"text": "hi"}, headers=alice)
    assert Picky.used == ["fake-gemma"]

    # No model given: the default from .env.
    assert client.post("/ai/sessions", headers=alice).json["model"] == "fake-qwen"


@pytest.mark.parametrize("model", ["not-installed", "", 7])
def test_unknown_model_is_refused(client, alice, picky, model):
    assert client.post("/ai/sessions", json={"model": model}, headers=alice).status_code == 400
    session = client.post("/ai/sessions", headers=alice).json
    res = client.patch(f"/ai/sessions/{session['id']}", json={"model": model}, headers=alice)
    assert res.status_code == 400


def test_switching_model_mid_chat(client, alice, bob, picky):
    sid = client.post("/ai/sessions", headers=alice).json["id"]
    picky.replies += [picky.text("One"), picky.text("Two")]
    client.post(f"/ai/sessions/{sid}/messages", json={"text": "hi"}, headers=alice)

    assert client.patch(f"/ai/sessions/{sid}", json={"model": "fake-gemma"}, headers=bob).status_code == 404
    assert client.patch(f"/ai/sessions/{sid}", json={}, headers=alice).status_code == 400
    res = client.patch(f"/ai/sessions/{sid}", json={"model": "fake-gemma"}, headers=alice)
    assert res.status_code == 200 and res.json["model"] == "fake-gemma"
    client.post(f"/ai/sessions/{sid}/messages", json={"text": "again"}, headers=alice)
    assert Picky.used == ["fake-qwen", "fake-gemma"]

    steps = client.get(f"/ai/sessions/{sid}", headers=alice).json["steps"]
    assert [s["summary"] for s in steps if s["role"] == "notice"] == ["Switched to fake-gemma."]
    # The note is for the person, not part of what the model is sent.
    assert all("Switched to" not in m.content for m in picky.calls[-1][1])


def test_a_model_no_longer_offered_falls_back_to_the_default(client, alice, app, monkeypatch, picky):
    sid = client.post("/ai/sessions", json={"model": "fake-gemma"}, headers=alice).json["id"]
    monkeypatch.setitem(app.config, "AI_MODELS", "fake-qwen")
    picky.replies.append(picky.text("Hello"))
    client.post(f"/ai/sessions/{sid}/messages", json={"text": "hi"}, headers=alice)
    assert Picky.used == ["fake-qwen"]
    assert client.get(f"/ai/sessions/{sid}", headers=alice).json["model"] == "fake-qwen"


# --- Thinking on or off -------------------------------------------------------------

def test_ollama_only_says_think_when_it_is_off(monkeypatch):
    sent = []

    def post(url, json=None, headers=None, timeout=None):
        sent.append(json)
        return Response({"message": {"role": "assistant", "content": "ok"}, "done_reason": "stop"})
    monkeypatch.setattr(ai.http.session, "post", post)
    ollama = OllamaProvider("http://h:11434", "qwen3:8b")
    ollama.chat("s", [], [])
    quick = ollama.with_think(False)
    quick.chat("s", [], [])
    assert "think" not in sent[0] and sent[1]["think"] is False
    assert ollama.think is True and ollama.with_think(True) is ollama and quick.model == "qwen3:8b"

    built = ai.build_provider({"AI_PROVIDER": "ollama", "AI_BASE_URL": "http://h:11434", "AI_MODEL": "q",
                               "AI_THINK": False})
    assert built.think is False


def test_thinking_switch_per_chat(client, alice, app, monkeypatch, picky):
    sid = client.post("/ai/sessions", headers=alice).json["id"]
    assert client.get(f"/ai/sessions/{sid}", headers=alice).json["think"] is True  # the server's default
    picky.replies += [picky.text("One"), picky.text("Two"), picky.text("Three")]
    client.post(f"/ai/sessions/{sid}/messages", json={"text": "hi"}, headers=alice)

    res = client.patch(f"/ai/sessions/{sid}", json={"think": False}, headers=alice)
    assert res.status_code == 200 and res.json["think"] is False and res.json["model"] == "fake-qwen"
    client.post(f"/ai/sessions/{sid}/messages", json={"text": "again"}, headers=alice)

    # Model and thinking together; no "Switched to" note for the thinking part alone.
    client.patch(f"/ai/sessions/{sid}", json={"model": "fake-gemma", "think": True}, headers=alice)
    client.post(f"/ai/sessions/{sid}/messages", json={"text": "more"}, headers=alice)
    assert Picky.thought == [True, False, True] and Picky.used[-1] == "fake-gemma"
    steps = client.get(f"/ai/sessions/{sid}", headers=alice).json["steps"]
    assert [s["summary"] for s in steps if s["role"] == "notice"] == ["Switched to fake-gemma."]

    assert client.patch(f"/ai/sessions/{sid}", json={"think": "no"}, headers=alice).status_code == 400


def test_thinking_default_from_the_server_and_on_a_new_chat(client, alice, app, monkeypatch, picky):
    monkeypatch.setitem(app.config, "AI_THINK", False)
    assert client.get("/ai/models", headers=alice).json["think"] is False
    assert client.post("/ai/sessions", headers=alice).json["think"] is False
    assert client.post("/ai/sessions", json={"think": True}, headers=alice).json["think"] is True
    assert client.post("/ai/sessions", json={"think": 1}, headers=alice).status_code == 400
