"""What the shell can complete from the config, the pipelines and the browsers.

Each completer is the ``shell_complete`` of a parameter in ``cli``.  They run
while a command line is being typed, so whatever goes wrong they say nothing.
"""

from __future__ import annotations

import inspect
import os
from functools import wraps
from pathlib import Path

from click.shell_completion import CompletionItem

from . import pipeline as pipeline_mod
from .actions import ACTIONS, KIND_ALIASES
from .config import Config
from .cookies import FIREFOX_FORKS, _profile_names

# What yt-dlp reads, listed here as importing it takes too long.
BROWSERS = ("brave", "chrome", "chromium", "edge", "firefox", "opera", "safari", "vivaldi", "whale")
FIREFOX_ROOTS = ("~/.mozilla/firefox", "${XDG_CONFIG_HOME}/mozilla/firefox")


def completer(find):
    """Make a ``shell_complete`` of ``find(config, ctx)``, giving (value, help) pairs."""

    @wraps(find)
    def shell_complete(ctx, param, incomplete):
        try:
            state = ctx.obj  # the option callbacks put --config there
            config = state.config if state else Config.load()
            found = {str(v): h for v, h in find(config, ctx)}
        except Exception:  # a traceback would garble the command line being typed
            return []
        given = ctx.params.get(param.name) or () if param.multiple or param.nargs == -1 else ()
        return [CompletionItem(v, help=h and " ".join(str(h).split())) for v, h in sorted(found.items())
                if v.startswith(incomplete) and v not in given
                and not any(c.isspace() for c in v)]  # which bash would split

    return shell_complete


def complete_file(ctx, param, incomplete):
    return [CompletionItem(incomplete, type="file")]


def complete_dir(ctx, param, incomplete):
    return [CompletionItem(incomplete, type="dir")]


def _where(lib: dict) -> str:
    host = f"{lib['host']}:" if lib.get("host") else ""
    return f"{lib.get('type', '?')} {host}{lib.get('path', '?')}"


@completer
def complete_library(config, ctx):
    return [(n, _where(lib)) for n, lib in config.libraries.items()]


@completer
def complete_shared_library(config, ctx):
    """Libraries with a group, as `admin setup-library` needs."""
    return [(n, _where(lib)) for n, lib in config.libraries.items() if lib.get("group")]


@completer
def complete_host(config, ctx):
    """Hosts of the libraries."""
    hosts: dict[str, list[str]] = {}
    for n, lib in config.libraries.items():
        if lib.get("host"):
            hosts.setdefault(lib["host"], []).append(n)
    return [(h, f"has {', '.join(names)}") for h, names in hosts.items()]


def _kinds():
    return {*KIND_ALIASES.values(), "series"}


@completer
def complete_kind(config, ctx):
    return [(k, None) for k in _kinds()]


@completer
def complete_kind_or_pipeline(config, ctx):
    pipes = pipeline_mod.pipelines(config)
    return [*((k, None) for k in _kinds()), *((n, p.help) for n, p in pipes.items())]


@completer
def complete_step_option(config, ctx):
    """STEP.KEY=VALUE, with the value if there are few to choose from."""
    pipe = pipeline_mod.pipelines(config).get(ctx.info_name)  # None for `auto`
    known = {"transfer.library": config.libraries, "classify.kind": _kinds()}
    for step in pipe.steps if pipe else ACTIONS:
        for key, p in inspect.signature(ACTIONS[step]).parameters.items():
            if key in ("items", "ctx"):
                continue
            name = f"{step}.{key}"
            values = ("true", "false") if str(p.annotation).startswith("bool") else known.get(name, ("",))
            yield from ((f"{name}={v}", None) for v in values)


@completer
def complete_language(config, ctx):
    from babelfish import Language, language_converters

    langs = {c: Language.fromalpha2(c).name for c in language_converters["alpha2"].codes}
    mine = [*config["subtitles"].get("langs", []), *config["download"].get("sub_langs", [])]
    return [*langs.items(), *((c, langs.get(c, "in the config")) for c in mine)]


@completer
def complete_browser(config, ctx):
    return [(b, None) for b in (*BROWSERS, *FIREFOX_FORKS)]


@completer
def complete_profile(config, ctx):
    """Profile directories of a Firefox or a rebrand of it."""
    browser = (ctx.params.get("browser") or config["cookies"].get("browser") or "").lower()
    roots = FIREFOX_ROOTS if browser == "firefox" else [FIREFOX_FORKS[browser]]
    base = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    for root in roots:
        root = Path(root.replace("${XDG_CONFIG_HOME}", base)).expanduser()
        yield from ((d.name, name) for name, d in _profile_names(root).items() if d.parent == root)


@completer
def complete_domain(config, ctx):
    return [(d, None) for d in config["cookies"].get("domains", [])]


@completer
def complete_push(config, ctx):
    return [(d, None) for d in config["cookies"].get("push", [])]
