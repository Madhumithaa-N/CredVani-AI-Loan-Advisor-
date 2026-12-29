"""Polite Requests HTTP client with robots.txt compliance, rate limiting, retries, and error logging."""

from __future__ import annotations

import logging
import random
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests

from .config import ALLOWED_HOSTS, IOBScraperConfig
from .models import ScrapeErrorRecord

logger = logging.getLogger("iob_scraper.http")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class PoliteHttpClient:
    """HTTP session wrapper enforcing robots.txt, rate limits, domain allowlist, and retry backoff."""

    def __init__(self, config: IOBScraperConfig) -> None:
        self.config = config
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": config.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-IN,en;q=0.9",
                "Connection": "keep-alive",
            }
        )
        self._last_request_ts: float = 0.0
        self._robots: Optional[RobotFileParser] = None
        self._robots_loaded: bool = False
        self._cache: Dict[str, Tuple[int, str, str]] = {}
        self.errors: List[ScrapeErrorRecord] = []
        self.attempted_urls: Set[str] = set()
        self.accessible_urls: Set[str] = set()
        self.inaccessible_urls: Set[str] = set()

    def is_allowed_host(self, url: str) -> bool:
        try:
            parsed = urlparse(url)
            if parsed.scheme not in ("http", "https"):
                return False
            host = (parsed.hostname or "").lower()
            return host in ALLOWED_HOSTS
        except Exception:
            return False

    def load_robots_txt(self) -> None:
        if self._robots_loaded:
            return
        self._robots_loaded = True
        if not self.config.respect_robots_txt:
            return
        rp = RobotFileParser()
        rp.set_url(self.config.robots_url)
        try:
            resp = self.session.get(self.config.robots_url, timeout=self.config.timeout_seconds)
            if resp.status_code == 200 and resp.text:
                rp.parse(resp.text.splitlines())
                self._robots = rp
                logger.info("Loaded robots.txt from %s", self.config.robots_url)
            else:
                logger.warning("robots.txt returned HTTP %s; proceeding cautiously", resp.status_code)
        except requests.RequestException as exc:
            logger.warning("Could not fetch robots.txt (%s); proceeding cautiously", exc)
            self._log_error(self.config.robots_url, "robots_txt", None, str(exc))

    def can_fetch(self, url: str) -> bool:
        if not self.is_allowed_host(url):
            return False
        if not self.config.respect_robots_txt:
            return True
        if not self._robots_loaded:
            self.load_robots_txt()
        if self._robots is None:
            return True
        try:
            return self._robots.can_fetch(self.config.user_agent, url)
        except Exception:
            return True

    def _respect_rate_limit(self) -> None:
        elapsed = time.monotonic() - self._last_request_ts
        target_delay = random.uniform(self.config.min_delay_seconds, self.config.max_delay_seconds)
        if elapsed < target_delay:
            time.sleep(target_delay - elapsed)

    def _log_error(self, url: str, stage: str, status_code: Optional[int], error: str) -> None:
        self.errors.append(
            ScrapeErrorRecord(
                url=url,
                stage=stage,
                status_code=status_code,
                error=error[:500],
                timestamp=utc_now_iso(),
            )
        )

    def fetch(self, url: str, stage: str = "fetch") -> Optional[Tuple[str, str]]:
        """Fetch a URL politely. Returns (final_url, html_text) or None on error/blocked."""
        if url in self._cache:
            status, final_url, body = self._cache[url]
            if 200 <= status < 300 and body:
                return final_url, body
            return None

        self.attempted_urls.add(url)

        if not self.is_allowed_host(url):
            self._log_error(url, stage, None, "Disallowed host outside iob.bank.in")
            self.inaccessible_urls.add(url)
            return None

        if not self.can_fetch(url):
            self._log_error(url, stage, None, "Blocked by robots.txt policy")
            self.inaccessible_urls.add(url)
            return None

        last_exc: Optional[str] = None
        last_status: Optional[int] = None

        for attempt in range(1, self.config.max_retries + 1):
            self._respect_rate_limit()
            self._last_request_ts = time.monotonic()
            try:
                resp = self.session.get(
                    url,
                    timeout=self.config.timeout_seconds,
                    allow_redirects=True,
                )
                last_status = resp.status_code

                # Ensure redirect did not leave iob.bank.in
                if not self.is_allowed_host(resp.url):
                    self._log_error(url, stage, resp.status_code, f"Redirected off-domain to {resp.url}")
                    self.inaccessible_urls.add(url)
                    return None

                if resp.status_code == 200:
                    content_type = (resp.headers.get("Content-Type") or "").lower()
                    if "pdf" in content_type or ("xml" not in content_type and "html" not in content_type and "text" not in content_type):
                        self._log_error(url, stage, resp.status_code, f"Skipped non-HTML content type: {content_type}")
                        self.inaccessible_urls.add(url)
                        return None
                    resp.encoding = resp.encoding or resp.apparent_encoding or "utf-8"
                    text = resp.text
                    self._cache[url] = (resp.status_code, resp.url, text)
                    self._cache[resp.url] = (resp.status_code, resp.url, text)
                    self.accessible_urls.add(url)
                    self.accessible_urls.add(resp.url)
                    return resp.url, text

                if resp.status_code in (429, 500, 502, 503, 504):
                    retry_after = resp.headers.get("Retry-After")
                    wait_s = self.config.backoff_base_seconds * (2 ** (attempt - 1))
                    if retry_after and retry_after.isdigit():
                        wait_s = max(wait_s, min(float(retry_after), 15.0))
                    last_exc = f"HTTP {resp.status_code}"
                    if attempt < self.config.max_retries:
                        logger.debug("Retrying %s after HTTP %s in %.1fs", url, resp.status_code, wait_s)
                        time.sleep(wait_s)
                        continue
                else:
                    # Non-retryable client error (e.g., 404, 403, 410)
                    last_exc = f"HTTP {resp.status_code}"
                    break
            except requests.Timeout:
                last_exc = f"Timeout after {self.config.timeout_seconds}s"
                if attempt < self.config.max_retries:
                    time.sleep(self.config.backoff_base_seconds * (2 ** (attempt - 1)))
            except requests.RequestException as exc:
                last_exc = str(exc)
                if attempt < self.config.max_retries:
                    time.sleep(self.config.backoff_base_seconds * (2 ** (attempt - 1)))

        self._cache[url] = (last_status or 0, url, "")
        self.inaccessible_urls.add(url)
        self._log_error(url, stage, last_status, last_exc or "Unknown fetch error")
        return None
