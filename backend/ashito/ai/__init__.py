"""The AI provider: one interface (base.Provider), three adapters, chosen in
.env. The feature is off unless AI_PROVIDER is set.

  AI_PROVIDER=ollama     Ollama's native API     (AI_BASE_URL, AI_MODEL, AI_NUM_CTX)
  AI_PROVIDER=openai     any OpenAI-compatible   (AI_BASE_URL, AI_MODEL, AI_API_KEY?)
  AI_PROVIDER=anthropic  Anthropic's API         (AI_API_KEY, AI_MODEL?, AI_EFFORT?)

  GET /ai/status   whether AI is on, and which provider and model
  python -m ashito.ai.check   tries a tool call against the configured provider
"""
import logging

from flask import Blueprint, current_app, jsonify
from flask_jwt_extended import jwt_required

from .base import Message, Provider, ProviderError, Reply, Tool, ToolCall  # noqa: F401

log = logging.getLogger(__name__)

PROVIDERS = ("ollama", "openai", "anthropic")
EFFORTS = ("low", "medium", "high", "xhigh", "max")


class ConfigError(Exception):
    pass


def build_provider(config):
    """The provider described by the AI_* settings, or None when AI is off.
    Raises ConfigError with a message meant for whoever edits .env."""
    kind = (config.get("AI_PROVIDER") or "").strip().lower()
    if not kind:
        return None
    if kind not in PROVIDERS:
        raise ConfigError(f"AI_PROVIDER must be one of {', '.join(PROVIDERS)} (got {kind!r}).")
    model = (config.get("AI_MODEL") or "").strip()
    base_url = (config.get("AI_BASE_URL") or "").strip()
    api_key = config.get("AI_API_KEY") or None
    timeout = config.get("AI_TIMEOUT") or 300

    if kind in ("ollama", "openai"):
        if not base_url:
            raise ConfigError(f"AI_BASE_URL is required with AI_PROVIDER={kind}.")
        if not base_url.startswith(("http://", "https://")):
            raise ConfigError("AI_BASE_URL must start with http:// or https://.")
        if not model:
            raise ConfigError(f"AI_MODEL is required with AI_PROVIDER={kind}.")

    if kind == "ollama":
        from .ollama import OllamaProvider
        return OllamaProvider(base_url, model, num_ctx=config.get("AI_NUM_CTX") or 16384, timeout=timeout)
    if kind == "openai":
        from .openai_compat import OpenAICompatProvider
        return OpenAICompatProvider(
            base_url, model, api_key=api_key, max_tokens=config.get("AI_MAX_TOKENS"), timeout=timeout,
        )

    effort = (config.get("AI_EFFORT") or "").strip().lower() or None
    if effort and effort not in EFFORTS:
        raise ConfigError(f"AI_EFFORT must be one of {', '.join(EFFORTS)} (got {effort!r}).")
    from .anthropic_provider import DEFAULT_MODEL, AnthropicProvider
    return AnthropicProvider(
        model=model or DEFAULT_MODEL, api_key=api_key, base_url=base_url or None,
        max_tokens=config.get("AI_MAX_TOKENS") or 16000, effort=effort,
        fallbacks=config.get("AI_ANTHROPIC_FALLBACKS", True), timeout=timeout,
    )


def init_app(app):
    """Build the provider once at startup. A bad setting turns AI off with a
    logged reason instead of stopping the whole app."""
    provider, error = None, None
    try:
        provider = build_provider(app.config)
    except ConfigError as e:
        error = str(e)
        log.error("AI is off: %s", error)
    app.extensions["ai"] = provider
    app.extensions["ai_error"] = error
    app.register_blueprint(bp)


def get_provider():
    """The app's provider, or None when AI is off."""
    return current_app.extensions.get("ai")


bp = Blueprint("ai", __name__, url_prefix="/ai")


@bp.get("/status")
@jwt_required()
def status():
    provider = get_provider()
    if provider is None:
        body = {"enabled": False}
        if current_app.extensions.get("ai_error"):
            body["error"] = "AI is set up incorrectly on the server; see its log."
        return jsonify(body)
    return jsonify({"enabled": True, "provider": provider.name, "model": provider.model})


from . import api  # noqa: E402,F401  (the chat's routes, on the same blueprint)
