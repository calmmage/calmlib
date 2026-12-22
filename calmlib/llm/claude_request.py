"""Request differences for the Claude models that reject `temperature`.

Those models answer 400 to any sampling parameter. The newest of them also reject
forced tool use, which is how litellm asks for structured output on names it does
not know, so they get Anthropic's native JSON-schema output instead.
"""

import re
from typing import Any

from loguru import logger
from pydantic import BaseModel

# Opus 4.7, 4.8 and 5.x, Sonnet 5.x, Haiku 5.5, Fable and Mythos 5.x.
# Dates (claude-opus-4-20250514) and older names (claude-4.6-sonnet) do not match.
_REJECTS_TEMPERATURE = re.compile(
    r"claude-(?:(?:opus|sonnet|fable|mythos)-5|opus-4[-.][78]|haiku-5[-.]5)(?!\d)"
)


def rejects_temperature(model: str) -> bool:
    """True for a Claude model, under any provider prefix, that rejects temperature."""
    return bool(_REJECTS_TEMPERATURE.search(model))


def _native_schema_format(schema: type[BaseModel]) -> dict[str, Any]:
    """The `output_config.format` value for a Pydantic model."""
    from litellm import AnthropicConfig

    config = AnthropicConfig()
    output_format = config.map_response_format_to_anthropic_output_format(
        config.get_json_schema_from_pydantic_object(schema)
    )
    assert output_format is not None, f"No JSON schema for {schema.__name__}"
    return dict(output_format)


def model_kwargs(
    model: str,
    *,
    temperature: float | None,
    default_temperature: float,
    extra_kwargs: dict[str, Any],
    output_schema: type[BaseModel] | None = None,
) -> dict[str, Any]:
    """The litellm arguments that depend on the model, merged with `extra_kwargs`.

    `model` is the full litellm name. An explicit temperature is dropped, with a
    debug log, when the model rejects it.
    """
    kwargs = dict(extra_kwargs)
    if not rejects_temperature(model):
        kwargs["temperature"] = (
            temperature if temperature is not None else default_temperature
        )
        if output_schema:
            kwargs["response_format"] = output_schema
        return kwargs

    if temperature is not None:
        logger.debug(f"Dropping temperature={temperature}: {model} rejects it")
    if output_schema:
        # Only litellm's own Anthropic route passes output_config through.
        if model.startswith(("anthropic/", "claude-")):
            kwargs["output_config"] = {
                **(kwargs.get("output_config") or {}),
                "format": _native_schema_format(output_schema),
            }
        else:
            kwargs["response_format"] = output_schema
    return kwargs
