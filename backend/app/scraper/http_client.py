"""Resilient HTTP client with session warmup, host allowlisting, PDF sniffing, and URL validation."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import FrozenSet, Optional, Tuple
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from app.scraper.config import ALLOWED_HOSTS, CANARA_BASE_URL

logger = logging.getLogger(__name__)


@dataclass
class FetchResult:
    url: str
    final_url: str
    status_code: int
    content_type: str
    is_pdf: bool
    is_js_rendered: bool
    text: Optional[str] = None
    raw_bytes: Optional[bytes] = None
    error: Optional[str] = None


DEFAULT_ALLOWED_SUFFIXES: Tuple[str, ...] = (".canarabank.bank.in", ".canarabank.com")


def is_allowed_host(
    url: str,
    allowed_hosts: Optional[FrozenSet[str]] = None,
    allowed_suffixes: Optional[Tuple[str, ...]] = None,
) -> bool:
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").lower()
    hosts = allowed_hosts if allowed_hosts is not None else ALLOWED_HOSTS
    suffixes = (
        allowed_suffixes
        if allowed_suffixes is not None
        else (DEFAULT_ALLOWED_SUFFIXES if allowed_hosts is None else ())
    )
    return host in hosts or any(host.endswith(suf) for suf in suffixes)


def validate_application_url(
    url: str,
    allowed_hosts: Optional[FrozenSet[str]] = None,
    allowed_suffixes: Optional[Tuple[str, ...]] = None,
) -> Tuple[bool, Optional[str]]:
    """Reject placeholder, dummy, fragment, calculator, or broken application URLs."""
    if not url or not url.strip():
        return False, "empty_url"
    raw = url.strip()
    low = raw.lower()
    if raw.startswith("#") or low.startswith(("javascript:", "mailto:", "tel:")):
        return False, "non_http_action"
    if not is_allowed_host(raw, allowed_hosts=allowed_hosts, allowed_suffixes=allowed_suffixes):
        return False, "non_official_host"

    parsed = urlparse(raw)
    if not parsed.netloc:
        return False, "missing_host"

    # Known CMS placeholder URNs & sample tokens observed in Canara Bank HTML (e.g. urn=ABC123456789)
    placeholder_tokens = (
        "urn=abc123456789",
        "urn=dummy",
        "urn=test",
        "placeholder",
        "example.com",
        "sample_urn",
        "your_urn",
    )
    for tok in placeholder_tokens:
        if tok in low:
            return False, f"placeholder_token:{tok}"

    non_apply_paths = (
        "easyfee",
        "/emi",
        "emi-calculator",
        "interest-rate",
        "rates-of-interest",
        "/feedback",
        "/contact-us",
        "/sitemap",
    )
    if any(p in low for p in non_apply_paths):
        return False, "irrelevant_utility_link"

    # Reject malformed unresolved braces
    if re.search(r"\{\{.*?\}\}|\$\{.*?\}", raw):
        return False, "unresolved_template_variable"

    return True, None


def is_captcha_challenge(html: str) -> bool:
    """Detect WAF reCAPTCHA interstitials returned with HTTP 200 during burst requests."""
    if not html or len(html) > 8000:
        return False
    lower = html.lower()
    return (
        'name="captcha_form"' in lower
        or 'action="/captcha_resp"' in lower
        or "grecaptcha.execute" in lower
    )


def is_js_rendered_shell(html: str) -> bool:
    """Detect SPA shells or pages whose primary content is injected dynamically via JS."""
    if not html or len(html) < 500 or is_captcha_challenge(html):
        return True
    lower = html.lower()
    spa_markers = (
        '<div id="root"></div>',
        '<div id="app"></div>',
        "<app-root></app-root>",
        "please enable javascript",
        "javascript is required to run",
    )
    if any(marker in lower for marker in spa_markers):
        return True

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["header", "nav", "footer", "script", "style", "noscript"]):
        tag.decompose()
    visible_text = " ".join(soup.get_text(" ", strip=True).split())
    return len(visible_text) < 120


class CanaraHttpClient:
    """Polite HTTP fetcher with session cookie warmup, retry backoff, and optional Playwright rendering."""

    DEFAULT_HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/pdf;q=0.8,*/*;q=0.7",
        "Accept-Language": "en-IN,en-US;q=0.9,en;q=0.8",
        "Referer": f"{CANARA_BASE_URL}/",
    }

    def __init__(
        self,
        timeout_seconds: float = 20.0,
        max_retries: int = 3,
        delay_seconds: float = 0.75,
        captcha_retry_seconds: float = 3.0,
        max_captcha_retries: int = 2,
        enable_playwright_fallback: bool = False,
        warmup_session: bool = True,
        session: Optional[requests.Session] = None,
        base_url: str = CANARA_BASE_URL,
        allowed_hosts: Optional[FrozenSet[str]] = None,
        allowed_suffixes: Optional[Tuple[str, ...]] = None,
        warmup_paths: Tuple[str, ...] = ("/", "/pages/loans-interest-rates"),
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.delay_seconds = delay_seconds
        self.captcha_retry_seconds = captcha_retry_seconds
        self.max_captcha_retries = max_captcha_retries
        self.enable_playwright_fallback = enable_playwright_fallback
        self.base_url = base_url.rstrip("/")
        self.allowed_hosts = allowed_hosts if allowed_hosts is not None else ALLOWED_HOSTS
        self.allowed_suffixes = (
            allowed_suffixes
            if allowed_suffixes is not None
            else (DEFAULT_ALLOWED_SUFFIXES if allowed_hosts is None else ())
        )
        self.warmup_paths = warmup_paths
        self._allow_rewarm = warmup_session and session is None
        self._warmed_up = not warmup_session or session is not None
        self._rewarm_count = 0
        self._max_rewarms = 5
        self._last_request_ts = 0.0

        self.session = session or requests.Session()
        headers = dict(self.DEFAULT_HEADERS)
        headers["Referer"] = f"{self.base_url}/"
        self.session.headers.update(headers)

        retry_strategy = Retry(
            total=max_retries,
            backoff_factor=1.0,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["HEAD", "GET"],
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry_strategy, pool_connections=10, pool_maxsize=10)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    def _run_warmup_requests(self) -> None:
        for path in self.warmup_paths:
            try:
                target = path if path.startswith(("http://", "https://")) else f"{self.base_url}{path}"
                r = self.session.get(target, timeout=self.timeout_seconds, allow_redirects=True)
                if r.status_code < 400:
                    break
            except requests.RequestException:
                continue

    def _ensure_warmup(self) -> None:
        if self._warmed_up:
            return
        self._warmed_up = True
        self._run_warmup_requests()

    def rewarm_session(self, cooldown_seconds: float = 0.0) -> None:
        """Reset cookies and warm up a fresh session after WAF throttling (bounded)."""
        if not self._allow_rewarm or self._rewarm_count >= self._max_rewarms:
            return
        self._rewarm_count += 1
        if cooldown_seconds > 0:
            time.sleep(cooldown_seconds)
        try:
            self.session.cookies.clear()
        except Exception:
            pass
        self._run_warmup_requests()

    def _polite_sleep(self) -> None:
        if self.delay_seconds <= 0:
            return
        elapsed = time.monotonic() - self._last_request_ts
        if elapsed < self.delay_seconds:
            time.sleep(self.delay_seconds - elapsed)
        self._last_request_ts = time.monotonic()

    def _fetch_with_playwright(self, url: str) -> Optional[str]:
        if not self.enable_playwright_fallback:
            return None
        try:
            from playwright.sync_api import sync_playwright  # type: ignore
        except ImportError:
            logger.debug("Playwright not installed; skipping JS render fallback for %s", url)
            return None

        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                try:
                    page = browser.new_page(user_agent=self.DEFAULT_HEADERS["User-Agent"])
                    page.goto(url, wait_until="networkidle", timeout=int(self.timeout_seconds * 1000))
                    return page.content()
                finally:
                    browser.close()
        except Exception as exc:
            logger.warning("Playwright fallback failed for %s: %s", url, exc)
            return None

    def fetch(self, url: str, allow_js_fallback: bool = True) -> FetchResult:
        if not is_allowed_host(url, allowed_hosts=self.allowed_hosts, allowed_suffixes=self.allowed_suffixes):
            return FetchResult(
                url=url,
                final_url=url,
                status_code=0,
                content_type="",
                is_pdf=False,
                is_js_rendered=False,
                error=f"Blocked non-official host: {url}",
            )

        self._ensure_warmup()
        self._polite_sleep()
        try:
            resp = self.session.get(url, timeout=self.timeout_seconds, allow_redirects=True)
        except requests.RequestException as exc:
            return FetchResult(
                url=url,
                final_url=url,
                status_code=0,
                content_type="",
                is_pdf=False,
                is_js_rendered=False,
                error=f"Request failure: {exc}",
            )

        final_url = str(resp.url or url)
        if not is_allowed_host(final_url, allowed_hosts=self.allowed_hosts, allowed_suffixes=self.allowed_suffixes):
            return FetchResult(
                url=url,
                final_url=final_url,
                status_code=resp.status_code,
                content_type="",
                is_pdf=False,
                is_js_rendered=False,
                error=f"Redirected to non-official host: {final_url}",
            )

        if resp.status_code in {403, 500, 502, 503, 504}:
            parsed_url = urlparse(final_url)
            if (
                parsed_url.hostname
                and "canarabank" in parsed_url.hostname
                and not parsed_url.path.startswith(("/pages/", "/documents/"))
                and parsed_url.path not in {"", "/"}
            ):
                alt_url = parsed_url._replace(path=f"/pages{parsed_url.path}").geturl()
                try:
                    self._polite_sleep()
                    alt_resp = self.session.get(alt_url, timeout=self.timeout_seconds, allow_redirects=True)
                    if alt_resp.status_code < 400:
                        resp = alt_resp
                        final_url = str(alt_resp.url or alt_url)
                except requests.RequestException:
                    pass

        if resp.status_code >= 400:
            return FetchResult(
                url=url,
                final_url=final_url,
                status_code=resp.status_code,
                content_type=resp.headers.get("Content-Type", ""),
                is_pdf=False,
                is_js_rendered=False,
                error=f"HTTP {resp.status_code}",
            )

        content_type = resp.headers.get("Content-Type", "").lower()
        raw_bytes = resp.content or b""
        is_pdf = (
            "application/pdf" in content_type
            or raw_bytes[:5] == b"%PDF-"
            or final_url.lower().split("?")[0].endswith(".pdf")
        )

        if is_pdf:
            return FetchResult(
                url=url,
                final_url=final_url,
                status_code=resp.status_code,
                content_type=content_type,
                is_pdf=True,
                is_js_rendered=False,
                raw_bytes=raw_bytes,
            )

        resp.encoding = resp.encoding or resp.apparent_encoding or "utf-8"
        html = resp.text
        js_rendered = False

        if allow_js_fallback and is_js_rendered_shell(html):
            rendered = self._fetch_with_playwright(final_url)
            if rendered and not is_js_rendered_shell(rendered):
                html = rendered
                js_rendered = True

        if is_captcha_challenge(html) and self.captcha_retry_seconds > 0:
            for attempt in range(1, max(1, self.max_captcha_retries) + 1):
                self.rewarm_session(cooldown_seconds=min(self.captcha_retry_seconds, 2.0) * attempt)
                if not self._allow_rewarm:
                    time.sleep(self.captcha_retry_seconds)
                try:
                    retry_resp = self.session.get(url, timeout=self.timeout_seconds, allow_redirects=True)
                    retry_html = retry_resp.text if retry_resp.status_code < 400 else ""
                    if retry_html and not is_captcha_challenge(retry_html):
                        html = retry_html
                        final_url = str(retry_resp.url or url)
                        break
                except requests.RequestException:
                    pass

        if is_captcha_challenge(html):
            return FetchResult(
                url=url,
                final_url=final_url,
                status_code=resp.status_code,
                content_type=content_type,
                is_pdf=False,
                is_js_rendered=False,
                error="WAF reCAPTCHA challenge returned instead of page HTML",
            )

        return FetchResult(
            url=url,
            final_url=final_url,
            status_code=resp.status_code,
            content_type=content_type,
            is_pdf=False,
            is_js_rendered=js_rendered,
            text=html,
            raw_bytes=raw_bytes,
        )
