"""Build providers from the model catalogue and the configured keys."""

import logging
import tomllib
from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr

from app.core.config import Settings
from app.providers.limits import Throttle
from app.providers.llm.adapters import AnthropicCompatibleProvider, OpenAICompatibleProvider
from app.providers.llm.base import LLMProvider, ModelCapabilities
from app.providers.llm.fake import FakeLLMProvider
from app.providers.llm.fallback import FallbackLLMProvider
from app.providers.llm.throttled import ThrottledLLMProvider

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def load_models() -> dict[str, ModelCapabilities]:
    raw = tomllib.loads(Path(__file__).with_name("models.toml").read_text(encoding="utf-8"))
    return {name: ModelCapabilities(name=name, **values) for name, values in raw.items()}


def create_provider(settings: Settings, name: str) -> LLMProvider | None:
    """Return None if the model's provider has no API key."""
    model = load_models().get(name)
    if model is None:
        raise ValueError(f"Unknown LLM model {name!r}. Describe it in models.toml")
    if model.endpoint == "local":
        if settings.environment == "production":
            raise ValueError("The Orbita LLM service is for local development only")
        return OpenAICompatibleProvider(
            model,
            SecretStr("local"),
            "http://orbita-chat:8080/v1",
            timeout=settings.llm_timeout_seconds,
        )
    if model.endpoint == "fake":
        if settings.environment == "production":
            raise ValueError("The fake LLM provider is for testing only")
        return FakeLLMProvider(model)
    key = settings.openai_api_key if model.endpoint == "openai" else settings.minimax_api_key
    if not key.get_secret_value().strip():
        return None
    timeout = settings.llm_timeout_seconds
    match model.endpoint:
        case "minimax-anthropic":
            url = settings.minimax_anthropic_base_url
            return AnthropicCompatibleProvider(model, key, url, timeout=timeout)
        case "minimax-openai":
            url = settings.minimax_openai_base_url
            return OpenAICompatibleProvider(model, key, url, timeout=timeout)
        case "openai":
            url = settings.openai_base_url
            return OpenAICompatibleProvider(model, key, url, timeout=timeout)


def throttled(
    provider: LLMProvider, throttle: Throttle | None, timeout: float, *, background: bool = False
) -> LLMProvider:
    """Share the rate limit of the MiniMax account. Other providers have limits of their own."""
    minimax = load_models()[provider.name].endpoint.startswith("minimax")
    if throttle is None or not minimax:
        return provider
    # Half of the deadline remains for the call itself.
    return ThrottledLLMProvider(
        provider,
        throttle,
        background=background,
        max_wait=min(timeout / 2, 30 if background else 5),
    )


def create_utility_llm(
    settings: Settings,
    timeout: float,
    throttle: Throttle | None = None,
    *,
    background: bool = False,
) -> FallbackLLMProvider:
    """The model for internal steps. It has no fallback, because the steps are optional."""
    provider = create_provider(settings, settings.llm_utility_model)
    if provider is None:
        logger.warning("llm_model_without_key", extra={"model": settings.llm_utility_model})
    else:
        provider = throttled(provider, throttle, timeout, background=background)
    # A hanging model must trip the circuit breaker before the deadline of the whole step.
    return FallbackLLMProvider([provider] if provider else [], timeout=0.9 * timeout)


def create_budget_llm(
    settings: Settings, throttle: Throttle | None = None
) -> FallbackLLMProvider | None:
    """The cheaper model for workspaces over their own limit."""
    if not settings.llm_budget_model:
        return None
    provider = create_provider(settings, settings.llm_budget_model)
    if provider is None:
        logger.warning("llm_model_without_key", extra={"model": settings.llm_budget_model})
        return None
    timeout = settings.llm_timeout_seconds
    return FallbackLLMProvider([throttled(provider, throttle, timeout)], timeout=timeout)


def create_llm(settings: Settings, throttle: Throttle | None = None) -> FallbackLLMProvider:
    """The answer model followed by every fallback whose provider has a key."""
    fallbacks = [name.strip() for name in settings.llm_fallback_models.split(",")]
    providers: list[LLMProvider] = []
    for name in dict.fromkeys([settings.llm_answer_model, *filter(None, fallbacks)]):
        provider = create_provider(settings, name)
        if provider is not None:
            providers.append(throttled(provider, throttle, settings.llm_timeout_seconds))
        elif name == settings.llm_answer_model and settings.environment == "production":
            raise ValueError("The selected answer model requires an API key")
        else:
            logger.warning("llm_model_without_key", extra={"model": name})
    return FallbackLLMProvider(providers, timeout=settings.llm_timeout_seconds)
