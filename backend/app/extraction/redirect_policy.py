"""Manual redirect validation policy enforcing hop limits, loop detection, and downgrade blocks."""

from urllib.parse import urljoin

from app.extraction.exceptions import RedirectBlockedError


class RedirectPolicy:
    """Evaluates HTTP 3xx Location headers safely before following each hop."""

    def __init__(
        self,
        *,
        max_redirects: int = 3,
        allow_https_downgrade: bool = False,
    ) -> None:
        self._max_redirects = max_redirects
        self._allow_https_downgrade = allow_https_downgrade

    def next_redirect_target(
        self,
        *,
        current_url: str,
        location_header: str | None,
        redirect_count: int,
        visited_urls: set[str],
    ) -> str:
        """Validate redirect count, Location presence, HTTPS downgrade, and loops."""
        if redirect_count >= self._max_redirects:
            raise RedirectBlockedError(
                f"Maximum redirect count ({self._max_redirects}) exceeded.",
                url=current_url,
            )

        if not location_header or not location_header.strip():
            raise RedirectBlockedError(
                "Redirect response missing Location header.",
                url=current_url,
            )

        target_url = urljoin(current_url, location_header.strip())

        if (
            not self._allow_https_downgrade
            and current_url.lower().startswith("https://")
            and target_url.lower().startswith("http://")
        ):
            raise RedirectBlockedError(
                "HTTPS-to-HTTP redirect downgrade is prohibited.",
                url=target_url,
            )

        if target_url in visited_urls:
            raise RedirectBlockedError(
                "Redirect loop detected.",
                url=target_url,
            )

        return target_url
