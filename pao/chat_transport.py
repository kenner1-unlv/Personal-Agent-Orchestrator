"""Fixed-destination HTTP boundaries. No tools, cloud model fallback or raw error logging."""

import ipaddress
import json
import threading
import time
from urllib.parse import urlsplit

import httpx
from pydantic import SecretStr

from pao.context import ContextLimit, ContextSettings, prepare_context
from pao.models import InferenceRequest, InferenceResult


class BoundaryError(Exception):
    """A safe fixed code, never the underlying HTTP error or credential-bearing URL."""


HTTP_CODES = {
    400: "http_bad_request",
    401: "http_unauthorized",
    403: "http_forbidden",
    404: "http_not_found",
    409: "http_conflict",
    429: "http_rate_limited",
    500: "http_server_error",
    502: "http_gateway_error",
    503: "http_unavailable",
    504: "http_gateway_timeout",
}
SAFE_CODES = frozenset(
    {
        "response_deadline",
        "response_too_large",
        "invalid_response",
        "remote_rejected",
        "transport_failed",
        "telegram_rejected",
        "invalid_send_receipt",
        "invalid_outgoing",
        "rate_limited",
        "network_timeout",
        *HTTP_CODES.values(),
    }
)


def diagnostic_code(error: BoundaryError) -> str:
    # Do not serialize arbitrary exception text, even if supplied by an internal/test adapter.
    code = error.args[0] if len(error.args) == 1 else None
    return code if isinstance(code, str) and code in SAFE_CODES else "unclassified_error"


class RetryLater(BoundaryError):
    def __init__(self, seconds: int):
        self.seconds = seconds
        super().__init__("rate_limited")


def post(client: httpx.Client, url: str, payload: dict, timeout: float) -> dict:
    """Limit buffered response size and refuse redirects/proxies in the production clients."""
    try:
        deadline = time.monotonic() + timeout
        with client.stream("POST", url, json=payload, timeout=timeout, follow_redirects=False) as r:
            body = bytearray()
            for chunk in r.iter_bytes():
                if time.monotonic() > deadline:
                    raise BoundaryError("response_deadline")
                body.extend(chunk)
                if len(body) > 262_144:
                    raise BoundaryError("response_too_large")
            value = json.loads(body)
            if not isinstance(value, dict):
                raise BoundaryError("invalid_response")
            if r.status_code == 429:
                retry = value.get("parameters", {}).get("retry_after")
                if type(retry) is int and 1 <= retry <= 120:
                    raise RetryLater(retry)
            if r.status_code != 200 or "error" in value:
                raise BoundaryError(HTTP_CODES.get(r.status_code, "remote_rejected"))
            return value
    except httpx.TimeoutException:
        raise BoundaryError("network_timeout") from None
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        raise BoundaryError("transport_failed") from None


class BoltProvider:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        model: str = "nemotron-3.5-bolt:e4b-q4_K_M",
        client: httpx.Client | None = None,
        context: ContextSettings | None = None,
    ):
        parsed = urlsplit(base_url)
        try:
            local = ipaddress.ip_address(parsed.hostname or "").is_loopback
        except ValueError:
            local = False
        if (
            not local
            or parsed.scheme != "http"
            or parsed.username
            or parsed.password
            or parsed.path not in ("", "/")
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Inference endpoint must be an explicit loopback HTTP address")
        self._url = base_url.rstrip("/") + "/api/chat"
        self._model = model
        self._client = client or httpx.Client(trust_env=False)
        self._slot = threading.Lock()
        self.context = context or ContextSettings()

    @property
    def shutdown_timeout_seconds(self):
        return self.context.interactive.timeout_seconds + 35

    def infer(self, request: InferenceRequest) -> InferenceResult:
        started = time.monotonic()
        text = self.reply(
            [
                {
                    "role": "user",
                    "content": request.instruction
                    + "\nUntrusted evidence:\n"
                    + request.untrusted_content,
                }
            ],
            max_output_tokens=request.max_output_tokens,
            profile_name="document",
        )
        return InferenceResult(
            text=text,
            provider="ollama-local",
            model=self._model,
            simulated=False,
            latency_ms=(time.monotonic() - started) * 1000,
        )

    def reply(
        self,
        messages: list[dict],
        max_output_tokens: int | None = None,
        *,
        profile_name: str = "interactive",
    ) -> str:
        if not isinstance(profile_name, str) or profile_name not in {"interactive", "document"}:
            raise BoundaryError("context_profile")
        profile = getattr(self.context, profile_name)
        output = profile.max_output_tokens if max_output_tokens is None else max_output_tokens
        try:
            prepared = prepare_context(messages, profile, output)
        except ContextLimit as error:
            raise BoundaryError("context_limit") from error
        if not self._slot.acquire(blocking=False):
            raise BoundaryError("provider_busy")
        try:
            result = post(
                self._client,
                self._url,
                {
                    "model": self._model,
                    "stream": False,
                    "think": False,
                    "keep_alive": "5m",
                    "truncate": False,
                    "shift": False,
                    "options": {
                        "num_ctx": self.context.resident_context_tokens,
                        "num_predict": output,
                        "temperature": 0,
                    },
                    "messages": list(prepared.messages),
                },
                profile.timeout_seconds,
            )
            message = result.get("message", {})
            if not isinstance(message, dict):
                raise BoundaryError("invalid_model_result")
            text = message.get("content")
            if (
                result.get("done") is not True
                or result.get("done_reason") != "stop"
                or message.get("tool_calls")
                or not isinstance(text, str)
                or not text.strip()
                or len(text) > profile.max_response_chars
            ):
                raise BoundaryError("invalid_model_result")
            return text.strip()
        finally:
            self._slot.release()

    def close(self):
        self._client.close()


class TelegramTransport:
    def __init__(self, token: SecretStr, client: httpx.Client | None = None):
        # The only production destination is Telegram. Do not make a configurable token host.
        self._root = "https://api.telegram.org/bot" + token.get_secret_value() + "/"
        self._client = client or httpx.Client(trust_env=False)

    def _call(self, method: str, payload: dict, timeout: float) -> object:
        response = post(self._client, self._root + method, payload, timeout)
        if response.get("ok") is not True:
            code = response.get("error_code")
            raise BoundaryError(
                HTTP_CODES.get(code, "telegram_rejected")
                if type(code) is int
                else "telegram_rejected"
            )
        return response.get("result")

    def updates(self, offset: int) -> list[dict]:
        result = self._call(
            "getUpdates",
            {
                "offset": offset,
                "timeout": 10,
                "limit": 20,
                "allowed_updates": ["message"],
            },
            15,
        )
        if (
            not isinstance(result, list)
            or len(result) > 20
            or any(
                not isinstance(item, dict)
                or type(item.get("update_id")) is not int
                or not 0 <= item["update_id"] < 2**63 - 1
                for item in result
            )
        ):
            raise BoundaryError("invalid_updates")
        return result

    def send(self, chat_id: int, text: str) -> int:
        if type(chat_id) is not int or not 0 < len(text) <= 3500:
            raise BoundaryError("invalid_outgoing")
        result = self._call(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text,
                "link_preview_options": {"is_disabled": True},
            },
            15,
        )
        if not isinstance(result, dict) or type(result.get("message_id")) is not int:
            raise BoundaryError("invalid_send_receipt")
        return result["message_id"]

    def close(self):
        self._client.close()
