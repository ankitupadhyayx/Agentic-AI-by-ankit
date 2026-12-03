"""Connection-pinned HTTPX/HTTPCore transport preventing DNS rebinding TOCTOU."""

import ssl
from typing import Iterable

import certifi
import httpcore
from httpcore._backends.anyio import AnyIOBackend
from httpcore._backends.base import SOCKET_OPTION, AsyncNetworkBackend, AsyncNetworkStream
import httpx

from app.extraction.exceptions import UnsafeURLError
from app.extraction.url_validator import SSRFURLValidator


class PinnedAsyncNetworkBackend(AsyncNetworkBackend):
    """Custom httpcore network backend connecting directly to a pre-validated IP literal.

    Because anyio.connect_tcp receives the validated IP literal rather than the
    hostname, the OS socket layer performs no second DNS lookup between validation
    and TCP connect, while httpcore preserves the original Host header and TLS
    SNI/certificate hostname verification.
    """

    def __init__(
        self,
        *,
        expected_host: str,
        pinned_ip: str,
        url_validator: SSRFURLValidator,
        inner_backend: AsyncNetworkBackend | None = None,
    ) -> None:
        self._expected_host = expected_host.lower()
        self._pinned_ip = pinned_ip
        self._url_validator = url_validator
        self._inner = inner_backend or AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[SOCKET_OPTION] | None = None,
    ) -> AsyncNetworkStream:
        if host.lower() != self._expected_host:
            raise httpcore.ConnectError(
                f"Host mismatch during pinned TCP connect: expected '{self._expected_host}', got '{host}'."
            )
        try:
            self._url_validator.validate_ip_address(self._pinned_ip)
        except UnsafeURLError as exc:
            raise httpcore.ConnectError(exc.message) from exc

        return await self._inner.connect_tcp(
            host=self._pinned_ip,
            port=port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[SOCKET_OPTION] | None = None,
    ) -> AsyncNetworkStream:
        raise httpcore.ConnectError("Unix domain socket connections are prohibited.")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class PinnedAsyncHTTPTransport(httpx.AsyncHTTPTransport):
    """Single-hop HTTPX AsyncHTTPTransport pinned to one validated IP without keepalive reuse."""

    def __init__(
        self,
        *,
        expected_host: str,
        pinned_ip: str,
        url_validator: SSRFURLValidator,
    ) -> None:
        ssl_context = ssl.create_default_context(cafile=certifi.where())
        super().__init__(verify=ssl_context, http1=True, http2=False, trust_env=False)
        # Replace the pool with a zero-keepalive pool backed by PinnedAsyncNetworkBackend
        # so pooled sockets cannot outlive DNS records or reconnect via a second DNS lookup.
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl_context,
            max_connections=5,
            max_keepalive_connections=0,
            keepalive_expiry=0.0,
            http1=True,
            http2=False,
            retries=0,
            network_backend=PinnedAsyncNetworkBackend(
                expected_host=expected_host,
                pinned_ip=pinned_ip,
                url_validator=url_validator,
            ),
        )
