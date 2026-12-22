import json
import os
from collections import defaultdict
from collections.abc import AsyncGenerator, Generator
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from loguru import logger
from pydantic import BaseModel
from pydantic_settings import BaseSettings

from .claude_request import model_kwargs

if TYPE_CHECKING:
    from litellm.litellm_core_utils.streaming_handler import CustomStreamWrapper
    from litellm.types.utils import ModelResponse


# ---------------------------------------------
# region Settings and Configuration
# ---------------------------------------------


class LLMProviderSettings(BaseSettings):
    """Settings for the LLM Provider component."""

    # enabled: bool = False
    default_model: str = "claude-sonnet-5"  # Default model to use
    default_temperature: float = 0.7
    default_max_tokens: int = 1000
    default_timeout: int = 30
    # If False, only friends and admins can use LLM features
    allow_everyone: bool = False

    skip_import_check: bool = False  # Skip import check for dependencies

    class Config:
        env_prefix = "CALMLIB_LLM_PROVIDER_"
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


# Model name mapping for shortcuts
# This maps simple names to the provider-specific model names
MODEL_NAME_SHORTCUTS = {
    # === Anthropic (Claude) ===
    "claude-sonnet-5": "anthropic/claude-sonnet-5",
    "claude-opus-5-6": "anthropic/claude-opus-5-6",
    "claude-opus-5-5": "anthropic/claude-opus-5-5",
    "claude-opus-5": "anthropic/claude-opus-5",
    "claude-fable-5": "anthropic/claude-fable-5",
    "claude-fable-5-1": "anthropic/claude-fable-5-1",
    "claude-4.6-opus": "anthropic/claude-opus-4-6",
    "claude-4.6-sonnet": "anthropic/claude-sonnet-4-6",
    "claude-4.5-sonnet": "anthropic/claude-sonnet-4-5",
    "claude-4.5-haiku": "anthropic/claude-haiku-4-5",
    "claude-4.1-opus": "anthropic/claude-opus-4-1-20250805",
    "claude-4-opus": "anthropic/claude-opus-4-20250514",
    "claude-4-sonnet": "anthropic/claude-sonnet-4-20250514",
    "claude-3.7": "anthropic/claude-3-7-sonnet",
    "claude-3.7-max": "anthropic/claude-3-7-sonnet-max",
    "claude-3.5": "anthropic/claude-3-5-sonnet-20241022",
    "claude-3.5-sonnet": "anthropic/claude-3-5-sonnet",
    "claude-3.5-haiku": "anthropic/claude-3-5-haiku",
    "claude-3-opus": "anthropic/claude-3-opus",
    # === OpenAI ===
    "gpt-6-astra": "openai/gpt-6-astra",
    "gpt-6-astra-pro": "openai/gpt-6-astra-pro",
    "astra": "openai/gpt-6-astra",
    "gpt-5.3-codex": "openai/gpt-5.3-codex",
    "gpt-5.2": "openai/gpt-5.2",
    "gpt-5.1": "openai/gpt-5.1",
    "gpt-5": "openai/gpt-5",
    "gpt-5-mini": "openai/gpt-5-mini",
    "gpt-5-nano": "openai/gpt-5-nano",
    "gpt-5-chat": "openai/gpt-5-chat",
    "gpt-4.5": "openai/gpt-4.5-preview",
    "gpt-4.5-preview": "openai/gpt-4.5-preview",
    "gpt-4.1": "openai/gpt-4.1",
    "gpt-4.1-mini": "openai/gpt-4.1-mini",
    "gpt-4.1-nano": "openai/gpt-4.1-nano",
    "gpt-4o": "openai/gpt-4o",
    "gpt-4o-mini": "openai/gpt-4o-mini",
    "gpt-4-turbo": "openai/gpt-4-turbo-2024-04-09",
    "gpt-4": "openai/gpt-4",
    "gpt-3.5": "openai/gpt-3.5-turbo",
    "o3": "openai/o3",
    "o3-mini": "openai/o3-mini",
    "o4-mini": "openai/o4-mini",
    "o1": "openai/o1",
    "o1-mini": "openai/o1-mini",
    "o1-preview": "openai/o1-preview",
    # === Google (Gemini) ===
    "gemini-3.8-flash": "google/gemini-3.8-flash",
    "gemini-3.1-pro": "google/gemini-3.1-pro-preview",
    "gemini-3.1-flash-lite": "google/gemini-3.1-flash-lite-preview",
    "gemini-3-flash": "google/gemini-3-flash-preview",
    "gemini-2.5": "google/gemini-2.5-pro-max",
    "gemini-2.5-max": "google/gemini-2.5-pro-max",
    "gemini-2.5-exp": "google/gemini-2.5-pro-exp-03-25",
    "gemini-2.0-pro": "google/gemini-2.0-pro-exp",
    "gemini-2.0": "google/gemini-2.0-pro-exp",
    "gemini-2.0-flash": "google/gemini-2.0-flash",
    "gemini-2.0-flash-exp": "google/gemini-2.0-flash-thinking-exp",
    "gemini-exp-1206": "google/gemini-exp-1206",
    # === xAI (Grok) ===
    "grok-4.20": "xai/grok-4.20",
    "grok-4.6": "xai/grok-4.6",
    "grok-4": "xai/grok-4",
    "grok-4.1-fast": "xai/grok-4-1-fast-non-reasoning",
    "grok-3": "xai/grok-3-beta",
    "grok-3-fast": "xai/grok-3-fast-beta",
    "grok-3-mini": "xai/grok-3-mini-beta",
    "grok-2": "xai/grok-2-1212",
    # === Mistral ===
    "mistral-large-3": "mistral/mistral-large-latest",
    # === DeepSeek ===
    "deepseek-r2": "deepseek/deepseek-r2",
    "deepseek-v3.2": "deepseek/deepseek-v3.2",
    "deepseek-v3": "deepseek/deepseek-v3",
    # === Third-party (via OpenRouter / litellm) ===
    "kimi-k2.5": "openrouter/moonshotai/kimi-k2.5",
    "minimax-m2.5": "openrouter/minimax/minimax-m2.5",
    "glm-5": "openrouter/z-ai/glm-5",
    "muse-spark": "openrouter/meta/muse-spark-1.3",
    "muse-spark-1.3": "openrouter/meta/muse-spark-1.3",
    "muse-spark-contributor": "openrouter/meta/muse-spark-1.3-contributor",
    # === Cursor ===
    "cursor-fast": "cursor/cursor-fast",
    "cursor-small": "cursor/cursor-small",
    # === Local (Jan) ===
    # jan-local is resolved dynamically via discover_jan_model()
    "jan-local": "openai/jan-local",  # placeholder — resolved at query time
    # === Local (Ollama) ===
    "qwen-7b": "ollama/qwen2.5:7b",
    "qwen-3b": "ollama/qwen2.5:3b",
    "qwen-14b": "ollama/qwen2.5:14b",
    "llama3-8b": "ollama/llama3.1:8b",
    "llama3-1b": "ollama/llama3.2:1b",
    "gemma2-2b": "ollama/gemma2:2b",
    "gemma2-9b": "ollama/gemma2:9b",
    "deepseek-r1": "ollama/deepseek-r1:latest",
    "llama": "meta/llama",
}


@dataclass
class LLMModelParams:
    """Parameters for configuring the LLM model"""

    model: str = "claude-4-sonnet"
    temperature: float = 0.7
    max_tokens: int = 1000
    timeout: float | None = None
    max_retries: int = 2
    streaming: bool = False


@dataclass
class LLMQueryParams:
    """Parameters for the query itself"""

    system_message: str | None = None
    use_structured_output: bool = False
    structured_output_schema: Any | None = None


# ---------------------------------------------
# endregion Settings and Configuration
# ---------------------------------------------


def _is_connection_error(e: Exception) -> bool:
    """Check if an exception is a connection/network error (Jan unreachable)."""
    error_str = str(e).lower()
    indicators = ["connection refused", "connection error", "connect timeout", "no route to host", "unreachable"]
    return any(ind in error_str for ind in indicators) or isinstance(e, (ConnectionError, OSError))


def _resolve_size_to_model(size: str, model: str | None) -> str | None:
    """If size is provided and model is not, resolve size to a model name."""
    if model is not None:
        return model
    from .model_picker import ModelSize, get_model_by_size

    resolved_model, _ = get_model_by_size(size)
    return resolved_model


# ---------------------------------------------
# region LLM Provider Implementation
# ---------------------------------------------


class LLMProvider:
    """Main LLM Provider class for Botspot"""

    def __init__(self, settings: LLMProviderSettings):
        """Initialize the LLM Provider with the given settings."""
        self.settings = settings
        # In-memory storage for usage stats if MongoDB is not available
        self.usage_stats = defaultdict(int)

    def _get_full_model_name(self, model: str) -> str:
        """Convert a model shortcut to its full name for litellm."""
        from .model_picker import assert_model_provider_enabled

        assert_model_provider_enabled(model)
        if model == "jan-local":
            return self._resolve_jan_model()
        if "/" in model:  # Already a full name
            return model
        return MODEL_NAME_SHORTCUTS.get(model, model)

    @staticmethod
    def _resolve_jan_model() -> str:
        """Resolve jan-local to actual openai/<model-name> via discovery."""
        from .model_picker import discover_jan_model

        jan_model = discover_jan_model()
        if jan_model:
            return f"openai/{jan_model}"
        return "openai/jan-local"  # will fail at API call, caught by fallback

    def _prepare_messages(self, prompt: str, system_message: str | None = None) -> list:
        """Prepare messages for the LLM request."""
        messages = []

        # Add system message if provided
        if system_message:
            messages.append({"role": "system", "content": system_message})

        # Add user prompt
        messages.append({"role": "user", "content": prompt})

        return messages

    # ---------------------------------------------
    # region Synchronous Query Methods
    # ---------------------------------------------

    def query_llm_raw(
        self,
        prompt: str,
        *,
        system_message: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
        max_retries: int = 2,
        structured_output_schema: type[BaseModel] | None = None,
        **extra_kwargs,
    ) -> "ModelResponse | CustomStreamWrapper":
        """
        Raw query to the LLM - returns the complete response object.

        Args:
            prompt: The text prompt to send to the model
            system_message: Optional system message for the model
            model: Model name to use (can be a shortcut)
            temperature: Temperature for generation
            max_tokens: Maximum tokens to generate
            timeout: Request timeout
            max_retries: Number of times to retry failed requests
            structured_output_schema: Optional Pydantic model for structured output
            **extra_kwargs: Additional arguments to pass to the LLM

        Returns:
            Raw response from the LLM
        """

        from litellm import completion

        # Get model parameters with defaults
        model = model or self.settings.default_model
        max_tokens = max_tokens or self.settings.default_max_tokens
        timeout = timeout or self.settings.default_timeout

        # Get full model name
        full_model_name = self._get_full_model_name(model)

        # Prepare messages
        messages = self._prepare_messages(prompt, system_message)

        # Additional parameters
        params = {
            "max_tokens": max_tokens,
            "request_timeout": timeout,
            "num_retries": max_retries,
            **model_kwargs(
                full_model_name,
                temperature=temperature,
                default_temperature=self.settings.default_temperature,
                extra_kwargs=extra_kwargs,
                output_schema=structured_output_schema,
            ),
        }

        # Auto-inject api_base for Jan local models (only reachable when
        # JAN_ENABLED — _get_full_model_name raises otherwise).
        if model == "jan-local" and "api_base" not in params:
            from .model_picker import JAN_API_BASE

            params["api_base"] = JAN_API_BASE
            params.setdefault("api_key", "not-needed")

        logger.debug(f"Querying LLM with model {full_model_name}")

        # Make the actual API call — with Jan fallback on connection error
        try:
            response = completion(model=full_model_name, messages=messages, **params)
        except Exception as e:
            if model == "jan-local" and _is_connection_error(e):
                from .model_picker import SIZE_MODEL_MAP, ModelSize

                _, fallback = SIZE_MODEL_MAP[ModelSize.small]
                logger.warning(f"Jan connection failed ({e}), falling back to {fallback}")
                fallback_full = self._get_full_model_name(fallback)
                params.pop("api_base", None)
                params.pop("api_key", None)
                response = completion(
                    model=fallback_full, messages=messages, **params
                )
            else:
                raise

        return response

    def query_llm_text(
        self,
        prompt: str,
        *,
        system_message: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
        max_retries: int = 2,
        **extra_kwargs,
    ) -> str:
        """
        Query the LLM and return just the text response.

        Arguments are the same as query_llm_raw but returns a string.
        """
        from litellm.types.utils import (
            ModelResponse,
            StreamingChoices,
        )

        response = self.query_llm_raw(
            prompt=prompt,
            system_message=system_message,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
            max_retries=max_retries,
            **extra_kwargs,
        )
        assert isinstance(response, ModelResponse), "Expected ModelResponse"
        choice = response.choices[0]
        assert not isinstance(choice, StreamingChoices)
        message = choice.message
        # assert isinstance(message, LLMMessage), "Expected Message"
        content = message.content
        assert content is not None, "Expected non-None content from LLM response"
        return content

    def query_llm_stream(
        self,
        prompt: str,
        *,
        system_message: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
        max_retries: int = 2,
        **extra_kwargs,
    ) -> Generator[str, None, None]:
        """
        Stream text chunks from the LLM.

        Arguments are the same as query_llm_raw but returns a generator of text chunks.
        """

        from litellm import completion
        from litellm.litellm_core_utils.streaming_handler import CustomStreamWrapper

        # Get model parameters with defaults
        model = model or self.settings.default_model
        max_tokens = max_tokens or self.settings.default_max_tokens
        timeout = timeout or self.settings.default_timeout

        # Get full model name
        full_model_name = self._get_full_model_name(model)

        # Prepare messages
        messages = self._prepare_messages(prompt, system_message)

        # Make the actual API call with streaming
        response = completion(
            model=full_model_name,
            messages=messages,
            max_tokens=max_tokens,
            request_timeout=timeout,
            num_retries=max_retries,
            stream=True,
            **model_kwargs(
                full_model_name,
                temperature=temperature,
                default_temperature=self.settings.default_temperature,
                extra_kwargs=extra_kwargs,
            ),
        )
        assert isinstance(response, CustomStreamWrapper), "Expected ModelResponseStream"

        for chunk in response:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    def query_llm_structured[T: BaseModel](
        self,
        prompt: str,
        output_schema: type[T],
        *,
        system_message: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
        max_retries: int = 2,
        **extra_kwargs,
    ) -> T:
        """
        Query LLM with structured output.

        Args:
            output_schema: A Pydantic model class defining the structure
            max_retries: Number of retries for network errors (passed to litellm)
            Other arguments same as query_llm_raw

        Returns:
            An instance of the provided Pydantic model
        """
        from litellm import completion
        from litellm.types.utils import ModelResponse, StreamingChoices
        from pydantic import ValidationError

        # Get model parameters with defaults
        model = model or self.settings.default_model
        max_tokens = max_tokens or self.settings.default_max_tokens
        timeout = timeout or self.settings.default_timeout

        # Get full model name
        full_model_name = self._get_full_model_name(model)

        # Prepare messages and add structured output instructions
        enhanced_system = system_message or ""
        enhanced_system += "\nYou MUST respond with a valid JSON object that conforms to the specified schema."

        messages = self._prepare_messages(prompt, enhanced_system)

        # Application-level retry for validation errors
        # This handles cases where the LLM returns malformed JSON or missing fields
        application_retries = 3
        last_error = None

        for attempt in range(application_retries):
            try:
                # Make the API call
                response = completion(
                    model=full_model_name,
                    messages=messages,
                    max_tokens=max_tokens,
                    request_timeout=timeout,
                    num_retries=max_retries,  # Network-level retries
                    **model_kwargs(
                        full_model_name,
                        temperature=temperature,
                        default_temperature=self.settings.default_temperature,
                        extra_kwargs=extra_kwargs,
                        output_schema=output_schema,
                    ),
                )

                # Track usage (approximate tokens)
                assert isinstance(response, ModelResponse), "Expected ModelResponse"
                choice = response.choices[0]
                assert not isinstance(choice, StreamingChoices)
                content = choice.message.content
                assert content is not None, (
                    "Expected non-None content from LLM response"
                )

                # Parse the response into the Pydantic model
                result_json = json.loads(content)
                # unwrap litellm tool-use wrapper if present
                if "parameter" in result_json and len(result_json) == 1:
                    result_json = result_json["parameter"]
                return output_schema(**result_json)

            except (ValidationError, json.JSONDecodeError, AssertionError) as e:
                last_error = e
                if attempt < application_retries - 1:
                    logger.warning(
                        f"Structured output validation failed (attempt {attempt + 1}/{application_retries}): {e}"
                    )
                    # Continue to next attempt
                else:
                    # Final attempt failed, re-raise
                    logger.error(
                        f"Structured output validation failed after {application_retries} attempts"
                    )
                    raise

    # ---------------------------------------------
    # endregion Synchronous Query Methods
    # ---------------------------------------------

    # ---------------------------------------------
    # region Asynchronous Query Methods
    # ---------------------------------------------

    async def aquery_llm_raw(
        self,
        prompt: str,
        *,
        system_message: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
        max_retries: int = 2,
        structured_output_schema: type[BaseModel] | None = None,
        **extra_kwargs,
    ) -> "ModelResponse":
        """
        Async raw query to the LLM - returns the complete response object.

        Args are the same as query_llm_raw but using async/await.
        """
        from litellm import acompletion
        from litellm.types.utils import ModelResponse

        # Get model parameters with defaults
        model = model or self.settings.default_model
        max_tokens = max_tokens or self.settings.default_max_tokens
        timeout = timeout or self.settings.default_timeout

        # Get full model name
        full_model_name = self._get_full_model_name(model)

        # Prepare messages
        messages = self._prepare_messages(prompt, system_message)

        # Additional parameters
        params = {
            "max_tokens": max_tokens,
            "request_timeout": timeout,
            "num_retries": max_retries,
            **model_kwargs(
                full_model_name,
                temperature=temperature,
                default_temperature=self.settings.default_temperature,
                extra_kwargs=extra_kwargs,
                output_schema=structured_output_schema,
            ),
        }

        logger.debug(f"Async querying LLM with model {full_model_name}")

        # Make the actual API call
        response = await acompletion(model=full_model_name, messages=messages, **params)

        assert isinstance(response, ModelResponse), (
            "Expected ModelResponse but got CustomStreamWrapper"
        )
        return response

    async def aquery_llm_text(
        self,
        prompt: str,
        *,
        system_message: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
        max_retries: int = 2,
        **extra_kwargs,
    ) -> str:
        """
        Async query to the LLM returning just the text response.

        Arguments are the same as aquery_llm_raw but returns a string.
        """
        from litellm.types.utils import ModelResponse, StreamingChoices

        response = await self.aquery_llm_raw(
            prompt=prompt,
            system_message=system_message,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout=timeout,
            max_retries=max_retries,
            **extra_kwargs,
        )
        assert isinstance(response, ModelResponse), "Expected ModelResponse"
        choice = response.choices[0]
        assert choice is not None and not isinstance(choice, StreamingChoices), (
            "Expected ModelResponse but got CustomStreamWrapper"
        )
        content = choice.message.content
        assert content is not None, "Expected non-None content from LLM response"
        return content

    async def aquery_llm_stream(
        self,
        prompt: str,
        *,
        system_message: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
        max_retries: int = 2,
        **extra_kwargs,
    ) -> AsyncGenerator[str, None]:
        """
        Async stream text chunks from the LLM.

        Arguments are the same as aquery_llm_raw but returns an async generator of text chunks.
        """
        from litellm import acompletion
        from litellm.litellm_core_utils.streaming_handler import CustomStreamWrapper

        # Get model parameters with defaults
        model = model or self.settings.default_model
        max_tokens = max_tokens or self.settings.default_max_tokens
        timeout = timeout or self.settings.default_timeout

        # Get full model name
        full_model_name = self._get_full_model_name(model)

        # Prepare messages
        messages = self._prepare_messages(prompt, system_message)

        # Make the actual API call with streaming
        response = await acompletion(
            model=full_model_name,
            messages=messages,
            max_tokens=max_tokens,
            request_timeout=timeout,
            num_retries=max_retries,
            stream=True,
            **model_kwargs(
                full_model_name,
                temperature=temperature,
                default_temperature=self.settings.default_temperature,
                extra_kwargs=extra_kwargs,
            ),
        )
        assert isinstance(response, CustomStreamWrapper)
        async for chunk in response:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    async def aquery_llm_structured[T: BaseModel](
        self,
        prompt: str,
        output_schema: type[T],
        *,
        system_message: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        timeout: float | None = None,
        max_retries: int = 2,
        **extra_kwargs,
    ) -> T:
        """
        Async query LLM with structured output.

        Args:
            output_schema: A Pydantic model class defining the structure
            max_retries: Number of retries for network errors (passed to litellm)
            Other arguments same as aquery_llm_raw

        Returns:
            An instance of the provided Pydantic model
        """
        from litellm import acompletion
        from litellm.types.utils import ModelResponse, StreamingChoices
        from pydantic import ValidationError

        # Get model parameters with defaults
        model = model or self.settings.default_model
        max_tokens = max_tokens or self.settings.default_max_tokens
        timeout = timeout or self.settings.default_timeout

        # Get full model name
        full_model_name = self._get_full_model_name(model)

        # Prepare messages and add structured output instructions
        enhanced_system = system_message or ""
        enhanced_system += "\nYou MUST respond with a valid JSON object that conforms to the specified schema."

        messages = self._prepare_messages(prompt, enhanced_system)

        # Application-level retry for validation errors
        # This handles cases where the LLM returns malformed JSON or missing fields
        application_retries = 3
        last_error = None

        for attempt in range(application_retries):
            try:
                # Make the API call
                response = await acompletion(
                    model=full_model_name,
                    messages=messages,
                    max_tokens=max_tokens,
                    request_timeout=timeout,
                    num_retries=max_retries,  # Network-level retries
                    **model_kwargs(
                        full_model_name,
                        temperature=temperature,
                        default_temperature=self.settings.default_temperature,
                        extra_kwargs=extra_kwargs,
                        output_schema=output_schema,
                    ),
                )

                # Track usage (approximate tokens)
                assert isinstance(response, ModelResponse)
                choice = response.choices[0]
                assert not isinstance(choice, StreamingChoices)
                content = choice.message.content

                assert content is not None, (
                    "Expected non-None content from LLM response"
                )

                # Parse the response into the Pydantic model
                result_text = content
                result_json = json.loads(result_text)
                # unwrap litellm tool-use wrapper if present
                if "parameter" in result_json and len(result_json) == 1:
                    result_json = result_json["parameter"]
                return output_schema(**result_json)

            except (ValidationError, json.JSONDecodeError, AssertionError) as e:
                last_error = e
                if attempt < application_retries - 1:
                    logger.warning(
                        f"Structured output validation failed (attempt {attempt + 1}/{application_retries}): {e}"
                    )
                    # Continue to next attempt
                else:
                    # Final attempt failed, re-raise
                    logger.error(
                        f"Structured output validation failed after {application_retries} attempts"
                    )
                    raise

    # ---------------------------------------------
    # endregion Asynchronous Query Methods
    # ---------------------------------------------


# ---------------------------------------------
# endregion LLM Provider Implementation
# ---------------------------------------------


# ---------------------------------------------
# region Initialization and Dispatcher Setup
# ---------------------------------------------


def initialize(settings: LLMProviderSettings) -> LLMProvider:
    """Initialize the LLM Provider component."""
    logger.debug("Initializing LLM Provider component")

    # Check for API keys
    if not settings.skip_import_check:
        api_keys_env_names = {
            "OpenAI": "CALMMAGE_OPENAI_API_KEY",
            "Anthropic": "CALMMAGE_ANTHROPIC_API_KEY",
            "Google/Gemini": "CALMMAGE_GEMINI_API_KEY",
            "xAI/Grok": "CALMMAGE_XAI_API_KEY",
            # "Huggingface": "HUGGINGFACE_TOKEN",
            # "Cohere": "COHERE_API_KEY",
            # "Mistral": "MISTRAL_API_KEY",
            # "Deepseek": "DEEPSEEK_API_KEY",
            # "Fireworks": "FIREWORKS_API_KEY",
        }

        # Check which API keys are available using calmmage env discovery
        from calmlib.utils.env_discovery import find_env_key

        available_keys = []
        for provider_name, env_key in api_keys_env_names.items():
            # First try calmmage-prefixed key, then fall back to standard key
            api_key = find_env_key(env_key)
            if env_key.startswith("CALMMAGE_"):
                standard_key = env_key.replace("CALMMAGE_", "")
                if api_key and not os.getenv(standard_key):
                    os.environ[standard_key] = api_key
                else:
                    # Fallback to standard key name (e.g., OPENAI_API_KEY)
                    api_key = find_env_key(standard_key)

            if api_key:
                logger.debug(f"✅ {provider_name} API key found ({env_key})")
                available_keys.append(provider_name)
            else:
                logger.debug(f"⚠️ {provider_name} API key not found ({env_key})")

        if not available_keys:
            logger.warning(
                "No API keys found. You'll need to set at least one API key to use LLM features.\n"
                "Run: uv run typer tools/env_setup_script/cli.py run setup\n"
                "Or set manually: CALMMAGE_OPENAI_API_KEY, CALMMAGE_ANTHROPIC_API_KEY, CALMMAGE_GOOGLE_AI_API_KEY"
            )

    provider = LLMProvider(settings)

    return provider


# ---------------------------------------------
# endregion Initialization and Dispatcher Setup
# ---------------------------------------------


# ---------------------------------------------
# region Utils
# ---------------------------------------------


@lru_cache
def get_llm_provider() -> LLMProvider:
    """Get the LLM Provider from dependency manager."""
    litellm_provider = initialize(LLMProviderSettings())
    return litellm_provider


# Convenience functions for direct use
def query_llm_text(
    prompt: str,
    *,
    system_message: str | None = None,
    model: str | None = None,
    size: str | None = None,
    **kwargs: Any,
) -> str:
    """
    Query the LLM and return the text response.

    This is a convenience function that uses the global LLM provider.

    Args:
        size: Optional size tier ("small", "med", "big") — resolves to a model.
              Ignored if model is explicitly set.
    """
    if size and not model:
        model = _resolve_size_to_model(size, model)
    provider = get_llm_provider()
    return provider.query_llm_text(
        prompt=prompt, system_message=system_message, model=model, **kwargs
    )


def query_llm_raw(
    prompt: str,
    *,
    system_message: str | None = None,
    model: str | None = None,
    size: str | None = None,
    **kwargs: Any,
) -> "ModelResponse":
    """
    Query the LLM and return the complete response object.

    This is a convenience function that uses the global LLM provider.

    Args:
        size: Optional size tier ("small", "med", "big") — resolves to a model.
    """
    if size and not model:
        model = _resolve_size_to_model(size, model)
    provider = get_llm_provider()
    return provider.query_llm_raw(
        prompt=prompt, system_message=system_message, model=model, **kwargs
    )


def query_llm_structured[T: BaseModel](
    prompt: str,
    output_schema: type[T],
    *,
    system_message: str | None = None,
    model: str | None = None,
    size: str | None = None,
    **kwargs: Any,
) -> T:
    """
    Query LLM with structured output.

    Args:
        size: Optional size tier ("small", "med", "big") — resolves to a model.
    """
    if size and not model:
        model = _resolve_size_to_model(size, model)
    provider = get_llm_provider()
    return provider.query_llm_structured(
        prompt=prompt,
        output_schema=output_schema,
        system_message=system_message,
        model=model,
        **kwargs,
    )


async def aquery_llm_text(
    prompt: str,
    *,
    system_message: str | None = None,
    model: str | None = None,
    size: str | None = None,
    **kwargs: Any,
) -> str:
    """
    Async query the LLM and return the text response.

    This is a convenience function that uses the global LLM provider.
    """
    if size and not model:
        model = _resolve_size_to_model(size, model)
    provider = get_llm_provider()
    return await provider.aquery_llm_text(
        prompt=prompt, system_message=system_message, model=model, **kwargs
    )


async def astream_llm(
    prompt: str,
    *,
    system_message: str | None = None,
    model: str | None = None,
    **kwargs: Any,
) -> AsyncGenerator[str, None]:
    """
    Async stream text chunks from the LLM.

    This is a convenience function that uses the global LLM provider.

    Args:
        prompt: The text prompt to send to the LLM
        system_message: Optional system message to prepend
        model: Optional model to use (defaults to provider default)
        **kwargs: Additional arguments to pass to the LLM provider

    Returns:
        An async generator that yields text chunks as they become available
    """
    provider = get_llm_provider()
    async for chunk in provider.aquery_llm_stream(
        prompt=prompt, system_message=system_message, model=model, **kwargs
    ):
        yield chunk


async def aquery_llm_structured[T: BaseModel](
    prompt: str,
    output_schema: type[T],
    *,
    system_message: str | None = None,
    model: str | None = None,
    size: str | None = None,
    **kwargs: Any,
) -> T:
    """Async query LLM with structured output."""
    if size and not model:
        model = _resolve_size_to_model(size, model)
    provider = get_llm_provider()
    return await provider.aquery_llm_structured(
        prompt=prompt,
        output_schema=output_schema,
        system_message=system_message,
        model=model,
        **kwargs,
    )


async def aquery_llm_raw(
    prompt: str,
    *,
    system_message: str | None = None,
    model: str | None = None,
    size: str | None = None,
    **kwargs: Any,
) -> "ModelResponse":
    """Async raw query to the LLM - returns the complete response object."""
    if size and not model:
        model = _resolve_size_to_model(size, model)
    provider = get_llm_provider()
    return await provider.aquery_llm_raw(
        prompt=prompt, system_message=system_message, model=model, **kwargs
    )


# ---------------------------------------------
# endregion Utils
# ---------------------------------------------


if __name__ == "__main__":
    print("Hello, world!")
