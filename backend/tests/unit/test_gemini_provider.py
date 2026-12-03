"""Unit tests for GeminiLLMProvider, SDK error mapping, retries, timeouts, and validation."""

import asyncio
from types import SimpleNamespace

from google.genai import errors as genai_errors
import httpx
import pytest

from app.classification.schemas import IntentCategory, LLMClassificationPayload
from app.llm.exceptions import (
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMProviderError,
    LLMRateLimitError,
    LLMResponseValidationError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.llm.gemini_provider import GeminiLLMProvider
from app.llm.schemas import StructuredGenerationRequest


def _sample_request(timeout_seconds: float | None = None) -> StructuredGenerationRequest:
    return StructuredGenerationRequest(
        system_instruction="Classify intent strictly.",
        user_content="<untrusted_user_message>Compare RAG and fine-tuning</untrusted_user_message>",
        temperature=0.0,
        max_output_tokens=256,
        timeout_seconds=timeout_seconds,
    )


def _valid_raw_response(
    json_text: str,
    *,
    prompt_tokens: int | None = 120,
    completion_tokens: int | None = 45,
    total_tokens: int | None = 165,
    finish_reason: str = "STOP",
) -> SimpleNamespace:
    usage = (
        SimpleNamespace(
            prompt_token_count=prompt_tokens,
            candidates_token_count=completion_tokens,
            total_token_count=total_tokens,
        )
        if prompt_tokens is not None
        else None
    )
    return SimpleNamespace(
        text=json_text,
        candidates=[
            SimpleNamespace(
                finish_reason=finish_reason,
                content=SimpleNamespace(parts=[SimpleNamespace(text=json_text)]),
            )
        ],
        usage_metadata=usage,
        response_id="resp-123",
    )


class FakeAsyncModels:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[dict] = []

    async def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        result = self._handler(len(self.calls), kwargs)
        if asyncio.iscoroutine(result):
            return await result
        return result


class FakeGenAIClient:
    def __init__(self, handler) -> None:
        self.models = FakeAsyncModels(handler)
        self.closed = False
        self.aio = SimpleNamespace(models=self.models, aclose=self._aclose)

    async def _aclose(self) -> None:
        self.closed = True


async def test_missing_or_placeholder_config_raises_configuration_error() -> None:
    provider_no_key = GeminiLLMProvider(api_key=None, model="configured-model")
    with pytest.raises(LLMConfigurationError):
        await provider_no_key.generate_structured(_sample_request(), LLMClassificationPayload)

    provider_placeholder_key = GeminiLLMProvider(
        api_key="your-gemini-api-key-here", model="configured-model"
    )
    with pytest.raises(LLMConfigurationError):
        await provider_placeholder_key.generate_structured(
            _sample_request(), LLMClassificationPayload
        )

    provider_no_model = GeminiLLMProvider(api_key="test-key", model=None)
    with pytest.raises(LLMConfigurationError):
        await provider_no_model.generate_structured(_sample_request(), LLMClassificationPayload)


async def test_reuses_single_client_configures_ms_timeout_and_parses_usage() -> None:
    created_clients: list[dict] = []
    valid_json = (
        '{"intent":"RESEARCH","confidence":0.92,"reason_code":"COMPARATIVE_RESEARCH",'
        '"requires_clarification":false,"clarification_question":null,'
        '"user_response":"Ready for research.","research_allowed":true}'
    )

    def handler(_attempt: int, _kwargs: dict):
        return _valid_raw_response(valid_json, prompt_tokens=150, completion_tokens=30, total_tokens=180)

    fake_client = FakeGenAIClient(handler)

    def client_factory(**kwargs):
        created_clients.append(kwargs)
        return fake_client

    provider = GeminiLLMProvider(
        api_key="test-key",
        model="configured-gemini-model",
        timeout_seconds=12.5,
        max_retries=1,
        retry_backoff_seconds=0.0,
        client_factory=client_factory,
    )

    res1 = await provider.generate_structured(_sample_request(), LLMClassificationPayload)
    res2 = await provider.generate_structured(_sample_request(), LLMClassificationPayload)

    assert len(created_clients) == 1
    assert created_clients[0]["http_options"].timeout == 12500
    assert created_clients[0]["http_options"].retry_options.attempts == 1
    assert res1.parsed.intent == IntentCategory.RESEARCH
    assert res1.token_usage.prompt_tokens == 150
    assert res1.token_usage.completion_tokens == 30
    assert res1.token_usage.total_tokens == 180
    assert res1.provider == "gemini"
    assert res1.model == "configured-gemini-model"
    assert res2.retry_count == 0

    await provider.close()
    assert fake_client.closed is True


async def test_transient_timeout_retries_once_and_succeeds() -> None:
    valid_json = (
        '{"intent":"GENERAL_QUESTION","confidence":0.88,"reason_code":"CONCEPT_EXPLANATION",'
        '"requires_clarification":false,"clarification_question":null,'
        '"user_response":"Direct explanation.","research_allowed":false}'
    )

    async def handler(attempt: int, _kwargs: dict):
        if attempt == 1:
            await asyncio.sleep(0.2)
        return _valid_raw_response(valid_json, prompt_tokens=None)

    fake_client = FakeGenAIClient(handler)
    provider = GeminiLLMProvider(
        api_key="test-key",
        model="configured-model",
        timeout_seconds=0.05,
        max_retries=1,
        retry_backoff_seconds=0.0,
        client=fake_client,
    )

    res = await provider.generate_structured(_sample_request(), LLMClassificationPayload)
    assert res.parsed.intent == IntentCategory.GENERAL_QUESTION
    assert res.retry_count == 1
    assert res.token_usage.total_tokens is None
    assert len(fake_client.models.calls) == 2


async def test_timeout_exhaustion_raises_llm_timeout_error() -> None:
    async def handler(_attempt: int, _kwargs: dict):
        await asyncio.sleep(0.2)
        return _valid_raw_response("{}")

    fake_client = FakeGenAIClient(handler)
    provider = GeminiLLMProvider(
        api_key="test-key",
        model="configured-model",
        timeout_seconds=0.03,
        max_retries=1,
        retry_backoff_seconds=0.0,
        client=fake_client,
    )

    with pytest.raises(LLMTimeoutError):
        await provider.generate_structured(_sample_request(), LLMClassificationPayload)
    assert len(fake_client.models.calls) == 2


async def test_rate_limit_and_503_errors_retry_then_raise() -> None:
    def rate_limit_handler(_attempt: int, _kwargs: dict):
        raise genai_errors.APIError(429, {"error": {"message": "Quota exceeded"}})

    rl_client = FakeGenAIClient(rate_limit_handler)
    rl_provider = GeminiLLMProvider(
        api_key="test-key",
        model="configured-model",
        max_retries=1,
        retry_backoff_seconds=0.0,
        client=rl_client,
    )
    with pytest.raises(LLMRateLimitError):
        await rl_provider.generate_structured(_sample_request(), LLMClassificationPayload)
    assert len(rl_client.models.calls) == 2

    def unavailable_handler(_attempt: int, _kwargs: dict):
        raise genai_errors.APIError(503, {"error": {"message": "Service unavailable"}})

    unavail_client = FakeGenAIClient(unavailable_handler)
    unavail_provider = GeminiLLMProvider(
        api_key="test-key",
        model="configured-model",
        max_retries=1,
        retry_backoff_seconds=0.0,
        client=unavail_client,
    )
    with pytest.raises(LLMUnavailableError):
        await unavail_provider.generate_structured(_sample_request(), LLMClassificationPayload)
    assert len(unavail_client.models.calls) == 2


async def test_network_error_retries_and_maps_to_unavailable() -> None:
    def network_handler(_attempt: int, _kwargs: dict):
        raise httpx.ConnectError("Connection refused")

    fake_client = FakeGenAIClient(network_handler)
    provider = GeminiLLMProvider(
        api_key="test-key",
        model="configured-model",
        max_retries=1,
        retry_backoff_seconds=0.0,
        client=fake_client,
    )
    with pytest.raises(LLMUnavailableError):
        await provider.generate_structured(_sample_request(), LLMClassificationPayload)
    assert len(fake_client.models.calls) == 2


@pytest.mark.parametrize("status_code", [401, 403])
async def test_authentication_failures_do_not_retry(status_code: int) -> None:
    def auth_handler(_attempt: int, _kwargs: dict):
        raise genai_errors.APIError(status_code, {"error": {"message": "Invalid API key"}})

    fake_client = FakeGenAIClient(auth_handler)
    provider = GeminiLLMProvider(
        api_key="bad-key",
        model="configured-model",
        max_retries=2,
        retry_backoff_seconds=0.0,
        client=fake_client,
    )
    with pytest.raises(LLMAuthenticationError):
        await provider.generate_structured(_sample_request(), LLMClassificationPayload)
    assert len(fake_client.models.calls) == 1


async def test_permanent_client_error_does_not_retry() -> None:
    def bad_request_handler(_attempt: int, _kwargs: dict):
        raise genai_errors.APIError(400, {"error": {"message": "Malformed parameter"}})

    fake_client = FakeGenAIClient(bad_request_handler)
    provider = GeminiLLMProvider(
        api_key="test-key",
        model="configured-model",
        max_retries=2,
        retry_backoff_seconds=0.0,
        client=fake_client,
    )
    with pytest.raises(LLMProviderError) as exc_info:
        await provider.generate_structured(_sample_request(), LLMClassificationPayload)
    assert exc_info.value.retryable is False
    assert len(fake_client.models.calls) == 1


@pytest.mark.parametrize(
    "raw_response",
    [
        SimpleNamespace(candidates=[], prompt_feedback=SimpleNamespace(block_reason="SAFETY")),
        _valid_raw_response("", finish_reason="STOP"),
        _valid_raw_response("not-json-at-all"),
        _valid_raw_response(
            '{"intent":"EXECUTE_SHELL","confidence":0.9,"reason_code":"BAD_ENUM",'
            '"requires_clarification":false,"user_response":"ok","research_allowed":false}'
        ),
        _valid_raw_response(
            '{"intent":"RESEARCH","confidence":1.5,"reason_code":"OUT_OF_RANGE",'
            '"requires_clarification":false,"user_response":"ok","research_allowed":true}'
        ),
        _valid_raw_response(
            '{"intent":"RESEARCH","confidence":0.9,"reason_code":"EXTRA_FIELD",'
            '"requires_clarification":false,"user_response":"ok","research_allowed":true,"hack":1}'
        ),
        _valid_raw_response("{}", finish_reason="SAFETY"),
    ],
)
async def test_malformed_blocked_and_invalid_schema_responses_fail_validation(
    raw_response: SimpleNamespace,
) -> None:
    fake_client = FakeGenAIClient(lambda _attempt, _kwargs: raw_response)
    provider = GeminiLLMProvider(
        api_key="test-key",
        model="configured-model",
        max_retries=1,
        retry_backoff_seconds=0.0,
        client=fake_client,
    )
    with pytest.raises(LLMResponseValidationError):
        await provider.generate_structured(_sample_request(), LLMClassificationPayload)
    # Schema/safety validation errors do not trigger transient retry storms.
    assert len(fake_client.models.calls) == 1


async def test_uses_pruned_response_json_schema_preserving_title_and_description_fields() -> None:
    from app.planning.schemas import LLMResearchPlanPayload

    valid_plan_json = (
        '{"objective":"Compare vector DBs","summary":"Short plan",'
        '"tasks":[{"task_id":"task_1","title":"Search docs","description":"Query Tavily",'
        '"task_type":"WEB_SEARCH","assigned_tool":"web_search","dependencies":[],'
        '"input_parameters":[{"key":"queries","value":"vector db"}],'
        '"expected_output":"Sources"}],'
        '"execution_strategy":"DAG_PARALLEL","estimated_complexity":"LOW"}'
    )
    fake_client = FakeGenAIClient(lambda _attempt, _kwargs: _valid_raw_response(valid_plan_json))
    provider = GeminiLLMProvider(
        api_key="test-key",
        model="gemini-3.5-flash-lite",
        retry_backoff_seconds=0.0,
        client=fake_client,
    )

    res = await provider.generate_structured(_sample_request(), LLMResearchPlanPayload)
    assert res.parsed.tasks[0].title == "Search docs"

    cfg = fake_client.models.calls[0]["config"]
    assert cfg.response_schema is None
    assert cfg.response_json_schema is not None
    task_props = cfg.response_json_schema["$defs"]["LLMResearchTaskPayload"]["properties"]
    assert "title" in task_props
    assert "description" in task_props
    assert "minLength" not in task_props["title"]
    assert "maxLength" not in task_props["title"]


async def test_model_not_found_maps_to_non_retryable_model_error() -> None:
    def not_found_handler(_attempt: int, _kwargs: dict):
        raise genai_errors.APIError(404, {"error": {"message": "Model not found"}})

    fake_client = FakeGenAIClient(not_found_handler)
    provider = GeminiLLMProvider(
        api_key="test-key",
        model="deprecated-model",
        max_retries=2,
        retry_backoff_seconds=0.0,
        client=fake_client,
    )
    with pytest.raises(LLMProviderError) as exc_info:
        await provider.generate_structured(_sample_request(), LLMClassificationPayload)
    assert exc_info.value.code == "LLM_MODEL_NOT_FOUND"
    assert exc_info.value.retryable is False
    assert len(fake_client.models.calls) == 1
