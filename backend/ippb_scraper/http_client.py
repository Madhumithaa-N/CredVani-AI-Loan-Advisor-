"""Polite Requests HTTP client for IPPB respecting robots.txt, rate limits, and connection quirks."""

from __future__ import annotations

import logging
import random
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests

from .config import ALLOWED_HOSTS, IPPBScraperConfig
from .models import ScrapeErrorRecord

logger = logging.getLogger("ippb_scraper.http")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class PoliteIPPBClient:
    """HTTP client enforcing robots.txt, rate limiting, retries, domain allowlist, and error logging."""

    def __init__(self, config: IPPBScraperConfig) -> None:
        self.config = config
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": config.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-IN,en;q=0.9",
                "Connection": "close",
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
            return (parsed.hostname or "").lower() in ALLOWED_HOSTS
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
            if resp.status_code == 200:
                rp.parse(resp.text.splitlines())
                self._robots = rp
                logger.info("Loaded robots.txt from %s", self.config.robots_url)
            else:
                logger.warning("robots.txt returned HTTP %s; proceeding cautiously", resp.status_code)
        except requests.RequestException as exc:
            logger.warning("Failed to fetch robots.txt: %s", exc)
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
        delay = random.uniform(self.config.min_delay_seconds, self.config.max_delay_seconds)
        if elapsed < delay:
            time.sleep(delay - elapsed)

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
        if url in self._cache:
            code, final_url, body = self._cache[url]
            return (final_url, body) if 200 <= code < 300 and body else None

        self.attempted_urls.add(url)

        if not self.is_allowed_host(url):
            self._log_error(url, stage, None, "Disallowed host outside ippbonline.bank.in")
            self.inaccessible_urls.add(url)
            return None

        if not self.can_fetch(url):
            self._log_error(url, stage, None, "Blocked by robots.txt policy")
            self.inaccessible_urls.add(url)
            return None

        last_err: Optional[str] = None
        last_status: Optional[int] = None

        for attempt in range(1, self.config.max_retries + 1):
            self._respect_rate_limit()
            self._last_request_ts = time.monotonic()
            try:
                resp = self.session.get(url, timeout=self.config.timeout_seconds, allow_redirects=True)
                last_status = resp.status_code

                if not self.is_allowed_host(resp.url):
                    self._log_error(url, stage, resp.status_code, f"Redirected off-domain to {resp.url}")
                    self.inaccessible_urls.add(url)
                    return None

                if resp.status_code == 200:
                    resp.encoding = resp.encoding or resp.apparent_encoding or "utf-8"
                    text = resp.text
                    self._cache[url] = (200, resp.url, text)
                    self._cache[resp.url] = (200, resp.url, text)
                    self.accessible_urls.add(url)
                    self.accessible_urls.add(resp.url)
                    return resp.url, text

                if resp.status_code in (429, 500, 502, 503, 504):
                    retry_after = resp.headers.get("Retry-After")
                    wait_s = self.config.backoff_base_seconds * (2 ** (attempt - 1))
                    if retry_after and retry_after.isdigit():
                        wait_s = max(wait_s, min(float(retry_after), 15.0))
                    last_err = f"HTTP {resp.status_code}"
                    if attempt < self.config.max_retries:
                        time.sleep(wait_s)
                        continue
                else:
                    last_err = f"HTTP {resp.status_code}"
                    break
            except requests.Timeout:
                last_err = f"Timeout after {self.config.timeout_seconds}s"
                if attempt < self.config.max_retries:
                    time.sleep(self.config.backoff_base_seconds * (2 ** (attempt - 1)))
            except requests.RequestException as exc:
                last_err = str(exc)
                if attempt < self.config.max_retries:
                    time.sleep(self.config.backoff_base_seconds * (2 ** (attempt - 1)))

        self._cache[url] = (last_status or 0, url, "")
        self.inaccessible_urls.add(url)
        self._log_error(url, stage, last_status, last_err or "Unknown fetch error")
        return None
