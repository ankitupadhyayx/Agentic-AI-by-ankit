"""Abstract LLM provider protocol decoupling business logic from specific vendors."""

from abc import ABC, abstractmethod
from typing import TypeVar

from pydantic import BaseModel

from app.llm.schemas import LLMResponse, StructuredGenerationRequest

SchemaT = TypeVar("SchemaT", bound=BaseModel)


class LLMProvider(ABC):
    """Provider-agnostic interface for structured JSON generation."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Return canonical provider identifier (e.g. 'gemini')."""

    @property
    @abstractmethod
    def model_name(self) -> str | None:
        """Return configured model identifier without exposing credentials."""

    @abstractmethod
    async def generate_structured(
        self,
        request: StructuredGenerationRequest,
        response_schema: type[SchemaT],
    ) -> LLMResponse[SchemaT]:
        """Generate and validate a response matching response_schema."""

    async def close(self) -> None:
        """Release underlying HTTP/SDK client resources cleanly on shutdown."""
        return None
