"""SSRF-hardened asynchronous webpage content extractor."""

import asyncio
from collections.abc import Callable
from datetime import datetime, timezone
import time
import zlib

import httpx

from app.extraction.dns_resolver import ResolvedTarget, SafeDNSResolver
from app.extraction.exceptions import (
    ExtractionError,
    ExtractionFetchError,
    ExtractionTimeoutError,
    ResponseTooLargeError,
    UnsupportedContentTypeError,
)
from app.extraction.html_parser import SafeHTMLParser
from app.extraction.pinned_transport import PinnedAsyncHTTPTransport
from app.extraction.redirect_policy import RedirectPolicy
from app.extraction.schemas import ExtractedContent, ExtractionBatchItem
from app.extraction.url_validator import SSRFURLValidator
from app.search.normalizer import URLCanonicalizer

TransportFactory = Callable[[ResolvedTarget], httpx.AsyncBaseTransport]


class SafeContentExtractor:
    """Fetches and extracts readable text safely with SSRF, DNS, redirect, and size guards."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        timeout_seconds: float = 15.0,
        max_redirects: int = 3,
        max_response_bytes: int = 2_097_152,
        max_decompressed_bytes: int = 4_194_304,
        max_text_length: int = 50_000,
        max_concurrency: int = 3,
        allowed_content_types: list[str] | None = None,
        url_validator: SSRFURLValidator | None = None,
        dns_resolver: SafeDNSResolver | None = None,
        redirect_policy: RedirectPolicy | None = None,
        html_parser: SafeHTMLParser | None = None,
        canonicalizer: URLCanonicalizer | None = None,
        transport_factory: TransportFactory | None = None,
    ) -> None:
        self._enabled = enabled
        self._timeout_seconds = timeout_seconds
        self._max_response_bytes = max_response_bytes
        self._max_decompressed_bytes = max_decompressed_bytes
        self._max_text_length = max_text_length
        self._max_concurrency = max(1, max_concurrency)
        self._allowed_content_types = frozenset(
            ct.strip().lower()
            for ct in (allowed_content_types or ["text/html", "application/xhtml+xml", "text/plain"])
        )
        self._url_validator = url_validator or SSRFURLValidator()
        self._dns_resolver = dns_resolver or SafeDNSResolver(url_validator=self._url_validator)
        self._redirect_policy = redirect_policy or RedirectPolicy(max_redirects=max_redirects)
        self._html_parser = html_parser or SafeHTMLParser(max_text_length=max_text_length)
        self._canonicalizer = canonicalizer or URLCanonicalizer()
        self._transport_factory = transport_factory

    @property
    def enabled(self) -> bool:
        return self._enabled

    async def extract(self, raw_url: str) -> ExtractedContent:
        """Validate, safely fetch with pinned DNS/IP per redirect hop, and extract text."""
        if not self._enabled:
            raise ExtractionFetchError(
                "Content extraction is disabled by configuration.",
                url=raw_url,
                code="EXTRACTION_DISABLED",
            )

        start = time.perf_counter()
        current_url = raw_url.strip()
        visited_urls: set[str] = set()
        redirect_count = 0

        try:
            return await asyncio.wait_for(
                self._extract_with_redirects(
                    original_url=current_url,
                    visited_urls=visited_urls,
                    redirect_count=redirect_count,
                    start=start,
                ),
                timeout=self._timeout_seconds,
            )
        except (asyncio.TimeoutError, TimeoutError) as exc:
            raise ExtractionTimeoutError(self._timeout_seconds, url=current_url) from exc

    async def _extract_with_redirects(
        self,
        *,
        original_url: str,
        visited_urls: set[str],
        redirect_count: int,
        start: float,
    ) -> ExtractedContent:
        current_url = original_url

        while True:
            validated = self._url_validator.validate_url(current_url)
            resolved = await self._dns_resolver.resolve_and_validate(
                validated.hostname,
                validated.port,
                url=current_url,
            )
            visited_urls.add(current_url)

            transport = (
                self._transport_factory(resolved)
                if self._transport_factory is not None
                else PinnedAsyncHTTPTransport(
                    expected_host=resolved.hostname,
                    pinned_ip=resolved.pinned_ip,
                    url_validator=self._url_validator,
                )
            )

            client_timeout = httpx.Timeout(
                connect=min(5.0, self._timeout_seconds),
                read=self._timeout_seconds,
                write=min(5.0, self._timeout_seconds),
                pool=min(5.0, self._timeout_seconds),
            )

            try:
                async with httpx.AsyncClient(
                    transport=transport,
                    follow_redirects=False,
                    trust_env=False,
                    timeout=client_timeout,
                ) as client:
                    async with client.stream(
                        "GET",
                        current_url,
                        headers={
                            "User-Agent": "ResearchPilot-Extractor/1.0",
                            "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9",
                            "Accept-Encoding": "gzip, deflate",
                        },
                    ) as response:
                        if response.status_code in (301, 302, 303, 307, 308):
                            next_url = self._redirect_policy.next_redirect_target(
                                current_url=current_url,
                                location_header=response.headers.get("location"),
                                redirect_count=redirect_count,
                                visited_urls=visited_urls,
                            )
                            current_url = next_url
                            redirect_count += 1
                            continue

                        if response.status_code >= 400:
                            raise ExtractionFetchError(
                                f"Target server returned HTTP {response.status_code}.",
                                url=current_url,
                                retryable=(response.status_code >= 500),
                            )

                        content_type = self._parse_content_type(response.headers.get("content-type"))
                        if content_type not in self._allowed_content_types:
                            raise UnsupportedContentTypeError(content_type or "unknown", url=current_url)

                        self._check_content_length_header(
                            response.headers.get("content-length"), url=current_url
                        )
                        body_bytes = await self._read_bounded_body(response, url=current_url)
                        encoding = response.encoding or "utf-8"
                        raw_text = body_bytes.decode(encoding, errors="replace")
                        return self._build_extracted_result(
                            original_url=original_url,
                            final_url=current_url,
                            content_type=content_type,
                            raw_text=raw_text,
                            redirect_count=redirect_count,
                            start=start,
                        )
            except ExtractionError:
                raise
            except httpx.TimeoutException as exc:
                raise ExtractionTimeoutError(self._timeout_seconds, url=current_url) from exc
            except httpx.HTTPError as exc:
                raise ExtractionFetchError(
                    f"HTTP/TLS transport error fetching URL: {type(exc).__name__}.",
                    url=current_url,
                    retryable=True,
                ) from exc

    def _parse_content_type(self, raw_header: str | None) -> str:
        if not raw_header:
            return ""
        return raw_header.split(";")[0].strip().lower()

    def _check_content_length_header(self, raw_length: str | None, *, url: str) -> None:
        if not raw_length:
            return
        try:
            declared = int(raw_length.strip())
        except ValueError:
            return
        if declared > self._max_response_bytes:
            raise ResponseTooLargeError(
                f"Declared Content-Length ({declared} bytes) exceeds limit ({self._max_response_bytes}).",
                url=url,
            )

    async def _read_bounded_body(self, response: httpx.Response, *, url: str) -> bytes:
        content_encoding = (response.headers.get("content-encoding") or "").strip().lower()
        decompressor = self._build_decompressor(content_encoding, url=url)

        raw_chunks_total = 0
        decompressed_chunks: list[bytes] = []
        decompressed_total = 0

        async for raw_chunk in self._iter_raw_chunks(response):
            raw_chunks_total += len(raw_chunk)
            if raw_chunks_total > self._max_response_bytes:
                raise ResponseTooLargeError(
                    f"Downloaded response exceeded max size of {self._max_response_bytes} bytes.",
                    url=url,
                )

            if decompressor is None:
                out_piece = raw_chunk
            else:
                remaining_budget = (self._max_decompressed_bytes - decompressed_total) + 1
                try:
                    out_piece = decompressor.decompress(raw_chunk, max_length=remaining_budget)
                except zlib.error as exc:
                    raise ExtractionFetchError(
                        "Failed to decompress response stream.",
                        url=url,
                    ) from exc

            decompressed_total += len(out_piece)
            if (
                decompressed_total > self._max_decompressed_bytes
                or (decompressor is not None and bool(decompressor.unconsumed_tail))
            ):
                raise ResponseTooLargeError(
                    f"Decompressed response exceeded max size of {self._max_decompressed_bytes} bytes.",
                    url=url,
                )
            if out_piece:
                decompressed_chunks.append(out_piece)

        if decompressor is not None:
            remaining_budget = (self._max_decompressed_bytes - decompressed_total) + 1
            try:
                tail = decompressor.flush(remaining_budget)
            except zlib.error as exc:
                raise ExtractionFetchError(
                    "Failed to finalize compressed response stream.",
                    url=url,
                ) from exc
            decompressed_total += len(tail)
            if decompressed_total > self._max_decompressed_bytes:
                raise ResponseTooLargeError(
                    f"Decompressed response exceeded max size of {self._max_decompressed_bytes} bytes.",
                    url=url,
                )
            if tail:
                decompressed_chunks.append(tail)

        return b"".join(decompressed_chunks)

    @staticmethod
    async def _iter_raw_chunks(response: httpx.Response):
        """Yield raw wire bytes cleanly for both network streams and MockTransport ByteStreams."""
        if not response.is_stream_consumed:
            async for raw_chunk in response.aiter_raw(chunk_size=16384):
                yield raw_chunk
            return

        # httpx.MockTransport responses created with content=... or text=... eagerly
        # run Response.read() in __init__, leaving raw wire bytes on ByteStream._stream.
        raw_payload = getattr(response.stream, "_stream", None)
        if isinstance(raw_payload, (bytes, bytearray)):
            data = bytes(raw_payload)
            for idx in range(0, len(data), 16384):
                yield data[idx : idx + 16384]
        elif response.content:
            yield response.content

    @staticmethod
    def _build_decompressor(content_encoding: str, *, url: str):
        if not content_encoding or content_encoding == "identity":
            return None
        if content_encoding == "gzip":
            return zlib.decompressobj(16 + zlib.MAX_WBITS)
        if content_encoding == "deflate":
            return zlib.decompressobj(zlib.MAX_WBITS)
        raise ExtractionFetchError(
            f"Unsupported Content-Encoding '{content_encoding}'.",
            url=url,
        )

    def _build_extracted_result(
        self,
        *,
        original_url: str,
        final_url: str,
        content_type: str,
        raw_text: str,
        redirect_count: int,
        start: float,
    ) -> ExtractedContent:
        canonical_url, domain = self._canonicalizer.canonicalize(final_url)

        if content_type == "text/plain":
            cleaned = raw_text.strip()[: self._max_text_length]
            if not cleaned:
                raise ExtractionFetchError("Extracted text document was empty.", url=final_url)
            return ExtractedContent(
                original_url=original_url,
                canonical_url=canonical_url,
                final_url=final_url,
                domain=domain,
                title=None,
                main_text=cleaned,
                content_type=content_type,
                redirect_count=redirect_count,
                duration_ms=round((time.perf_counter() - start) * 1000, 2),
            )

        parsed = self._html_parser.parse(raw_text)
        if not parsed.main_text.strip():
            raise ExtractionFetchError(
                "Extracted HTML page contained no readable text content.",
                url=final_url,
            )

        return ExtractedContent(
            original_url=original_url,
            canonical_url=canonical_url,
            final_url=final_url,
            domain=domain,
            title=parsed.title,
            main_text=parsed.main_text,
            meta_description=parsed.meta_description,
            published_at=parsed.published_at,
            retrieved_at=datetime.now(timezone.utc),
            author=parsed.author,
            canonical_link=parsed.canonical_link,
            content_type=content_type,
            redirect_count=redirect_count,
            duration_ms=round((time.perf_counter() - start) * 1000, 2),
        )

    async def extract_many(self, urls: list[str]) -> list[ExtractionBatchItem]:
        """Extract multiple URLs concurrently with bounded concurrency and partial failure isolation."""
        semaphore = asyncio.Semaphore(self._max_concurrency)

        async def _run_one(url: str) -> ExtractionBatchItem:
            async with semaphore:
                canonical: str | None = None
                try:
                    canonical, _ = self._canonicalizer.canonicalize(url)
                except Exception:
                    canonical = None

                try:
                    content = await self.extract(url)
                    return ExtractionBatchItem(
                        original_url=url,
                        canonical_url=content.canonical_url,
                        status="EXTRACTED",
                        content=content,
                    )
                except asyncio.CancelledError:
                    raise
                except ExtractionError as exc:
                    return ExtractionBatchItem(
                        original_url=url,
                        canonical_url=canonical,
                        status="FAILED",
                        error_code=exc.code,
                        error_message=exc.message,
                        is_unsafe_url=(exc.code in {"UNSAFE_URL_BLOCKED", "UNSAFE_REDIRECT_BLOCKED"}),
                    )

        tasks = [asyncio.create_task(_run_one(url)) for url in urls]
        return list(await asyncio.gather(*tasks))
