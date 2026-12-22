"""Checks and chores that keep pipelines working."""

from __future__ import annotations

import datetime as dt
import importlib.metadata
import shlex
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import cookies as cookies_mod
from .config import Config
from .transfer import Dest, check_dir, copy, local_hostname, run_on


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
    out = [Check("hostname", True, f"{local_hostname()} (libraries on this host are local)"),
           Check("config file", config.path is not None,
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


_SHARING_PROBE = (
    'stat -c "%G %a" "$1" && id -nG && '
    '{ getfacl -p "$1" 2>/dev/null | grep -c "^default:group:" || true; }'
)


def check_sharing(dest: Dest, group: str) -> list[Check]:
    """Check that a library directory lets group manage what lands in it."""
    res = run_on(dest.host, ["sh", "-c", _SHARING_PROBE, "sh", dest.path],
                 capture_output=True, text=True, timeout=20)
    lines = res.stdout.split("\n")
    if res.returncode != 0 or len(lines) < 3:
        return [Check("  sharing", False, (res.stderr or "probe failed").strip())]
    dir_group, mode = lines[0].split()
    mode = int(mode, 8)
    user_groups = lines[1].split()
    acl = lines[2].strip() not in ("", "0")
    return [
        Check("  group", dir_group == group, f"directory group {dir_group}, want {group}"),
        Check("  group write+setgid", bool(mode & 0o020 and mode & 0o2000), f"mode {mode:o}"),
        Check("  member of group", group in user_groups,
              f"is in {group}" if group in user_groups else
              f"NOT in {group} ({' '.join(user_groups)}); if just added, log in again"
              + (f" and close any ssh master: ssh -O exit {dest.host}" if dest.host else "")),
        Check("  default ACL", True, "present" if acl else
              "absent (optional; mytube fixes directories it creates)"),
    ]


def check_libraries(config: Config) -> list[Check]:
    out = []
    for name, lib in config.libraries.items():
        try:
            dest = config.library_dest(name)
        except KeyError as err:
            out.append(Check(f"library {name}", False, err.args[0]))
            continue
        ok, msg = check_dir(dest)
        if not ok and lib.get("group") and msg.startswith("not writable"):
            msg += f"; see `mytube admin setup-library {name}`"
        out.append(Check(f"library {name}", ok, f"{lib.get('type', '?')} {dest}: {msg}"))
        if ok and lib.get("group"):
            out += check_sharing(dest, lib["group"])
    return out


def setup_script(path: str, group: str) -> str:
    """Shell script (run as root) sharing a library directory with group.

    Existing content gets the group and group write; directories get
    setgid so new entries inherit the group; a default ACL (when
    setfacl exists) keeps new entries group-writable whatever the
    creator's umask.  The invoking sudo user joins the group.
    """
    q = shlex.quote(path)
    g = shlex.quote(group)
    return "\n".join([
        "set -e",
        f"mkdir -p {q}",
        f"chgrp -R {g} {q}",
        f"chmod -R g+rwX {q}",
        f"find {q} -type d -exec chmod g+s {{}} +",
        f"if command -v setfacl >/dev/null; then setfacl -R -m g:{g}:rwX -m d:g:{g}:rwX {q}; "
        f"else echo 'setfacl not found; skipping default ACL' >&2; fi",
        f'if [ -n "$SUDO_USER" ]; then usermod -aG {g} "$SUDO_USER"; fi',
    ])


def setup_command(dest: Dest, group: str) -> list[str]:
    script = setup_script(dest.path, group)
    argv = ["sudo", "sh", "-c", script]
    return ["ssh", "-t", dest.host, shlex.join(argv)] if dest.host else argv


def make_cookies(browser: str, output: Path, profile: str | None = None,
                 domains=cookies_mod.DEFAULT_DOMAINS) -> dict:
    """Export browser cookies to output and return a summary.

    The summary's "source" names the browser and profile read.
    """
    name, prof = cookies_mod.resolve_browser(browser, profile or None)
    jar = cookies_mod.extract(name, prof, domains)
    cookies_mod.save(jar, output)
    info = cookies_mod.summarize(jar)
    info["source"] = f"{browser} {prof}" if prof else browser
    return info


def push_cookies(path: Path, dests: list[str], dry_run: bool = False) -> list[list[str]]:
    """Copy the cookies file to each ``host:path`` (a file path)."""
    cmds = []
    for d in dests:
        cmds.append(copy([path], Dest.parse(d), extra=["--chmod=F600"],
                         into=d.endswith("/"), dry_run=dry_run))
    return cmds
