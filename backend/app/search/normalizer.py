"""URL canonicalization utility preserving meaningful params while stripping tracking noise."""

import posixpath
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.search.exceptions import InvalidURLError

_ALLOWED_SCHEMES = frozenset({"http", "https"})
_DEFAULT_PORTS = {"http": 80, "https": 443}
_TRACKING_PARAM_EXACT = frozenset(
    {
        "fbclid",
        "gclid",
        "dclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "igshid",
        "yclid",
        "_hsenc",
        "_hsmi",
        "mkt_tok",
        "ref_src",
    }
)
_WHITESPACE_OR_CTRL_RE = re.compile(r"[\s\x00-\x1f\x7f]")


class URLCanonicalizer:
    """Canonicalizes public HTTP/HTTPS URLs deterministically for deduplication."""

    def __init__(self, *, max_url_length: int = 2048) -> None:
        self._max_url_length = max_url_length

    def canonicalize(self, raw_url: str) -> tuple[str, str]:
        """Return (canonical_url, normalized_ascii_domain) or raise InvalidURLError."""
        if not isinstance(raw_url, str):
            raise InvalidURLError("URL must be a string.")

        candidate = raw_url.strip()
        if not candidate:
            raise InvalidURLError("URL cannot be empty.")
        if len(candidate) > self._max_url_length:
            raise InvalidURLError(
                f"URL exceeds maximum length of {self._max_url_length} characters."
            )
        if _WHITESPACE_OR_CTRL_RE.search(candidate):
            raise InvalidURLError("URL cannot contain whitespace or control characters.")

        try:
            parts = urlsplit(candidate)
        except ValueError as exc:
            raise InvalidURLError("Malformed URL syntax.") from exc

        scheme = parts.scheme.lower()
        if scheme not in _ALLOWED_SCHEMES:
            raise InvalidURLError(f"Unsupported URL scheme '{parts.scheme}'.")

        if parts.username is not None or parts.password is not None:
            raise InvalidURLError("Embedded credentials in URLs are prohibited.")

        raw_hostname = parts.hostname
        if not raw_hostname:
            raise InvalidURLError("URL must contain a valid hostname.")

        domain = self._normalize_hostname(raw_hostname)

        try:
            port = parts.port
        except ValueError as exc:
            raise InvalidURLError("Invalid port number in URL.") from exc

        if port is not None and not (1 <= port <= 65535):
            raise InvalidURLError("Port number out of valid range (1-65535).")

        if port is not None and port == _DEFAULT_PORTS[scheme]:
            port = None

        host_part = f"[{domain}]" if ":" in domain else domain
        netloc = f"{host_part}:{port}" if port is not None else host_part

        normalized_path = self._normalize_path(parts.path)
        normalized_query = self._normalize_query(parts.query)

        # Fragments (#...) are always stripped for canonical comparison.
        canonical = urlunsplit((scheme, netloc, normalized_path, normalized_query, ""))
        if len(canonical) > self._max_url_length:
            raise InvalidURLError("Canonicalized URL exceeds maximum allowed length.")
        return canonical, domain

    @staticmethod
    def _normalize_hostname(raw_hostname: str) -> str:
        cleaned = raw_hostname.rstrip(".").lower()
        if not cleaned:
            raise InvalidURLError("Hostname cannot be empty.")

        # Preserve bracketed IPv6 or literal IPv4 directly; encode domain names via IDNA.
        if ":" in cleaned:
            return cleaned
        try:
            ascii_host = cleaned.encode("idna").decode("ascii").lower()
        except UnicodeError as exc:
            raise InvalidURLError("Invalid internationalized domain name.") from exc
        if not ascii_host or ".." in ascii_host:
            raise InvalidURLError("Malformed hostname.")
        return ascii_host

    @staticmethod
    def _normalize_path(raw_path: str) -> str:
        if not raw_path or raw_path == "/":
            return "/"
        collapsed = re.sub(r"/+", "/", raw_path)
        normed = posixpath.normpath(collapsed)
        if not normed.startswith("/"):
            normed = f"/{normed}"
        if len(normed) > 1 and normed.endswith("/"):
            normed = normed[:-1]
        return normed

    @staticmethod
    def _normalize_query(raw_query: str) -> str:
        if not raw_query:
            return ""
        pairs = parse_qsl(raw_query, keep_blank_values=True)
        kept = [
            (k, v)
            for k, v in pairs
            if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAM_EXACT
        ]
        if not kept:
            return ""
        kept.sort(key=lambda pair: (pair[0], pair[1]))
        return urlencode(kept, doseq=True)
