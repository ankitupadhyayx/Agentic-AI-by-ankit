"""SSRF-hardened content extraction package."""

from app.extraction.dns_resolver import ResolvedTarget, SafeDNSResolver
from app.extraction.exceptions import (
    DNSResolutionError,
    ExtractionError,
    ExtractionFetchError,
    ExtractionTimeoutError,
    RedirectBlockedError,
    ResponseTooLargeError,
    UnsafeURLError,
    UnsupportedContentTypeError,
)
from app.extraction.extractor import SafeContentExtractor
from app.extraction.html_parser import SafeHTMLParser
from app.extraction.pinned_transport import (
    PinnedAsyncHTTPTransport,
    PinnedAsyncNetworkBackend,
)
from app.extraction.redirect_policy import RedirectPolicy
from app.extraction.schemas import (
    ExtractedContent,
    ExtractionBatchItem,
    ParsedHTMLContent,
    ValidatedURL,
)
from app.extraction.url_validator import SSRFURLValidator

__all__ = [
    "DNSResolutionError",
    "ExtractedContent",
    "ExtractionBatchItem",
    "ExtractionError",
    "ExtractionFetchError",
    "ExtractionTimeoutError",
    "ParsedHTMLContent",
    "PinnedAsyncHTTPTransport",
    "PinnedAsyncNetworkBackend",
    "RedirectBlockedError",
    "RedirectPolicy",
    "ResolvedTarget",
    "ResponseTooLargeError",
    "SSRFURLValidator",
    "SafeContentExtractor",
    "SafeDNSResolver",
    "SafeHTMLParser",
    "UnsafeURLError",
    "UnsupportedContentTypeError",
    "ValidatedURL",
]
