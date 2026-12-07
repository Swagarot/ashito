"""Ollama's native chat API (POST /api/chat).

Native rather than Ollama's OpenAI-compatible endpoint because only the native
one takes `num_ctx`. Ollama's default context is small (2-4k tokens depending
on the version) and when a conversation outgrows it, Ollama silently drops the
oldest messages, system prompt included. An agent with tool results fills
that in a few turns, so the context is always set explicitly (AI_NUM_CTX).
"""
import copy

from .base import END, MAX_TOKENS, TOOL_CALLS, Message, Provider, Reply, own_raw
from .http import function_tools, get_json, post_json, tool_call


class OllamaProvider(Provider):
    name = "ollama"

    def __init__(self, base_url, model, num_ctx=16384, timeout=300, think=True):
        self.base_url = base_url.rstrip("/")
        self.url = self.base_url + "/api/chat"
        self.model = model
        self.num_ctx = num_ctx
        self.timeout = timeout
        # Thinking models reason before every answer: better plans, but it's
        # often most of the wait (measured on a 27b model: 15.8 s vs 4.9 s for
        # the same question). False asks Ollama to skip it.
        self.think = think

    def chat(self, system, messages, tools):
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}] + [self.to_ollama(m) for m in messages],
            "stream": False,
            "options": {"num_ctx": self.num_ctx},
        }
        if tools:
            body["tools"] = function_tools(tools)
        if not self.think:
            # Only ever sent as false: true is the model's own default, and
            # Ollama refuses "think": true for a model that can't think.
            body["think"] = False
        data = post_json("Ollama", self.url, body, timeout=self.timeout)
        return self.from_ollama(data)

    def models(self):
        """What's installed on the Ollama server (GET /api/tags) and can call
        tools: the agent works through tools, so chat-only and embedding
        models are left out. Older servers don't say what a model can do;
        then everything is listed."""
        found = get_json("Ollama", self.base_url + "/api/tags").get("models") or []
        out = []
        for m in found:
            can = m.get("capabilities")
            if not m.get("name") or (isinstance(can, list) and "tools" not in can):
                continue
            out.append({"name": m["name"], "size": (m.get("details") or {}).get("parameter_size"),
                        "thinking": isinstance(can, list) and "thinking" in can})
        return sorted(out, key=lambda m: m["name"])

    def with_model(self, model):
        if model == self.model:
            return self
        other = copy.copy(self)
        other.model = model
        return other

    def with_think(self, think):
        if bool(think) == self.think:
            return self
        other = copy.copy(self)
        other.think = bool(think)
        return other

    def to_ollama(self, m):
        if m.role == "tool":
            return {"role": "tool", "content": m.content, "tool_name": m.name}
        if m.role == "assistant":
            raw = own_raw(m, self.name)
            if raw:
                return raw["message"]
            out = {"role": "assistant", "content": m.content}
            if m.tool_calls:
                out["tool_calls"] = [{"function": {"name": c.name, "arguments": c.arguments}} for c in m.tool_calls]
            return out
        return {"role": "user", "content": m.content}

    def from_ollama(self, data):
        msg = data.get("message") or {}
        calls = [tool_call(i, c) for i, c in enumerate(msg.get("tool_calls") or [])]
        # Keep only what Ollama takes back (it also accepts "thinking", which
        # thinking models return and benefit from seeing again).
        echo = {k: msg[k] for k in ("role", "content", "thinking", "tool_calls") if k in msg}
        message = Message(
            "assistant", msg.get("content") or "", tool_calls=calls,
            raw={"provider": self.name, "message": echo},
        )
        prompt_tokens = data.get("prompt_eval_count") or 0
        usage = {
            "input_tokens": prompt_tokens,
            "output_tokens": data.get("eval_count") or 0,
            # Ollama doesn't say when it trimmed the conversation; a prompt
            # this close to num_ctx almost certainly was trimmed.
            "near_context_limit": prompt_tokens >= self.num_ctx * 0.95,
        }
        if calls:
            stop = TOOL_CALLS
        elif data.get("done_reason") == "length":
            stop = MAX_TOKENS
        else:
            stop = END
        return Reply(message, stop, usage)
