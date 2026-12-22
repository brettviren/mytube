"""Layered configuration.

Order, last wins: built-in defaults, environment variables, the config
file, then command line options.  The config file is the one given on
the command line, else ``$MYTUBE_CONFIG``, else
``$XDG_CONFIG_HOME/mytube/config.toml``.

Environment variables of the form ``MYTUBE_<SECTION>_<KEY>`` set a
scalar ``key`` in ``[section]``, e.g. ``MYTUBE_DOWNLOAD_DIR``.
"""

from __future__ import annotations

import copy
import os
import shlex
import subprocess
import tomllib
from pathlib import Path

from .media import LIBRARY_TYPE
from .transfer import Dest


def xdg_dir(kind: str, environ=os.environ) -> Path:
    env, default = {
        "config": ("XDG_CONFIG_HOME", "~/.config"),
        "cache": ("XDG_CACHE_HOME", "~/.cache"),
        "state": ("XDG_STATE_HOME", "~/.local/state"),
    }[kind]
    return Path(environ.get(env) or os.path.expanduser(default)) / "mytube"


DEFAULTS: dict = {
    "download": {
        "dir": ".",
        "cookies": str(xdg_dir("config") / "cookies.txt"),
        "template": "%(channel,uploader|Unknown)s/%(title)s [%(id)s].%(ext)s",
        "format": "",
        "sub_langs": ["en"],
        "auto_subs": True,
        "sub_format": "srt",
    },
    "subtitles": {
        "langs": ["en"],
        "providers": [],
        "hearing_impaired": False,
        "provider_configs": {},
    },
    "naming": {
        "lookup": True,
        "ids": False,
        "video": "{date:%Y}/{date:%Y-%m-%d} {title}",
    },
    "cookies": {
        "browser": "firefox",
        "profile": "",
        "domains": ["youtube.com", "google.com"],
        "push": [],
    },
    "transfer": {
        "move": False,
        "rsync_args": [],
    },
    "remote": {
        "command": "mytube",
    },
    "libraries": {},
    "pipelines": {},
}

EXAMPLE = """\
# mytube configuration.  See `mytube admin config` for effective values.

[download]
dir = "~/Downloads/mytube"
# cookies = "~/.config/mytube/cookies.txt"   # made by `mytube admin cookies`
# template = "%(channel,uploader|Unknown)s/%(title)s [%(id)s].%(ext)s"
sub_langs = ["en"]

[subtitles]
langs = ["en"]
# providers = ["opensubtitlescom", "podnapisi"]
# [subtitles.provider_configs.opensubtitlescom]
# username = "me"
# password = "secret"          # or, instead of a plain password:
# passname = "opensubtitles"     # runs `<passcommand> <passname>`, uses first line
# passcommand = "pass"           # the default; may include arguments

[naming]
lookup = true            # canonical titles from TMDb / TVMaze via mnamer
video = "{date:%Y}/{date:%Y-%m-%d} {title}"

[cookies]
browser = "firefox"
# push = ["jellyfin:/home/me/.config/mytube/cookies.txt"]

# Libraries: `path` is a directory on `host`.  When mytube runs on `host`
# (its hostname matches, ignoring any domain) or `host` is unset, `path`
# is local; otherwise it is reached with rsync over ssh as your own user,
# so the same config works on every machine.  `type` is one of movies,
# series, videos, music.  The first library of a type is the default for
# that type unless one sets `default = true`.  With `group`, copies get
# that group and group write (`chmod`, default "D2775,F664") so Jellyfin
# can delete them; prepare the server once with
# `mytube admin setup-library <name> --apply`.
[libraries.movies]
type = "movies"
host = "jellyfin"
path = "/srv/media/movies"
group = "jellyfin"

[libraries.series]
type = "series"
host = "jellyfin"
path = "/srv/media/series"
group = "jellyfin"

[libraries.home]
type = "videos"
host = "jellyfin"
path = "/srv/media/home-videos"
group = "jellyfin"

[libraries.youtube]
type = "videos"
host = "jellyfin"
path = "/srv/media/youtube"
group = "jellyfin"

# Pipelines: override built-in step options or define new pipelines.
[pipelines.youtube.transfer]
library = "youtube"

[pipelines.video.transfer]
library = "home"

# [pipelines.grab]
# help = "Download on the server straight into the youtube library"
# steps = ["download", "transfer"]
# transfer = { library = "youtube", move = true }
"""


def deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _env_layer(environ) -> dict:
    layer: dict = {}
    for name, value in environ.items():
        if not name.startswith("MYTUBE_") or name == "MYTUBE_CONFIG":
            continue
        rest = name[len("MYTUBE_"):].lower()
        for section in DEFAULTS:
            if rest.startswith(section + "_"):
                key = rest[len(section) + 1:]
                layer.setdefault(section, {})[key] = parse_value(value)
                break
    return layer


DEFAULT_PASSCOMMAND = "pass"


class SecretError(ValueError):
    pass


def lookup_password(passname: str, passcommand: str = DEFAULT_PASSCOMMAND) -> str:
    """Run ``<passcommand> <passname>`` and return the first line of output."""
    argv = shlex.split(passcommand) + [passname]
    try:
        res = subprocess.run(argv, capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as err:
        detail = getattr(err, "stderr", "") or str(err)
        raise SecretError(f"{shlex.join(argv)} failed: {detail.strip()}") from None
    lines = res.stdout.splitlines()
    if not lines or not lines[0]:
        raise SecretError(f"{shlex.join(argv)} gave no password")
    return lines[0]


def resolve_secrets(table: dict) -> dict:
    """Copy of table with each ``passname`` turned into a ``password``.

    Applies recursively to sub-tables.  A table's ``password`` wins over
    its ``passname``; ``passcommand`` (default ``pass``) names the
    command run.  The passname and passcommand keys are removed.
    """
    out = {}
    for k, v in table.items():
        if k in ("passname", "passcommand"):
            continue
        out[k] = resolve_secrets(v) if isinstance(v, dict) else v
    if table.get("passname") and not table.get("password"):
        out["password"] = lookup_password(table["passname"],
                                          table.get("passcommand") or DEFAULT_PASSCOMMAND)
    return out


def redact(data):
    """Copy of config data with passwords hidden, for display."""
    if isinstance(data, dict):
        return {k: "********" if k == "password" and v else redact(v) for k, v in data.items()}
    if isinstance(data, list):
        return [redact(v) for v in data]
    return data


def parse_value(text: str):
    """Parse a TOML literal, falling back to the raw string."""
    try:
        return tomllib.loads(f"v = {text}")["v"]
    except tomllib.TOMLDecodeError:
        return text


def default_path(environ=os.environ) -> Path:
    if environ.get("MYTUBE_CONFIG"):
        return Path(environ["MYTUBE_CONFIG"]).expanduser()
    return xdg_dir("config", environ) / "config.toml"


class Config:
    """Effective configuration with helpers for libraries and pipelines."""

    def __init__(self, data: dict, path: Path | None = None):
        self.data = data
        self.path = path

    @classmethod
    def load(cls, path: str | Path | None = None, environ=os.environ,
             overrides: dict | None = None) -> "Config":
        data = deep_merge(DEFAULTS, _env_layer(environ))
        cfg_path = Path(path).expanduser() if path else default_path(environ)
        if cfg_path.exists():
            with open(cfg_path, "rb") as fp:
                data = deep_merge(data, tomllib.load(fp))
        elif path:
            raise FileNotFoundError(f"config file not found: {cfg_path}")
        if overrides:
            data = deep_merge(data, overrides)
        return cls(data, cfg_path if cfg_path.exists() else None)

    def __getitem__(self, section: str) -> dict:
        return self.data.get(section, {})

    def path_value(self, section: str, key: str) -> Path | None:
        val = self[section].get(key)
        return Path(os.path.expanduser(val)) if val else None

    @property
    def libraries(self) -> dict[str, dict]:
        return self.data.get("libraries", {})

    def library(self, name: str) -> dict:
        try:
            lib = self.libraries[name]
        except KeyError:
            known = ", ".join(self.libraries) or "none configured"
            raise KeyError(f"unknown library {name!r} (known: {known})") from None
        if "dest" in lib:
            raise KeyError(f"library {name!r} uses obsolete 'dest'; set 'host' and 'path' instead")
        if "path" not in lib:
            raise KeyError(f"library {name!r} has no path")
        return lib

    def library_dest(self, name: str) -> Dest:
        """Where a library lives: local, or remote when its host is another machine."""
        lib = self.library(name)
        return Dest.at(lib.get("host"), lib["path"])

    def library_for(self, kind: str) -> str:
        """Name of the default library for an item kind."""
        libtype = LIBRARY_TYPE.get(kind, kind)
        matches = [n for n, lib in self.libraries.items() if lib.get("type") == libtype]
        if not matches:
            raise KeyError(f"no library of type {libtype!r} configured")
        for n in matches:
            if self.libraries[n].get("default"):
                return n
        return matches[0]
