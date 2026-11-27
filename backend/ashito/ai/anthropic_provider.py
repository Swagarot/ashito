"""Anthropic's Messages API, through the official `anthropic` SDK.

- Thinking is left at the model's default (adaptive on current models), and
  depth is set with AI_EFFORT (low / medium / high / xhigh / max) if given.
- The assistant's content blocks are kept exactly as returned (thinking
  blocks included) and sent back unchanged on the next turn, as the API
  requires. The history is only ever appended to.
- On the models that support it, a declined request is re-run server side on
  a fallback model ("fallbacks": "default"); AI_ANTHROPIC_FALLBACKS=false
  turns that off.
- Automatic prompt caching: an agent resends the whole conversation every
  turn, and the cached prefix bills at a fraction of the price.
"""
import anthropic

from .base import END, MAX_TOKENS, REFUSAL, TOOL_CALLS, Message, Provider, ProviderError, Reply, ToolCall, own_raw

DEFAULT_MODEL = "claude-opus-5-5"

# Models that take server-side fallbacks. Sending them to any other model is a 400.
FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, model=DEFAULT_MODEL, api_key=None, base_url=None, max_tokens=16000,
                 effort=None, fallbacks=True, timeout=300, client=None):
        self.model = model
        self.max_tokens = max_tokens
        self.effort = effort
        self.fallbacks = fallbacks and model in FALLBACK_MODELS
        # api_key=None: the SDK reads ANTHROPIC_API_KEY (or a login profile).
        self.client = client or anthropic.Anthropic(
            api_key=api_key or None, base_url=base_url or None, timeout=timeout,
        )

    def request(self, system, messages, tools):
        kwargs = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": system,
            "messages": to_anthropic(messages),
            "cache_control": {"type": "ephemeral"},
        }
        if tools:
            kwargs["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.parameters} for t in tools
            ]
        if self.effort:
            kwargs["output_config"] = {"effort": self.effort}
        if self.fallbacks:
            kwargs["betas"] = [FALLBACK_BETA]
            kwargs["fallbacks"] = "default"
        return kwargs

    def chat(self, system, messages, tools):
        try:
            response = self.client.beta.messages.create(**self.request(system, messages, tools))
        except anthropic.AuthenticationError:
            raise ProviderError("Anthropic rejected the API key (AI_API_KEY).")
        except anthropic.PermissionDeniedError as e:
            raise ProviderError(f"Anthropic refused access: {e.message}")
        except anthropic.NotFoundError:
            raise ProviderError(f"Anthropic doesn't know the model {self.model!r} (AI_MODEL).")
        except anthropic.BadRequestError as e:
            raise ProviderError(f"Anthropic rejected the request: {e.message}")
        except anthropic.RateLimitError:
            raise ProviderError("Anthropic's rate limit was hit; try again shortly.", retryable=True)
        except anthropic.APIStatusError as e:
            raise ProviderError(f"Anthropic returned {e.status_code}: {e.message}", retryable=e.status_code >= 500)
        except anthropic.APIConnectionError:
            raise ProviderError("Can't reach Anthropic's API.", retryable=True)
        return from_anthropic(response, self.name)


def to_anthropic(messages):
    out = []
    for m in messages:
        if m.role == "tool":
            block = {"type": "tool_result", "tool_use_id": m.tool_call_id, "content": m.content}
            if m.is_error:
                block["is_error"] = True
            # All results for one assistant turn go in a single user message.
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list) \
                    and all(b.get("type") == "tool_result" for b in out[-1]["content"]):
                out[-1]["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
        elif m.role == "assistant":
            raw = own_raw(m, "anthropic")
            if raw:
                content = raw["content"]
            else:
                content = ([{"type": "text", "text": m.content}] if m.content else []) + [
                    {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments} for c in m.tool_calls
                ]
            out.append({"role": "assistant", "content": content})
        else:
            out.append({"role": "user", "content": m.content})
    return out


def from_anthropic(response, provider_name):
    texts, calls = [], []
    for block in response.content:
        if block.type == "text":
            texts.append(block.text)
        elif block.type == "tool_use":
            # The SDK has already parsed the input; it's always an object here.
            calls.append(ToolCall(id=block.id, name=block.name, arguments=dict(block.input or {})))
    message = Message(
        "assistant", "\n\n".join(texts), tool_calls=calls,
        raw={"provider": provider_name, "model": response.model, "content": [b.to_dict() for b in response.content]},
    )
    reason = response.stop_reason
    if reason == "refusal":
        stop = REFUSAL
    elif reason in ("max_tokens", "model_context_window_exceeded"):
        stop = MAX_TOKENS
    elif calls:
        stop = TOOL_CALLS
    else:
        stop = END
    usage = response.usage
    return Reply(message, stop, {
        "input_tokens": usage.input_tokens or 0,
        "output_tokens": usage.output_tokens or 0,
        "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", None) or 0,
    })
