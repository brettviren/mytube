"""Checks and chores that keep pipelines working."""

from __future__ import annotations

import datetime as dt
import importlib.metadata
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import cookies as cookies_mod
from .config import Config
from .transfer import Dest, check_dir, copy


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


def check_tools() -> list[Check]:
    out = []
    for tool in ("ffprobe", "ffmpeg", "rsync", "ssh"):
        path = shutil.which(tool)
        out.append(Check(f"tool {tool}", bool(path), path or "not found in PATH"))
    js = [t for t in ("deno", "node", "bun", "qjs") if shutil.which(t)]
    out.append(Check("javascript runtime", bool(js),
                     ", ".join(js) if js else "none; yt-dlp needs one (deno) for YouTube"))
    for pkg in ("yt-dlp", "yt-dlp-ejs", "guessit", "subliminal", "mnamer"):
        try:
            out.append(Check(f"package {pkg}", True, importlib.metadata.version(pkg)))
        except importlib.metadata.PackageNotFoundError:
            out.append(Check(f"package {pkg}", False, "not installed"))
    return out


def check_config(config: Config) -> list[Check]:
    out = [Check("config file", config.path is not None,
                 str(config.path) if config.path else "none; see `mytube admin config --init`")]
    for libtype in ("movies", "series", "videos"):
        try:
            out.append(Check(f"default {libtype} library", True, config.library_for(libtype)))
        except KeyError as err:
            out.append(Check(f"default {libtype} library", False, err.args[0]))
    return out


def check_cookies(path: Path | None, max_age_days: int = 30) -> list[Check]:
    if not path:
        return [Check("cookies", False, "no cookies file configured")]
    if not path.exists():
        return [Check("cookies", False, f"{path} missing; run `mytube admin cookies`")]
    try:
        info = cookies_mod.summarize(cookies_mod.load(path))
    except Exception as err:
        return [Check("cookies", False, f"{path} unreadable: {err}")]
    age = dt.datetime.now() - dt.datetime.fromtimestamp(path.stat().st_mtime)
    out = [Check("cookies file", True, f"{path}, {info['count']} cookies, {age.days} days old")]
    if age.days > max_age_days:
        out.append(Check("cookies age", False, f"older than {max_age_days} days; consider refreshing"))
    out.append(Check("cookies login", info["logged_in"] and not info["expired"],
                     "logged in" if info["logged_in"] and not info["expired"]
                     else f"expired: {info['expired']}" if info["expired"] else "no YouTube login cookies"))
    return out


def check_libraries(config: Config) -> list[Check]:
    out = []
    for name, lib in config.libraries.items():
        if "dest" not in lib:
            out.append(Check(f"library {name}", False, "no dest"))
            continue
        ok, msg = check_dir(Dest.parse(lib["dest"]))
        out.append(Check(f"library {name}", ok, f"{lib.get('type', '?')} {lib['dest']}: {msg}"))
    return out


def make_cookies(browser: str, output: Path, profile: str | None = None,
                 domains=cookies_mod.DEFAULT_DOMAINS) -> dict:
    """Export browser cookies to output and return a summary."""
    jar = cookies_mod.extract(browser, profile or None, domains)
    cookies_mod.save(jar, output)
    return cookies_mod.summarize(jar)


def push_cookies(path: Path, dests: list[str], dry_run: bool = False) -> list[list[str]]:
    """Copy the cookies file to each ``host:path`` (a file path)."""
    cmds = []
    for d in dests:
        cmds.append(copy([path], Dest.parse(d), extra=["--chmod=F600"],
                         into=d.endswith("/"), dry_run=dry_run))
    return cmds
