"""Safe asynchronous DNS resolver validating every returned IP address."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import ipaddress
import socket
from typing import Any

from app.extraction.exceptions import DNSResolutionError, UnsafeURLError
from app.extraction.url_validator import SSRFURLValidator

LookupFn = Callable[[str, int], Awaitable[list[str]]]


@dataclass(frozen=True, slots=True)
class ResolvedTarget:
    """DNS resolution outcome with all validated IP literals and chosen pinned IP."""

    hostname: str
    port: int
    pinned_ip: str
    all_ips: tuple[str, ...]


class SafeDNSResolver:
    """Resolves hostnames once and rejects the host if any address violates SSRF rules."""

    def __init__(
        self,
        *,
        url_validator: SSRFURLValidator,
        lookup_fn: LookupFn | None = None,
    ) -> None:
        self._url_validator = url_validator
        self._lookup_fn = lookup_fn

    async def resolve_and_validate(
        self,
        hostname: str,
        port: int,
        *,
        url: str = "",
    ) -> ResolvedTarget:
        """Resolve all A/AAAA records and fail closed if any address is unsafe."""
        # Fast-path IP literals directly without triggering DNS queries.
        try:
            literal = ipaddress.ip_address(hostname)
        except ValueError:
            literal = None

        if literal is not None:
            self._url_validator.validate_ip_address(str(literal), url=url)
            return ResolvedTarget(
                hostname=hostname,
                port=port,
                pinned_ip=str(literal),
                all_ips=(str(literal),),
            )

        raw_ips = await self._perform_lookup(hostname, port, url=url)
        if not raw_ips:
            raise DNSResolutionError(
                f"DNS lookup returned no addresses for '{hostname}'.",
                url=url,
            )

        validated_ips: list[str] = []
        seen: set[str] = set()
        for ip_str in raw_ips:
            ip_obj = self._url_validator.validate_ip_address(ip_str, url=url)
            norm = str(ip_obj)
            if norm not in seen:
                seen.add(norm)
                validated_ips.append(norm)

        # Prefer IPv4 first when available for broader host connectivity while pinning the exact IP.
        validated_ips.sort(key=lambda addr: 0 if "." in addr else 1)
        return ResolvedTarget(
            hostname=hostname,
            port=port,
            pinned_ip=validated_ips[0],
            all_ips=tuple(validated_ips),
        )

    async def _perform_lookup(self, hostname: str, port: int, *, url: str) -> list[str]:
        if self._lookup_fn is not None:
            try:
                return await self._lookup_fn(hostname, port)
            except (OSError, socket.gaierror) as exc:
                raise DNSResolutionError(
                    f"DNS resolution failed for '{hostname}'.",
                    url=url,
                ) from exc

        loop = asyncio.get_running_loop()
        try:
            infos: list[Any] = await loop.getaddrinfo(
                hostname,
                port,
                family=socket.AF_UNSPEC,
                type=socket.SOCK_STREAM,
            )
        except OSError as exc:
            raise DNSResolutionError(
                f"DNS resolution failed for '{hostname}'.",
                url=url,
            ) from exc

        ips: list[str] = []
        for _family, _type, _proto, _canonname, sockaddr in infos:
            if sockaddr and isinstance(sockaddr[0], str):
                ips.append(sockaddr[0])
        return ips
