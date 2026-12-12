"""OpenAI calls with strict structured outputs, a persistent cache and a fallback model.

The key is read only from the ``OPENAI_API_KEY`` environment variable. The cache keeps
replies across resets, so the same message gives the same understanding (reproducible)
and repeated test runs cost nothing.
"""

import hashlib
import json
import logging
import sqlite3
import threading
import time
from typing import TypeVar

import openai
import pydantic
from openai.lib import _pydantic as openai_pydantic

from app import config

LOGGER = logging.getLogger(__name__)
ModelT = TypeVar("ModelT", bound=pydantic.BaseModel)


class LlmError(RuntimeError):
    """The model could not give a valid answer."""


def _strip(node: object) -> object:
    """Remove keys that strict structured outputs do not accept."""
    if isinstance(node, dict):
        return {key: _strip(value) for key, value in node.items() if key not in ("default", "title")}
    if isinstance(node, list):
        return [_strip(value) for value in node]
    return node


def strict_schema(model: type[pydantic.BaseModel]) -> dict:
    """Return the strict JSON schema of a Pydantic model."""
    return _strip(openai_pydantic.to_strict_json_schema(model))


class Llm:
    """A small client: one structured call, cached by prompt version and input."""

    def __init__(self, settings: config.Settings):
        self.settings = settings
        self._lock = threading.Lock()
        self._cache = sqlite3.connect(settings.cache_path, check_same_thread=False)
        self._cache.execute("CREATE TABLE IF NOT EXISTS llm_cache (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self._cache.commit()
        self._client = openai.OpenAI(timeout=settings.llm_timeout, max_retries=1) if settings.api_key else None

    def structured(self, name: str, instructions: str, user_input: str, output: type[ModelT]) -> ModelT:
        """Ask the model and parse its answer into ``output``."""
        schema = strict_schema(output)
        key = hashlib.sha256(
            json.dumps([name, self.settings.model, instructions, user_input, schema], sort_keys=True).encode()
        ).hexdigest()
        with self._lock:
            row = self._cache.execute("SELECT value FROM llm_cache WHERE key = ?", (key,)).fetchone()
        if row is not None:
            return output.model_validate_json(row[0])
        if self._client is None:
            raise LlmError("OPENAI_API_KEY is not set.")
        last_error: Exception | None = None
        for model in (self.settings.model, self.settings.fallback_model):
            for _ in range(2):
                try:
                    started = time.perf_counter()
                    response = self._client.responses.create(
                        model=model,
                        reasoning={"effort": self.settings.reasoning_effort},
                        instructions=instructions,
                        input=user_input,
                        text={"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}},
                    )
                    parsed = output.model_validate_json(response.output_text)
                    usage = response.usage
                    LOGGER.info(
                        "LLM %s with %s took %.1f s, tokens in %s out %s",
                        name,
                        model,
                        time.perf_counter() - started,
                        usage.input_tokens if usage else "?",
                        usage.output_tokens if usage else "?",
                    )
                    with self._lock:
                        self._cache.execute(
                            "INSERT OR REPLACE INTO llm_cache (key, value) VALUES (?, ?)",
                            (key, parsed.model_dump_json()),
                        )
                        self._cache.commit()
                    return parsed
                except (openai.OpenAIError, pydantic.ValidationError) as error:
                    LOGGER.warning("LLM %s with %s failed: %s", name, model, error)
                    last_error = error
        raise LlmError(f"The language model did not answer: {last_error}")
