"""Pinned local EmbeddingGemma boundary. No model download, retries or fallback."""

import asyncio
import hashlib
import json
import math
import threading
import time
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

from pao.hybrid_math import normalize_vector


class EmbeddingError(ValueError):
    """Fixed safe errors only; no input, response, vector or underlying HTTP error."""


class EmbeddingSpec(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")

    model: Literal["embeddinggemma:300m"] = "embeddinggemma:300m"
    digest: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    dimensions: Literal[768] = 768
    prompt_version: Literal["embeddinggemma-retrieval-v1"] = "embeddinggemma-retrieval-v1"
    normalization_version: Literal["l2-v1"] = "l2-v1"
    window_version: Literal["utf8-1024-v1"] = "utf8-1024-v1"
    max_input_bytes: Annotated[int, Field(ge=256, le=8192)] = 8192
    max_input_chars: Annotated[int, Field(ge=1, le=8192)] = 8192
    query_max_bytes: Annotated[int, Field(ge=1, le=1024)] = 1024
    batch_size: Annotated[int, Field(ge=1, le=16)] = 16
    timeout_seconds: Annotated[int, Field(ge=1, le=60)] = 60
    keepalive_seconds: Annotated[int, Field(ge=0, le=300)] = 60

    @field_validator("dimensions", mode="before")
    @classmethod
    def exact_dimension_type(cls, value):
        if type(value) is not int:
            raise ValueError("embedding_dimensions_invalid")
        return value

    @property
    def fingerprint(self):
        semantic = self.model_dump(
            include={
                "model",
                "digest",
                "dimensions",
                "prompt_version",
                "normalization_version",
                "window_version",
            }
        )
        serialized = json.dumps(semantic, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(serialized.encode()).hexdigest()


def _unique_pairs(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("embedding_duplicate_json")
        value[key] = item
    return value


class OllamaEmbeddingProvider:
    """One bounded local batch at a time; validate pinned digest before and after."""

    def __init__(self, spec: EmbeddingSpec, *, client_factory=None):
        try:
            self.spec = EmbeddingSpec.model_validate_json(spec.model_dump_json())
        except (ValueError, AttributeError, TypeError):
            raise EmbeddingError("embedding_spec_invalid") from None
        # Never reuse a connection pool across asyncio.run event loops. The
        # injectable factory is trusted test plumbing, not runtime endpoint policy.
        self._client_factory = client_factory
        self._slot = threading.Lock()
        self._closed = False

    def close(self):
        # Each operation closes its own client before releasing the single slot.
        self._closed = True

    async def _request(self, client, method, path, deadline, payload=None):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise EmbeddingError("embedding_deadline")
        try:
            async with client.stream(
                method,
                "http://127.0.0.1:11434" + path,
                json=payload,
                timeout=remaining,
                follow_redirects=False,
            ) as response:
                if response.status_code != 200:
                    raise EmbeddingError("embedding_transport_rejected")
                body = bytearray()
                async for chunk in response.aiter_bytes(chunk_size=65536):
                    if time.monotonic() > deadline:
                        raise EmbeddingError("embedding_deadline")
                    body.extend(chunk)
                    if len(body) > 1024 * 1024:
                        raise EmbeddingError("embedding_response_too_large")
                value = json.loads(body, object_pairs_hook=_unique_pairs)
                if not isinstance(value, dict) or "error" in value:
                    raise EmbeddingError("embedding_response_invalid")
                if time.monotonic() > deadline:
                    raise EmbeddingError("embedding_deadline")
                return value
        except httpx.TimeoutException:
            raise EmbeddingError("embedding_deadline") from None
        except (httpx.HTTPError, ValueError, TypeError, AttributeError, RecursionError) as error:
            if isinstance(error, EmbeddingError):
                raise
            raise EmbeddingError("embedding_transport_failed") from None

    async def _assert_digest(self, client, deadline):
        value = await self._request(client, "GET", "/api/tags", deadline)
        models = value.get("models")
        if not isinstance(models, list) or len(models) > 256:
            raise EmbeddingError("embedding_model_unverified")
        matches = [
            item
            for item in models
            if isinstance(item, dict) and item.get("name") == self.spec.model
        ]
        if len(matches) != 1:
            raise EmbeddingError("embedding_model_unverified")
        digest = matches[0].get("digest")
        if digest not in (self.spec.digest, "sha256:" + self.spec.digest):
            raise EmbeddingError("embedding_model_changed")

    def _embed(self, inputs, *, deadline=None):
        if not self._slot.acquire(blocking=False):
            raise EmbeddingError("embedding_busy")
        try:
            if self._closed:
                raise EmbeddingError("embedding_closed")
            maximum = time.monotonic() + self.spec.timeout_seconds
            if deadline is not None:
                try:
                    if type(deadline) not in (float, int) or not math.isfinite(deadline):
                        raise ValueError("deadline")
                    maximum = min(maximum, deadline)
                except (ValueError, TypeError, OverflowError):
                    raise EmbeddingError("embedding_deadline") from None
            if maximum <= time.monotonic():
                raise EmbeddingError("embedding_deadline")
            # This public API runs in the synchronous chat/build worker. Refuse
            # nested loops rather than spawning detached threads or leaking a coroutine.
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                pass
            else:
                raise EmbeddingError("embedding_async_context")
            return asyncio.run(self._embed_async(inputs, maximum))
        finally:
            self._slot.release()

    async def _embed_async(self, inputs, deadline):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise EmbeddingError("embedding_deadline")
        try:
            # Per-read HTTP timeouts cannot bound trickled headers/body data.
            # Cancellation here interrupts the *await itself*, including buffered
            # small chunks, and unwinds response/client contexts before returning.
            async with asyncio.timeout(remaining):
                client = (
                    self._client_factory()
                    if self._client_factory is not None
                    else httpx.AsyncClient(trust_env=False)
                )
                async with client:
                    return await self._run_requests(client, inputs, deadline)
        except TimeoutError:
            raise EmbeddingError("embedding_deadline") from None
        except (httpx.HTTPError, OSError, ValueError, TypeError, RuntimeError) as error:
            if isinstance(error, EmbeddingError):
                raise
            raise EmbeddingError("embedding_transport_failed") from None

    async def _run_requests(self, client, inputs, deadline):
        await self._assert_digest(client, deadline)
        value = await self._request(
            client,
            "POST",
            "/api/embed",
            deadline,
            {
                "model": self.spec.model,
                "input": inputs,
                "truncate": False,
                "dimensions": self.spec.dimensions,
                "keep_alive": f"{self.spec.keepalive_seconds}s",
            },
        )
        vectors = value.get("embeddings")
        if "model" in value and value["model"] != self.spec.model:
            raise EmbeddingError("embedding_model_changed")
        if not isinstance(vectors, list) or len(vectors) != len(inputs):
            raise EmbeddingError("embedding_vectors_invalid")
        try:
            result = tuple(normalize_vector(vector, self.spec.dimensions) for vector in vectors)
            if any(not all(math.isfinite(x) for x in vector) for vector in result):
                raise ValueError("finite")
        except (ValueError, TypeError, OverflowError):
            raise EmbeddingError("embedding_vectors_invalid") from None
        await self._assert_digest(client, deadline)
        return result

    def _text(self, value, *, query=False):
        if (
            not isinstance(value, str)
            or not value
            or (query and not value.strip())
            or "\x00" in value
        ):
            raise EmbeddingError("embedding_input_invalid")
        try:
            bound = self.spec.query_max_bytes if query else self.spec.max_input_bytes
            if len(value) > self.spec.max_input_chars or len(value.encode("utf-8")) > bound:
                raise ValueError("size")
            formatted = (
                "task: search result | query: " if query else "title: none | text: "
            ) + value
            if len(formatted.encode("utf-8")) > self.spec.max_input_bytes:
                raise ValueError("formatted_size")
            return formatted
        except (UnicodeError, ValueError):
            raise EmbeddingError("embedding_input_invalid") from None

    def embed_documents(self, texts, *, deadline=None):
        if not isinstance(texts, (list, tuple)) or not 1 <= len(texts) <= self.spec.batch_size:
            raise EmbeddingError("embedding_batch_invalid")
        return self._embed([self._text(text) for text in texts], deadline=deadline)

    def embed_query(self, question, *, deadline=None):
        return self._embed([self._text(question, query=True)], deadline=deadline)[0]
