"""What every AI provider speaks: messages, tool calls, replies, errors.

The agent loop works only with these types; each adapter translates them to
its API (Ollama, OpenAI-compatible, Anthropic) and back. Everything here is
plain data that round-trips through JSON (to_dict / from_dict), so a session's
messages can be stored in the database and resumed by a background job.
"""
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Tool:
    """A function the model may call. `parameters` is a JSON Schema object."""
    name: str
    description: str
    parameters: dict


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict
    # Set when the model sent arguments that aren't a JSON object. The loop
    # answers with an error instead of running the tool, so the model can retry.
    error: str | None = None


@dataclass
class Message:
    role: str  # "user" | "assistant" | "tool"
    content: str = ""
    # assistant: the calls it made
    tool_calls: list[ToolCall] = field(default_factory=list)
    # tool: which call this answers
    tool_call_id: str | None = None
    name: str | None = None
    is_error: bool = False
    # assistant: the provider's own reply, {"provider": ..., ...}. Sent back
    # unchanged to the same provider (Anthropic requires its thinking blocks
    # back exactly as returned); other providers rebuild from the fields above.
    raw: Any = None

    @classmethod
    def user(cls, text):
        return cls("user", text)

    @classmethod
    def tool_result(cls, call, content, is_error=False):
        return cls("tool", content, tool_call_id=call.id, name=call.name, is_error=is_error)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        d = dict(d)
        d["tool_calls"] = [ToolCall(**c) for c in d.get("tool_calls") or []]
        return cls(**d)


# Why a reply ended.
END = "end"                # the model answered and is done
TOOL_CALLS = "tool_calls"  # run message.tool_calls, send the results back
MAX_TOKENS = "max_tokens"  # cut off by the output (or context) limit
REFUSAL = "refusal"        # the provider declined to answer


@dataclass
class Reply:
    message: Message  # role "assistant"
    stop: str
    # input_tokens, output_tokens, and per provider extras (e.g. Ollama's
    # near_context_limit).
    usage: dict = field(default_factory=dict)


class ProviderError(Exception):
    """The provider couldn't answer. `retryable`: worth trying again later
    (network, overload, rate limit), as opposed to bad config or a bad request."""

    def __init__(self, message, retryable=False):
        super().__init__(message)
        self.retryable = retryable


class Provider(ABC):
    name: str
    model: str

    @abstractmethod
    def chat(self, system: str, messages: list[Message], tools: list[Tool]) -> Reply:
        """One model turn: the whole conversation in, the next assistant message out."""

    def models(self):
        """The models a chat can pick from, as [{"name", ...}], or None when
        this provider has just the one from .env. May raise ProviderError."""
        return None

    def with_model(self, model):
        """This provider, talking to another of its models."""
        return self

    def with_think(self, think):
        """This provider with the model's thinking on or off, where it can be
        switched (Ollama's thinking models)."""
        return self


def own_raw(message, provider_name):
    """The message's raw reply if this provider wrote it, else None."""
    raw = message.raw
    if isinstance(raw, dict) and raw.get("provider") == provider_name:
        return raw
    return None
