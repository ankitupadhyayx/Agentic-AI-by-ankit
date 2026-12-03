"""Safe BeautifulSoup HTML parser stripping scripts/noise and extracting article metadata."""

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import re

from bs4 import BeautifulSoup, Tag

from app.extraction.schemas import ParsedHTMLContent

_NOISE_TAGS = (
    "script",
    "style",
    "noscript",
    "iframe",
    "svg",
    "object",
    "embed",
    "nav",
    "footer",
    "aside",
    "form",
)
_HIDDEN_STYLE_RE = re.compile(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", re.IGNORECASE)
_MULTI_WHITESPACE_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NEWLINES_RE = re.compile(r"\n{3,}")


def _parse_html_datetime(raw_value: str | None) -> datetime | None:
    if not raw_value or not isinstance(raw_value, str):
        return None
    cleaned = raw_value.strip()
    if not cleaned:
        return None
    try:
        iso_candidate = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
        dt = datetime.fromisoformat(iso_candidate)
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(cleaned)
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


class SafeHTMLParser:
    """Extracts sanitized text and metadata from untrusted HTML documents."""

    def __init__(self, *, max_text_length: int = 50_000) -> None:
        self._max_text_length = max_text_length

    def parse(self, html: str) -> ParsedHTMLContent:
        """Parse HTML without executing scripts, stripping hidden/noise elements."""
        soup = BeautifulSoup(html, "html.parser")

        title = self._extract_title(soup)
        meta_description = self._extract_meta_content(
            soup,
            ("description", "og:description", "twitter:description"),
        )
        author = self._extract_meta_content(soup, ("author", "article:author"))
        published_at = self._extract_published_date(soup)
        canonical_link = self._extract_canonical_link(soup)

        for tag_name in _NOISE_TAGS:
            for element in soup.find_all(tag_name):
                element.decompose()

        for element in list(soup.find_all(True)):
            if not isinstance(element, Tag) or element.attrs is None:
                continue
            style_attr = str(element.attrs.get("style", ""))
            if (
                "hidden" in element.attrs
                or str(element.attrs.get("aria-hidden", "")).lower() == "true"
                or (style_attr and _HIDDEN_STYLE_RE.search(style_attr))
            ):
                element.decompose()

        main_container = soup.find("main") or soup.find("article") or soup.body or soup
        raw_text = main_container.get_text(separator="\n")
        cleaned_text = self._normalize_text(raw_text)

        if len(cleaned_text) < 40 and main_container not in (soup.body, soup):
            fallback_root = soup.body or soup
            fallback_text = self._normalize_text(fallback_root.get_text(separator="\n"))
            if len(fallback_text) > len(cleaned_text):
                cleaned_text = fallback_text

        if len(cleaned_text) > self._max_text_length:
            cleaned_text = cleaned_text[: self._max_text_length].rstrip()

        return ParsedHTMLContent(
            title=title[:500] if title else None,
            main_text=cleaned_text,
            meta_description=meta_description[:1000] if meta_description else None,
            published_at=published_at,
            author=author[:200] if author else None,
            canonical_link=canonical_link[:2048] if canonical_link else None,
        )

    @staticmethod
    def _extract_title(soup: BeautifulSoup) -> str | None:
        if soup.title and soup.title.string:
            text = soup.title.string.strip()
            if text:
                return text
        og_title = SafeHTMLParser._extract_meta_content(soup, ("og:title", "twitter:title"))
        if og_title:
            return og_title
        h1 = soup.find("h1")
        if h1:
            text = h1.get_text(" ", strip=True)
            if text:
                return text
        return None

    @staticmethod
    def _extract_meta_content(soup: BeautifulSoup, names: tuple[str, ...]) -> str | None:
        lower_names = {n.lower() for n in names}
        for meta in soup.find_all("meta"):
            if not isinstance(meta, Tag):
                continue
            key = str(meta.get("name") or meta.get("property") or "").strip().lower()
            if key in lower_names:
                val = str(meta.get("content") or "").strip()
                if val:
                    return val
        return None

    @staticmethod
    def _extract_published_date(soup: BeautifulSoup) -> datetime | None:
        meta_val = SafeHTMLParser._extract_meta_content(
            soup,
            (
                "article:published_time",
                "og:published_time",
                "publish_date",
                "pubdate",
                "date",
                "dc.date",
                "datepublished",
            ),
        )
        parsed = _parse_html_datetime(meta_val)
        if parsed is not None:
            return parsed

        for time_tag in soup.find_all("time"):
            if not isinstance(time_tag, Tag):
                continue
            dt_attr = time_tag.get("datetime")
            if isinstance(dt_attr, str):
                parsed = _parse_html_datetime(dt_attr)
                if parsed is not None:
                    return parsed
        return None

    @staticmethod
    def _extract_canonical_link(soup: BeautifulSoup) -> str | None:
        for link in soup.find_all("link"):
            if not isinstance(link, Tag):
                continue
            rels = [str(r).lower() for r in (link.get("rel") or [])]
            if "canonical" in rels:
                href = str(link.get("href") or "").strip()
                if href:
                    return href
        return None

    @staticmethod
    def _normalize_text(raw: str) -> str:
        lines = [_MULTI_WHITESPACE_RE.sub(" ", line).strip() for line in raw.splitlines()]
        joined = "\n".join(line for line in lines if line)
        return _MULTI_NEWLINES_RE.sub("\n\n", joined).strip()
