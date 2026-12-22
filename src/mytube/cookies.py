"""Browser cookie export for yt-dlp."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

DEFAULT_DOMAINS = ("youtube.com", "google.com")

# Cookies whose presence indicates a logged-in YouTube session.
LOGIN_COOKIES = ("LOGIN_INFO", "SID", "__Secure-3PSID", "SAPISID")


def _domain_match(cookie_domain: str, domains) -> bool:
    d = cookie_domain.lstrip(".").lower()
    return any(d == x or d.endswith("." + x) for x in domains)


def extract(browser: str, profile: str | None = None, domains=DEFAULT_DOMAINS,
            keyring: str | None = None, container: str | None = None):
    """Extract cookies from a browser, keeping only those for domains."""
    from yt_dlp.cookies import YoutubeDLCookieJar, extract_cookies_from_browser

    jar = extract_cookies_from_browser(browser, profile, keyring=keyring, container=container)
    out = YoutubeDLCookieJar()
    for c in jar:
        if not domains or _domain_match(c.domain, domains):
            out.set_cookie(c)
    return out


def save(jar, path: Path) -> Path:
    """Write a Netscape cookies file readable only by the owner."""
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.close(fd)
    jar.save(str(path), ignore_discard=True, ignore_expires=True)
    os.chmod(path, 0o600)
    return path


def load(path: Path):
    from yt_dlp.cookies import YoutubeDLCookieJar

    jar = YoutubeDLCookieJar(str(Path(path).expanduser()))
    jar.load(ignore_discard=True, ignore_expires=True)
    return jar


def summarize(jar) -> dict:
    """Count, login status and earliest expiry of login cookies."""
    now = dt.datetime.now().timestamp()
    cookies = list(jar)
    login = [c for c in cookies if c.name in LOGIN_COOKIES]
    expiries = [c.expires for c in login if c.expires]
    return {
        "count": len(cookies),
        "domains": sorted({c.domain.lstrip(".") for c in cookies}),
        "logged_in": bool(login),
        "expired": [c.name for c in login if c.expires and c.expires < now],
        "expires": dt.datetime.fromtimestamp(min(expiries)) if expiries else None,
    }
