"""Browser cookie export for yt-dlp."""

from __future__ import annotations

import configparser
import datetime as dt
import os
from pathlib import Path

DEFAULT_DOMAINS = ("youtube.com", "google.com")

# Cookies whose presence indicates a logged-in YouTube session.
LOGIN_COOKIES = ("LOGIN_INFO", "SID", "__Secure-3PSID", "SAPISID")


# Firefox rebrands: name -> directory holding profiles.ini and
# "<hash>.<profilename>" profile directories.  yt-dlp reads these as
# firefox given the profile directory.
FIREFOX_FORKS = {
    "waterfox": "~/.waterfox",
}


def _profile_names(root: Path) -> dict[str, Path]:
    """Profile Name -> directory from root/profiles.ini (existing ones only)."""
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(root / "profiles.ini")
    out = {}
    for sec in ini.sections():
        if sec.startswith("Profile") and "Name" in ini[sec] and "Path" in ini[sec]:
            rel = ini[sec].get("IsRelative", "1") == "1"
            path = root / ini[sec]["Path"] if rel else Path(ini[sec]["Path"])
            if path.is_dir():
                out[ini[sec]["Name"]] = path
    return out


def firefox_profile_dir(root: Path, profile: str | None = None) -> Path:
    """Find a profile directory under a Firefox-style root.

    profile may be a path, a name from profiles.ini, the "<name>" part
    of a "<hash>.<name>" directory or a directory name.  Without a
    profile, the one with the most recently written cookies is used.
    """
    root = Path(root).expanduser()
    if profile and os.sep in profile:
        return Path(profile).expanduser()
    if profile:
        named = _profile_names(root)
        if profile in named:
            return named[profile]
        matches = [d for d in root.glob(f"*.{profile}") if d.is_dir()]
        if (root / profile).is_dir():
            matches = [root / profile]
        if len(matches) == 1:
            return matches[0]
        known = sorted(set(named) | {d.name.partition(".")[2] for d in root.glob("*.*") if d.is_dir()})
        what = "ambiguous" if matches else "unknown"
        raise FileNotFoundError(f"{what} profile {profile!r} in {root}; known: {', '.join(known)}")
    dbs = sorted(root.glob("*/cookies.sqlite"), key=lambda p: p.stat().st_mtime)
    if not dbs:
        raise FileNotFoundError(f"no profile with cookies in {root}")
    return dbs[-1].parent


def resolve_browser(browser: str, profile: str | None = None) -> tuple[str, str | None]:
    """Map a browser name and profile to what yt-dlp understands.

    Firefox rebrands become ("firefox", <profile directory>).
    """
    name = browser.lower()
    if name in FIREFOX_FORKS:
        return "firefox", str(firefox_profile_dir(Path(FIREFOX_FORKS[name]), profile))
    return name, profile


def _domain_match(cookie_domain: str, domains) -> bool:
    d = cookie_domain.lstrip(".").lower()
    return any(d == x or d.endswith("." + x) for x in domains)


def extract(browser: str, profile: str | None = None, domains=DEFAULT_DOMAINS,
            keyring: str | None = None, container: str | None = None):
    """Extract cookies from a browser, keeping only those for domains.

    browser may also be a Firefox rebrand listed in FIREFOX_FORKS.
    """
    from yt_dlp.cookies import YoutubeDLCookieJar, extract_cookies_from_browser

    browser, profile = resolve_browser(browser, profile)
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
