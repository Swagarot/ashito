"""Any server that speaks the OpenAI Chat Completions API: LM Studio, vLLM,
llama.cpp's server, OpenRouter, OpenAI itself... (POST {base}/chat/completions).

AI_BASE_URL is the part before /chat/completions, usually ending in /v1
(e.g. http://host.docker.internal:1234/v1 for LM Studio).
"""
import json

from .base import END, MAX_TOKENS, REFUSAL, TOOL_CALLS, Message, Provider, ProviderError, Reply
from .http import function_tools, post_json, tool_call


class OpenAICompatProvider(Provider):
    name = "openai"

    def __init__(self, base_url, model, api_key=None, max_tokens=None, timeout=300):
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self.api_key = api_key
        self.max_tokens = max_tokens
        self.timeout = timeout

    def chat(self, system, messages, tools):
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}] + [self.to_openai(m) for m in messages],
        }
        if tools:
            body["tools"] = function_tools(tools)
        if self.max_tokens:
            body["max_tokens"] = self.max_tokens
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        data = post_json("The AI server", self.url, body, headers=headers, timeout=self.timeout)
        return self.from_openai(data)

    @staticmethod
    def to_openai(m):
        if m.role == "tool":
            content = f"Error: {m.content}" if m.is_error else m.content
            return {"role": "tool", "tool_call_id": m.tool_call_id, "content": content}
        if m.role == "assistant":
            # Rebuilt rather than echoed: some servers add fields (e.g.
            # reasoning_content) that others reject when sent back.
            out = {"role": "assistant", "content": m.content or None}
            if m.tool_calls:
                out["tool_calls"] = [
                    {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
                    for c in m.tool_calls
                ]
            return out
        return {"role": "user", "content": m.content}

    def from_openai(self, data):
        choices = data.get("choices") or []
        if not choices:
            raise ProviderError("The AI server sent a reply with no choices.", retryable=True)
        choice = choices[0]
        msg = choice.get("message") or {}
        calls = [tool_call(i, c) for i, c in enumerate(msg.get("tool_calls") or [])]
        message = Message("assistant", msg.get("content") or "", tool_calls=calls)
        usage = data.get("usage") or {}
        finish = choice.get("finish_reason")
        if finish == "length":
            stop = MAX_TOKENS
        elif calls:  # some servers say "stop" even when they called tools
            stop = TOOL_CALLS
        elif finish == "content_filter":
            stop = REFUSAL
        else:
            stop = END
        return Reply(message, stop, {
            "input_tokens": usage.get("prompt_tokens") or 0,
            "output_tokens": usage.get("completion_tokens") or 0,
        })
