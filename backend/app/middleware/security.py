"""Pure ASGI security middlewares: body size caps, JSON content-type, and security headers."""

import json
from typing import Any, Callable, MutableMapping

from app.classification.schemas import IntentCategory

ASGIApp = Callable[..., Any]
Scope = MutableMapping[str, Any]
Receive = Callable[..., Any]
Send = Callable[..., Any]


def _extract_request_id(scope: Scope) -> str:
    state = scope.get("state")
    if isinstance(state, dict) and state.get("request_id"):
        return str(state["request_id"])
    return "unknown"


async def _send_json_error(
    send: Send,
    *,
    scope: Scope,
    status_code: int,
    code: str,
    message: str,
    request_id: str,
) -> None:
    error_obj = {
        "code": code,
        "message": message,
        "details": {},
    }
    path = str(scope.get("path", ""))
    if "/gateway/" in path:
        payload = {
            "success": False,
            "request_id": request_id,
            "intent": IntentCategory.INVALID_INPUT.value,
            "normalized_message": None,
            "requires_clarification": False,
            "response_message": message,
            "research_allowed": False,
            "error": error_obj,
        }
    else:
        payload = {
            "success": False,
            "request_id": request_id,
            "error": error_obj,
        }
    body = json.dumps(payload).encode("utf-8")
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
        (b"x-request-id", request_id.encode("latin-1", errors="ignore")),
    ]
    await send({"type": "http.response.start", "status": status_code, "headers": headers})
    await send({"type": "http.response.body", "body": body, "more_body": False})


def _get_header(scope: Scope, name_lower: bytes) -> str | None:
    for header_name, header_val in scope.get("headers", []):
        if header_name.lower() == name_lower:
            return header_val.decode("latin-1", errors="ignore")
    return None


class MaxBodySizeMiddleware:
    """Enforce hard byte limits on incoming request bodies before JSON parsing (HTTP 413)."""

    def __init__(self, app: ASGIApp, *, max_body_bytes: int = 1_048_576) -> None:
        self.app = app
        self.max_body_bytes = max(1024, max_body_bytes)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        if method not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return

        request_id = _extract_request_id(scope)
        content_length_raw = _get_header(scope, b"content-length")
        if content_length_raw is not None:
            try:
                content_length = int(content_length_raw.strip())
            except ValueError:
                await _send_json_error(
                    send,
                    scope=scope,
                    status_code=400,
                    code="INVALID_CONTENT_LENGTH",
                    message="Malformed Content-Length header.",
                    request_id=request_id,
                )
                return
            if content_length > self.max_body_bytes:
                await _send_json_error(
                    send,
                    scope=scope,
                    status_code=413,
                    code="PAYLOAD_TOO_LARGE",
                    message=f"Request body exceeds maximum allowed size of {self.max_body_bytes} bytes.",
                    request_id=request_id,
                )
                return

        chunks: list[bytes] = []
        total_bytes = 0
        more_body = True
        while more_body:
            message = await receive()
            msg_type = message.get("type")
            if msg_type == "http.disconnect":
                return
            if msg_type != "http.request":
                continue
            chunk = message.get("body", b"") or b""
            total_bytes += len(chunk)
            if total_bytes > self.max_body_bytes:
                await _send_json_error(
                    send,
                    scope=scope,
                    status_code=413,
                    code="PAYLOAD_TOO_LARGE",
                    message=f"Request body exceeds maximum allowed size of {self.max_body_bytes} bytes.",
                    request_id=request_id,
                )
                return
            chunks.append(chunk)
            more_body = bool(message.get("more_body", False))

        buffered_body = b"".join(chunks)
        sent_once = False

        async def _replay_receive() -> dict[str, Any]:
            nonlocal sent_once
            if not sent_once:
                sent_once = True
                return {"type": "http.request", "body": buffered_body, "more_body": False}
            return {"type": "http.disconnect"}

        state = scope.setdefault("state", {})
        if isinstance(state, dict):
            state["raw_body_bytes"] = len(buffered_body)

        await self.app(scope, _replay_receive, send)


class JsonContentTypeMiddleware:
    """Require application/json Content-Type when POST/PUT/PATCH requests carry a body."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", "GET")).upper()
        if method not in {"POST", "PUT", "PATCH"}:
            await self.app(scope, receive, send)
            return

        content_type_raw = _get_header(scope, b"content-type")
        if content_type_raw is not None:
            media_type = content_type_raw.split(";", 1)[0].strip().lower()
            if media_type == "application/json" or media_type.endswith("+json"):
                await self.app(scope, receive, send)
                return
            await _send_json_error(
                send,
                scope=scope,
                status_code=415,
                code="UNSUPPORTED_MEDIA_TYPE",
                message="Content-Type must be application/json.",
                request_id=_extract_request_id(scope),
            )
            return

        # Missing Content-Type: allow genuinely empty POST payloads (e.g. /cancel, /report).
        state = scope.get("state")
        if isinstance(state, dict) and "raw_body_bytes" in state:
            if int(state["raw_body_bytes"]) == 0:
                await self.app(scope, receive, send)
                return
            await _send_json_error(
                send,
                scope=scope,
                status_code=415,
                code="UNSUPPORTED_MEDIA_TYPE",
                message="Content-Type: application/json header is required for non-empty request bodies.",
                request_id=_extract_request_id(scope),
            )
            return

        content_length_raw = _get_header(scope, b"content-length")
        transfer_encoding = (_get_header(scope, b"transfer-encoding") or "").lower()
        if content_length_raw is not None and "chunked" not in transfer_encoding:
            try:
                if int(content_length_raw.strip()) == 0:
                    await self.app(scope, receive, send)
                    return
            except ValueError:
                pass
            await _send_json_error(
                send,
                scope=scope,
                status_code=415,
                code="UNSUPPORTED_MEDIA_TYPE",
                message="Content-Type: application/json header is required for non-empty request bodies.",
                request_id=_extract_request_id(scope),
            )
            return

        message = await receive()
        first_chunk = message.get("body", b"") or b""
        more_body = bool(message.get("more_body", False))
        if first_chunk or more_body:
            await _send_json_error(
                send,
                scope=scope,
                status_code=415,
                code="UNSUPPORTED_MEDIA_TYPE",
                message="Content-Type: application/json header is required for non-empty request bodies.",
                request_id=_extract_request_id(scope),
            )
            return

        replayed = False

        async def _empty_replay() -> dict[str, Any]:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": b"", "more_body": False}
            return {"type": "http.disconnect"}

        await self.app(scope, _empty_replay, send)


class SecurityHeadersMiddleware:
    """Attach baseline OWASP HTTP hardening headers to every response."""

    def __init__(self, app: ASGIApp, *, is_production: bool = False) -> None:
        self.app = app
        self.is_production = is_production

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", ""))
        is_docs_path = path.startswith("/docs") or path.startswith("/redoc")

        async def _send_wrapper(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                raw_headers: list[tuple[bytes, bytes]] = list(message.get("headers", []))
                existing_names = {name.lower() for name, _ in raw_headers}

                def _add_if_missing(name: bytes, value: bytes) -> None:
                    if name.lower() not in existing_names:
                        raw_headers.append((name, value))
                        existing_names.add(name.lower())

                _add_if_missing(b"x-content-type-options", b"nosniff")
                _add_if_missing(b"x-frame-options", b"DENY")
                _add_if_missing(b"referrer-policy", b"no-referrer")
                _add_if_missing(b"x-xss-protection", b"0")
                _add_if_missing(
                    b"permissions-policy",
                    b"geolocation=(), microphone=(), camera=()",
                )
                if not is_docs_path:
                    _add_if_missing(b"cache-control", b"no-store")
                    _add_if_missing(
                        b"content-security-policy",
                        b"default-src 'none'; frame-ancestors 'none'",
                    )
                if self.is_production:
                    _add_if_missing(
                        b"strict-transport-security",
                        b"max-age=31536000; includeSubDomains",
                    )

                message["headers"] = raw_headers
            await send(message)

        await self.app(scope, receive, _send_wrapper)
