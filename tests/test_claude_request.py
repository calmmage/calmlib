"""Requests for the Claude models that reject temperature and forced tool use."""

import asyncio

import litellm
import pytest
from pydantic import BaseModel, Field

from calmlib.llm.claude_request import model_kwargs, rejects_temperature
from calmlib.llm.litellm_wrapper import LLMProvider, LLMProviderSettings


class Item(BaseModel):
    name: str


class Answer(BaseModel):
    score: int = Field(ge=0, le=9)
    items: list[Item]


REPLY = '{"score": 1, "items": [{"name": "x"}]}'


@pytest.mark.parametrize(
    "model, expected",
    [
        ("anthropic/claude-opus-5-6", True),
        ("openrouter/anthropic/claude-opus-5.6", True),
        ("anthropic/claude-opus-4-8", True),
        ("anthropic/claude-sonnet-5", True),
        ("anthropic/claude-haiku-5-5", True),
        ("anthropic/claude-opus-4-6", False),
        ("anthropic/claude-opus-4-20250514", False),
        ("anthropic/claude-sonnet-4-5", False),
        ("anthropic/claude-haiku-4-5", False),
        ("openai/gpt-5", False),
    ],
)
def test_rejects_temperature(model, expected):
    assert rejects_temperature(model) is expected


@pytest.fixture
def sent(monkeypatch):
    """Record the litellm arguments and answer with a fixed JSON reply."""
    calls = []

    def reply(**kwargs):
        calls.append(kwargs)
        message = {"role": "assistant", "content": REPLY}
        return litellm.ModelResponse(choices=[{"index": 0, "message": message}])

    async def areply(**kwargs):
        return reply(**kwargs)

    monkeypatch.setattr(litellm, "completion", reply)
    monkeypatch.setattr(litellm, "acompletion", areply)
    return calls


def _structured_calls(model, **kwargs):
    provider = LLMProvider(LLMProviderSettings(_env_file=None))
    provider.query_llm_raw("hi", model=model, structured_output_schema=Answer, **kwargs)
    answer = provider.query_llm_structured("hi", Answer, model=model, **kwargs)
    async_answer = asyncio.run(
        provider.aquery_llm_structured("hi", Answer, model=model, **kwargs)
    )
    assert answer == async_answer == Answer.model_validate_json(REPLY)


def test_opus_5_6_gets_native_schema_and_no_temperature(sent):
    _structured_calls("claude-opus-5-6", temperature=0.3)
    assert len(sent) == 3
    for call in sent:
        assert "temperature" not in call and "response_format" not in call
        schema = call["output_config"]["format"]["schema"]
        assert schema["additionalProperties"] is False
        assert schema["properties"]["items"]["items"]["additionalProperties"] is False


@pytest.mark.parametrize("model", ["claude-4.6-sonnet", "gpt-4.1"])
def test_other_models_keep_temperature_and_response_format(sent, model):
    _structured_calls(model)
    assert len(sent) == 3
    for call in sent:
        assert call["temperature"] == 0.7
        assert call["response_format"] is Answer
        assert "output_config" not in call


def test_caller_effort_is_kept_next_to_the_schema():
    kwargs = model_kwargs(
        "anthropic/claude-opus-5-6",
        temperature=None,
        default_temperature=0.7,
        extra_kwargs={"output_config": {"effort": "high"}},
        output_schema=Answer,
    )
    assert kwargs["output_config"]["effort"] == "high"
    assert kwargs["output_config"]["format"]["type"] == "json_schema"
