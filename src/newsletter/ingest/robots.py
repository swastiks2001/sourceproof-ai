"""robots.txt fetcher and cache so article extraction respects site crawl rules."""

from __future__ import annotations

import logging
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

logger = logging.getLogger(__name__)


class RobotsChecker:
    """Caches per-host robots.txt rules with fail-open timeout safety."""

    def __init__(self, user_agent: str, *, timeout_seconds: float = 5.0) -> None:
        self.user_agent = user_agent
        self.timeout_seconds = timeout_seconds
        self._cache: dict[str, RobotFileParser | None] = {}

    def _load(self, origin: str, client: httpx.Client | None = None) -> RobotFileParser | None:
        if origin in self._cache:
            return self._cache[origin]
        robots_url = f"{origin}/robots.txt"
        parser = RobotFileParser()
        owns = client is None
        http = client or httpx.Client(
            timeout=self.timeout_seconds,
            headers={"User-Agent": self.user_agent},
            follow_redirects=True,
        )
        try:
            resp = http.get(robots_url)
            if resp.status_code == 200:
                parser.parse(resp.text.splitlines())
                self._cache[origin] = parser
                return parser
            self._cache[origin] = None
            return None
        except Exception as exc:
            logger.debug("robots.txt fetch failed for %s: %s", robots_url, exc)
            self._cache[origin] = None
            return None
        finally:
            if owns:
                http.close()

    def is_allowed(self, url: str, *, client: httpx.Client | None = None) -> bool:
        """Return False if robots.txt explicitly disallows crawling this URL."""
        parts = urlsplit(url)
        if not parts.scheme or not parts.netloc:
            return False
        origin = f"{parts.scheme}://{parts.netloc}"
        parser = self._load(origin, client=client)
        if parser is None:
            return True
        return parser.can_fetch(self.user_agent, url)
