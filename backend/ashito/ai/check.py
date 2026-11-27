"""Check the configured AI provider: can it call a tool and use the result?

    docker compose exec server python -m ashito.ai.check

Reads the same AI_* settings as the app. Makes two real requests (costs a
few hundred tokens on a paid API). Exit code 0 when tool calling works.
Runs without the app, so it needs no database or secret key.
"""
import json
import sys
import time

from . import ConfigError, build_provider
from .base import END, TOOL_CALLS, Message, ProviderError, Tool

WEATHER = Tool(
    name="get_weather",
    description="Current weather for a city.",
    parameters={
        "type": "object",
        "properties": {"city": {"type": "string", "description": "City name, e.g. Lisbon"}},
        "required": ["city"],
    },
)
SYSTEM = "You are a travel assistant. Use the tools you are given to answer."
RESULT = {"city": "Kyoto", "temperature_c": 18, "conditions": "light rain"}


def settings():
    from ..config import Config
    return {k: getattr(Config, k) for k in dir(Config) if k.startswith("AI_")}


def turn(provider, messages, label):
    start = time.monotonic()
    reply = provider.chat(SYSTEM, messages, [WEATHER])
    u = reply.usage
    print(f"  {label}: {time.monotonic() - start:.1f} s, {u.get('input_tokens', 0)} tokens in, "
          f"{u.get('output_tokens', 0)} out, stop={reply.stop}")
    if u.get("near_context_limit"):
        print("  ! The prompt filled the context (AI_NUM_CTX); Ollama may have dropped messages.")
    return reply


def main():
    # Model answers can hold emoji; a console that can't show them (Windows'
    # cp1252) must not crash the check.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        provider = build_provider(settings())
    except ConfigError as e:
        print(f"Config problem: {e}")
        return 1
    if provider is None:
        print("AI is off: AI_PROVIDER isn't set.")
        return 1
    print(f"Provider {provider.name}, model {provider.model}")

    messages = [Message.user("What's the weather in Kyoto right now?")]
    try:
        first = turn(provider, messages, "1. ask")
        calls = first.message.tool_calls
        if first.stop != TOOL_CALLS or not calls:
            print(f"FAIL: expected a get_weather call, got text: {first.message.content[:300]!r}")
            print("This model may not support tool calling (or needs a different chat template).")
            return 1
        call = calls[0]
        print(f"  called {call.name}({json.dumps(call.arguments, ensure_ascii=False)})")
        if call.error or call.name != WEATHER.name or "kyoto" not in str(call.arguments.get("city", "")).lower():
            print("FAIL: the call doesn't match the tool (wrong name, arguments, or invalid JSON).")
            return 1

        messages += [first.message] + [Message.tool_result(c, json.dumps(RESULT)) for c in calls]
        second = turn(provider, messages, "2. answer")
        text = second.message.content.strip()
        print(f"  answer: {text[:300]!r}")
        if second.stop != END or not text:
            print("FAIL: expected a text answer after the tool result.")
            return 1
        if "18" not in text and "rain" not in text.lower():
            print("WARN: the answer doesn't mention the tool's result (18 °C, light rain).")
    except ProviderError as e:
        print(f"FAIL: {e}")
        return 1
    print("OK: tool calling works.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
