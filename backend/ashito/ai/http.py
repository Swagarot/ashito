"""Shared HTTP handling for the adapters that talk JSON over `requests`."""
import json

import requests

from .base import ProviderError, ToolCall

session = requests.Session()


def post_json(label, url, body, headers=None, timeout=300):
    return read_json(label, url, timeout, lambda: session.post(url, json=body, headers=headers or {}, timeout=timeout))


def get_json(label, url, headers=None, timeout=10):
    return read_json(label, url, timeout, lambda: session.get(url, headers=headers or {}, timeout=timeout))


def read_json(label, url, timeout, request):
    try:
        res = request()
    except requests.Timeout:
        raise ProviderError(f"{label} didn't answer within {timeout} s.", retryable=True)
    except requests.RequestException as e:
        raise ProviderError(f"Can't reach {label} at {url}: {e.__class__.__name__}.", retryable=True)
    if res.status_code >= 400:
        detail = error_detail(res)
        retryable = res.status_code == 429 or res.status_code >= 500
        raise ProviderError(f"{label} returned {res.status_code}: {detail}", retryable=retryable)
    try:
        return res.json()
    except ValueError:
        raise ProviderError(f"{label} sent a reply that isn't JSON.", retryable=True)


def error_detail(res):
    """The error message from a JSON error body ({"error": "..."} or
    {"error": {"message": "..."}}), else the start of the body."""
    try:
        err = res.json().get("error")
    except (ValueError, AttributeError):
        return res.text[:200] or res.reason
    if isinstance(err, dict):
        err = err.get("message")
    return str(err or res.reason)[:300]


def function_tools(tools):
    """Tools in the {"type": "function", ...} shape Ollama and OpenAI share."""
    return [
        {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
        for t in tools
    ]


def tool_call(index, call):
    """A ToolCall from an Ollama / OpenAI tool call ({id?, function: {name, arguments}})."""
    fn = call.get("function") or {}
    arguments, error = parse_arguments(fn.get("arguments"))
    # Older Ollama versions give calls no id; the loop needs one to pair each
    # result with its call.
    return ToolCall(id=call.get("id") or f"call_{index}", name=fn.get("name", ""), arguments=arguments, error=error)


def parse_arguments(value):
    """Tool-call arguments as a dict. Returns (arguments, error)."""
    if isinstance(value, dict):
        return value, None
    if value in (None, ""):
        return {}, None
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}, "The arguments weren't valid JSON."
    if not isinstance(parsed, dict):
        return {}, "The arguments must be a JSON object."
    return parsed, None
