"""Strict SSRF URL and IP address validator using Python's ipaddress module."""

import ipaddress
import re
from urllib.parse import urlsplit

from app.extraction.exceptions import UnsafeURLError
from app.extraction.schemas import ValidatedURL

_ALLOWED_SCHEMES = frozenset({"http", "https"})
_DEFAULT_PORTS = {"http": 80, "https": 443}
_PROHIBITED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata.google.internal",
        "metadata.goog",
        "169.254.169.254",
    }
)
_PROHIBITED_SUFFIXES = (".localhost", ".local", ".internal", ".arpa")
_WHITESPACE_OR_CTRL_RE = re.compile(r"[\s\x00-\x1f\x7f]")
# Catch integer/octal/hex IP representation tricks (e.g. 2130706433, 0x7f000001, 0177.0.0.1).
_NUMERIC_ONLY_HOST_RE = re.compile(r"^(?:0x[0-9a-f]+|\d+)$", re.IGNORECASE)
_OCTAL_OR_HEX_DOTTED_RE = re.compile(r"^(?:0x[0-9a-f]+|0[0-7]+|\d+)(?:\.(?:0x[0-9a-f]+|0[0-7]+|\d+)){1,3}$", re.IGNORECASE)

_EXPLICIT_BLOCKED_V4 = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("240.0.0.0/4"),
)

_EXPLICIT_BLOCKED_V6 = (
    ipaddress.ip_network("::/128"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("fec0::/10"),
    ipaddress.ip_network("ff00::/8"),
    ipaddress.ip_network("100::/64"),
    ipaddress.ip_network("2001:db8::/32"),
)


class SSRFURLValidator:
    """Validates URL syntax, schemes, ports, hostnames, and IP globality."""

    def __init__(
        self,
        *,
        allowed_ports: frozenset[int] | None = None,
        max_url_length: int = 2048,
        allow_private_for_testing: bool = False,
    ) -> None:
        self._allowed_ports = allowed_ports or frozenset({80, 443})
        self._max_url_length = max_url_length
        # Must remain False in all production paths; reserved strictly for local HTTP test servers.
        self._allow_private_for_testing = allow_private_for_testing

    def validate_url(self, raw_url: str) -> ValidatedURL:
        """Validate URL scheme, credentials, host, and port; raise UnsafeURLError on failure."""
        if not isinstance(raw_url, str):
            raise UnsafeURLError("URL must be a string.")

        candidate = raw_url.strip()
        if not candidate or len(candidate) > self._max_url_length:
            raise UnsafeURLError("URL is empty or exceeds maximum length.", url=candidate[:200])

        if _WHITESPACE_OR_CTRL_RE.search(candidate):
            raise UnsafeURLError("URL contains disallowed whitespace or control characters.", url=candidate[:200])

        try:
            parts = urlsplit(candidate)
        except ValueError as exc:
            raise UnsafeURLError("Malformed URL syntax.", url=candidate[:200]) from exc

        scheme = parts.scheme.lower()
        if scheme not in _ALLOWED_SCHEMES:
            raise UnsafeURLError(
                f"URL scheme '{parts.scheme}' is prohibited; only HTTP and HTTPS are allowed.",
                url=candidate[:200],
            )

        if parts.username is not None or parts.password is not None:
            raise UnsafeURLError("Embedded URL credentials are prohibited.", url=candidate[:200])

        raw_hostname = parts.hostname
        if not raw_hostname:
            raise UnsafeURLError("URL must specify a valid hostname.", url=candidate[:200])

        hostname = raw_hostname.rstrip(".").lower()
        if not hostname or "%" in hostname:
            raise UnsafeURLError("Hostname is invalid or contains zone identifiers.", url=candidate[:200])

        try:
            port = parts.port
        except ValueError as exc:
            raise UnsafeURLError("Invalid port in URL.", url=candidate[:200]) from exc

        effective_port = port if port is not None else _DEFAULT_PORTS[scheme]
        if effective_port not in self._allowed_ports:
            raise UnsafeURLError(
                f"Port {effective_port} is not permitted for outbound content fetching.",
                url=candidate[:200],
            )

        if not self._allow_private_for_testing:
            if hostname in _PROHIBITED_HOSTNAMES or any(
                hostname.endswith(suffix) for suffix in _PROHIBITED_SUFFIXES
            ):
                raise UnsafeURLError(
                    f"Hostname '{hostname}' is prohibited by SSRF policy.",
                    url=candidate[:200],
                )

            # Check literal IP addresses and block obfuscated integer/octal/hex hosts.
            try:
                ip_obj = ipaddress.ip_address(hostname)
            except ValueError:
                if _NUMERIC_ONLY_HOST_RE.fullmatch(hostname) or _OCTAL_OR_HEX_DOTTED_RE.fullmatch(
                    hostname
                ):
                    raise UnsafeURLError(
                        "Non-canonical numeric/octal/hex IP hostnames are prohibited.",
                        url=candidate[:200],
                    )
                try:
                    hostname = hostname.encode("idna").decode("ascii").lower()
                except UnicodeError as exc:
                    raise UnsafeURLError("Invalid IDNA hostname.", url=candidate[:200]) from exc
            else:
                self.validate_ip_address(str(ip_obj), url=candidate)

        path = parts.path or "/"
        path_and_query = f"{path}?{parts.query}" if parts.query else path

        return ValidatedURL(
            original_url=candidate,
            scheme=scheme,  # type: ignore[arg-type]
            hostname=hostname,
            port=effective_port,
            path_and_query=path_and_query,
        )

    def validate_ip_address(
        self,
        ip_str: str,
        *,
        url: str = "",
    ) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
        """Verify an IP address is strictly globally routable and non-reserved."""
        if "%" in ip_str:
            raise UnsafeURLError("IPv6 zone identifiers are prohibited.", url=url)

        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError as exc:
            raise UnsafeURLError(f"Invalid IP address '{ip_str}'.", url=url) from exc

        if self._allow_private_for_testing:
            return ip

        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            self._check_ip_object(ip.ipv4_mapped, url=url)
            raise UnsafeURLError(
                "IPv4-mapped IPv6 addresses are prohibited.",
                url=url,
            )

        self._check_ip_object(ip, url=url)
        return ip

    @staticmethod
    def _check_ip_object(
        ip: ipaddress.IPv4Address | ipaddress.IPv6Address, *, url: str
    ) -> None:
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
            or not ip.is_global
        ):
            raise UnsafeURLError(
                f"Target IP '{ip}' belongs to a prohibited non-global/private range.",
                url=url,
            )

        blocked_nets = (
            _EXPLICIT_BLOCKED_V4
            if isinstance(ip, ipaddress.IPv4Address)
            else _EXPLICIT_BLOCKED_V6
        )
        for net in blocked_nets:
            if ip in net:
                raise UnsafeURLError(
                    f"Target IP '{ip}' falls inside blocked CIDR '{net}'.",
                    url=url,
                )
