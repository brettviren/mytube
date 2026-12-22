"""Atomic actions.

Each action takes a list of Items and a Context plus keyword options
and returns the (possibly new) list of Items.  Actions are registered
by name in ACTIONS so pipelines can refer to them as steps.  Options
not given fall back to the configuration.  With ``ctx.dry_run`` an
action reports what it would do and updates items as if it had.
"""

from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable

from . import classify as classify_mod
from . import download as download_mod
from . import lookup as lookup_mod
from . import naming
from . import subtitles as subtitles_mod
from . import transfer as transfer_mod
from .config import Config, SecretError, resolve_secrets
from .media import Item

ACTIONS: dict[str, Callable] = {}

KIND_ALIASES = {
    "movie": "movie", "movies": "movie", "film": "movie",
    "episode": "episode", "episodes": "episode", "series": "episode",
    "tv": "episode", "show": "episode", "tvshows": "episode",
    "video": "video", "videos": "video", "home": "video", "homevideos": "video",
    "audio": "audio", "music": "audio",
}


def normalize_kind(kind: str | None) -> str | None:
    if kind is None:
        return None
    try:
        return KIND_ALIASES[kind.lower()]
    except KeyError:
        raise ValueError(f"unknown kind {kind!r}") from None


def _stderr(msg: str) -> None:
    print(msg, file=sys.stderr)


@dataclass
class Context:
    """Runtime environment shared by actions."""

    config: Config = field(default_factory=lambda: Config.load())
    dry_run: bool = False
    interactive: bool = True
    say: Callable[[str], None] = _stderr
    ask: Callable[[str, str], str] | None = None

    def prompt(self, text: str, default: str = "") -> str:
        """Ask the user, or return default when not interactive."""
        if self.dry_run or not self.interactive or self.ask is None:
            return default
        return self.ask(text, default)

    def act(self, msg: str) -> None:
        """Report an action that is (or with dry-run would be) taken."""
        self.say(("[dry-run] " if self.dry_run else "") + msg)

    def warn(self, msg: str) -> None:
        self.say("warning: " + msg)


def action(fn: Callable) -> Callable:
    ACTIONS[fn.__name__.rstrip("_")] = fn
    return fn


def _pick(value, section: dict, key: str):
    return section.get(key) if value is None else value


# --- download -------------------------------------------------------------

@action
def download(items: list[Item], ctx: Context, dir: str | None = None,
             cookies: str | None = None, template: str | None = None,
             format: str | None = None, sub_langs: list[str] | None = None,
             auto_subs: bool | None = None, sub_format: str | None = None) -> list[Item]:
    """Download URL items with yt-dlp, including subtitles."""
    cfg = ctx.config["download"]
    directory = Path(_pick(dir, cfg, "dir") or ".").expanduser().resolve()
    cookie_spec = _pick(cookies, cfg, "cookies")
    cookie_path = Path(cookie_spec).expanduser() if cookie_spec else None
    if cookie_path and not cookie_path.exists():
        ctx.warn(f"cookies file {cookie_path} missing; see `mytube admin cookies`")
        cookie_path = None
    opts = download_mod.ydl_options(
        directory,
        template=_pick(template, cfg, "template") or download_mod.DEFAULT_TEMPLATE,
        cookies=cookie_path,
        fmt=_pick(format, cfg, "format") or None,
        sub_langs=_pick(sub_langs, cfg, "sub_langs") or [],
        auto_subs=bool(_pick(auto_subs, cfg, "auto_subs")),
        sub_format=_pick(sub_format, cfg, "sub_format") or "",
    )
    out = []
    for it in items:
        if not it.url:
            out.append(it)
            continue
        ctx.act(f"download {it.url} into {directory}")
        try:
            results = download_mod.download(it.url, opts, dry_run=ctx.dry_run)
        except Exception as err:
            ctx.warn(f"download failed for {it.url}: {err}")
            continue
        for res in results:
            try:
                rel = PurePosixPath(res.path.relative_to(directory).as_posix())
            except ValueError:
                rel = PurePosixPath(res.path.name)
            new = Item(source=it.source, url=res.url, path=res.path, root=directory,
                       kind="video", info=res.info, relpath=rel, sidecars=res.sidecars)
            ctx.say(f"  -> {res.path}" + "".join(f"\n     + {s.name}" for s in res.sidecars))
            out.append(new)
    return out


# --- classify -------------------------------------------------------------

@action
def classify(items: list[Item], ctx: Context, kind: str | None = None,
             probe: bool = True) -> list[Item]:
    """Determine the kind of each file (movie, episode, video, audio)."""
    forced = normalize_kind(kind)
    for it in items:
        if it.path is None:
            continue
        if forced:
            if it.kind != forced or not it.info:
                it.info = (classify_mod.guess(it.path, it.root, forced)
                           if forced in ("movie", "episode") else {"title": it.path.stem})
            it.kind = forced
        elif it.kind is None:
            it.kind, it.info = classify_mod.classify(it.path, it.root, use_probe=probe)
    return items


def describe(it: Item) -> str:
    """One-line summary of what is known about an item."""
    info = it.info
    if it.kind == "movie":
        detail = naming._with_year(info.get("title", "?"), info.get("year"))
    elif it.kind == "episode":
        detail = f"{info.get('title', '?')} {naming.episode_code(info)}"
    else:
        detail = info.get("title", "")
    return f"{it.kind or '?':8s} {detail}"


# --- name -----------------------------------------------------------------

def _lookup(it: Item) -> None:
    info = it.info
    if it.kind == "movie" and info.get("title"):
        found = lookup_mod.movie(info["title"], info.get("year"))
    elif it.kind == "episode" and info.get("title") and naming._episodes(info):
        season = info.get("season", 1)
        found = lookup_mod.episode(info["title"], season if isinstance(season, int) else season[0],
                                   naming._episodes(info)[0])
    else:
        found = None
    if found:
        info.update({k: v for k, v in found.items() if v})


@action
def name(items: list[Item], ctx: Context, lookup: bool | None = None,
         ids: bool | None = None, title: str | None = None,
         template: str | None = None, date: str | None = None,
         force: bool = False) -> list[Item]:
    """Determine a Jellyfin library path for each item."""
    import datetime as dt

    cfg = ctx.config["naming"]
    lookup = _pick(lookup, cfg, "lookup")
    ids = _pick(ids, cfg, "ids")
    template = _pick(template, cfg, "video") or naming.DEFAULT_VIDEO_TEMPLATE
    taken: set[PurePosixPath] = set()
    for it in items:
        if it.path is None or (it.relpath is not None and not force):
            if it.relpath is not None:
                taken.add(it.relpath)
            continue
        ext = it.path.suffix.lower()
        if it.kind == "movie":
            if lookup:
                _lookup(it)
            rel = naming.movie_relpath(it.info, ext, ids=ids)
        elif it.kind == "episode":
            if lookup:
                _lookup(it)
            rel = naming.episode_relpath(it.info, ext)
        elif it.kind == "video":
            when = dt.date.fromisoformat(date) if date else naming.video_date(it.path, it.info.get("probe"))
            default = title or naming.suggest_title(it.path, it.info) or "Untitled"
            text = title or ctx.prompt(f"Title for {it.path.name} ({when})", default)
            it.info.update(title=text, date=str(when))
            rel = naming.video_relpath(text, when, ext, template)
        else:
            ctx.warn(f"cannot name {it.kind} file {it.path}")
            continue
        n = 2
        base = rel
        while rel in taken:
            rel = base.with_name(f"{base.stem} ({n}){base.suffix}")
            n += 1
        taken.add(rel)
        it.relpath = rel
        ctx.say(f"{it.path.name}\n  -> {rel}")
    return items


# --- rename ---------------------------------------------------------------

def _move(src: Path, dst: Path, ctx: Context) -> None:
    if not ctx.dry_run:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(src, dst)


def _prune(start: Path, stop: Path) -> None:
    d = start
    while d != stop and stop in d.parents:
        try:
            d.rmdir()
        except OSError:
            return
        d = d.parent


@action
def rename(items: list[Item], ctx: Context, into: str | None = None,
           prune: bool = True) -> list[Item]:
    """Move each named item (and its sidecars) to <root>/<library path>."""
    for it in items:
        if it.path is None or it.relpath is None:
            continue
        base = Path(into).expanduser().resolve() if into else it.root or it.path.parent
        new = base / it.relpath
        if new == it.path:
            continue
        if new.exists():
            ctx.warn(f"not renaming {it.path}: {new} exists")
            continue
        ctx.act(f"rename {it.path}\n      -> {new}")
        old = it.path
        _move(old, new, ctx)
        sidecars = []
        for sc in it.sidecars:
            sc_new = base / naming.sidecar_relpath(old, it.relpath, sc)
            if sc_new != sc:
                ctx.act(f"rename {sc.name} -> {sc_new.name}")
                _move(sc, sc_new, ctx)
            sidecars.append(sc_new)
        it.path, it.sidecars, it.root = new, sidecars, base
        if prune and not ctx.dry_run:
            _prune(old.parent, base)
    return items


# --- subtitles ------------------------------------------------------------

@action
def subtitles(items: list[Item], ctx: Context, langs: list[str] | None = None,
              providers: list[str] | None = None, skip_existing: bool = True,
              hearing_impaired: bool | None = None) -> list[Item]:
    """Download subtitles for movies and episodes and attach them."""
    cfg = ctx.config["subtitles"]
    langs = _pick(langs, cfg, "langs")
    if langs is None:
        langs = ["en"]
    if not langs:  # langs = [] turns the step off
        return items
    provider_configs = None  # secrets are resolved on first use
    for it in items:
        if it.path is None or it.kind not in ("movie", "episode"):
            continue
        have = set(subtitles_mod.existing(it.path, langs) if it.path.exists() else [])
        have |= {s for s in it.sidecars if any(f".{lang}" in s.name for lang in langs)}
        if skip_existing and have:
            for s in have - set(it.sidecars):
                it.sidecars.append(s)
            ctx.say(f"subtitles present for {it.path.name}")
            continue
        ctx.act(f"search {','.join(langs)} subtitles for {it.path.name}")
        if ctx.dry_run:
            continue
        if provider_configs is None:
            try:
                provider_configs = resolve_secrets(cfg.get("provider_configs") or {})
            except SecretError as err:
                ctx.warn(f"skipping subtitles: {err}")
                return items
        try:
            got = subtitles_mod.fetch(
                it.path, langs, _pick(providers, cfg, "providers") or None,
                provider_configs or None,
                bool(_pick(hearing_impaired, cfg, "hearing_impaired")),
                kind=it.kind, info=it.info, skip_embedded=skip_existing)
        except Exception as err:
            ctx.warn(f"subtitle search failed for {it.path.name}: {err}")
            continue
        if skip_existing and got.embedded and set(got.embedded) >= set(langs):
            ctx.say(f"{','.join(got.embedded)} subtitles embedded in {it.path.name}; "
                    "--force to search anyway")
            continue
        if got.embedded:
            ctx.say(f"{','.join(got.embedded)} subtitles embedded in {it.path.name}")
        for name, problem in got.problems.items():
            ctx.warn(f"{name}: {problem}")
        if not got.files:
            if got.candidates:
                ctx.warn(f"found {got.candidates} subtitles for {it.path.name} "
                         "but none could be downloaded")
            else:
                ctx.warn(f"no subtitles found for {it.path.name}")
            for name, why in got.skipped.items():
                ctx.say(f"  {name} skipped: {why}")
        for s in got.files:
            ctx.say(f"  + {s.name}")
            if s not in it.sidecars:
                it.sidecars.append(s)
    return items


# --- transfer -------------------------------------------------------------

def default_relpath(it: Item) -> PurePosixPath:
    """Library path for an item not named in this run.

    Movies and episodes get their canonical layout (derived from the
    current name, without lookup); anything else keeps its file name.
    """
    ext = it.path.suffix.lower()
    if it.kind == "movie" and it.info.get("title"):
        return naming.movie_relpath(it.info, ext)
    if it.kind == "episode" and it.info.get("title"):
        return naming.episode_relpath(it.info, ext)
    return PurePosixPath(it.path.name)


@action
def transfer(items: list[Item], ctx: Context, library: str | None = None,
             dest: str | None = None, move: bool | None = None,
             rsync_args: list[str] | None = None, group: str | None = None,
             chmod: str | None = None) -> list[Item]:
    """Copy items and sidecars into their library (local or over ssh).

    A library's ``group`` (and optional ``chmod``) make the copies
    group-owned and group-writable, so a server process in that group
    (Jellyfin) can delete them.  Each item goes to ``library``, else the
    item's own library, else the default library for its kind.  With
    move, a local destination on the same filesystem is reached by a
    rename rather than a copy.
    """
    cfg = ctx.config["transfer"]
    move = bool(_pick(move, cfg, "move"))
    extra = _pick(rsync_args, cfg, "rsync_args") or []
    made: dict[tuple[str | None, str], list[str]] = {}
    for it in items:
        if it.path is None or it.kind in (None, "unknown", "subtitle"):
            continue
        try:
            lib = {}
            if dest:
                top = transfer_mod.Dest.parse(dest)
            else:
                name = library or it.library or ctx.config.library_for(it.kind)
                lib = ctx.config.library(name)
                top = ctx.config.library_dest(name)
        except KeyError as err:
            ctx.warn(f"not transferring {it.path.name}: {err.args[0]}")
            continue
        grp = group or lib.get("group")
        mode = chmod or lib.get("chmod")
        args = extra + transfer_mod.sharing_args(grp, mode)
        rel = it.relpath or default_relpath(it)
        files = [(it.path, rel)] + [(sc, naming.sidecar_relpath(it.path, rel, sc)) for sc in it.sidecars]
        for src, srel in files:
            target = top.join(srel)
            rename = (move and top.host is None
                      and transfer_mod.can_rename(src, Path(target.path), mode))
            ctx.act(f"{'move' if rename else 'transfer'} {src.name} -> {target}")
            try:
                if rename and not ctx.dry_run:
                    rename = transfer_mod.local_move(src, Path(target.path), grp, mode)
                if not rename:
                    transfer_mod.copy([src], target, move, args, into=False, dry_run=ctx.dry_run)
            except Exception as err:
                ctx.warn(f"transfer failed: {err}")
                break
        if grp:
            dirs = made.setdefault((top.host, grp), [])
            dirs += [d for d in transfer_mod.parent_dirs(top, rel) if d not in dirs]
        it.info["dest"] = str(top.join(rel))
    for (host, grp), dirs in made.items():
        if not dirs:
            continue
        ctx.act(f"give group {grp} write access to {len(dirs)} director{'y' if len(dirs) == 1 else 'ies'}"
                + (f" on {host}" if host else ""))
        try:
            transfer_mod.fix_dirs(host, dirs, grp, dry_run=ctx.dry_run)
        except Exception as err:
            ctx.warn(f"fixing directory permissions failed: {err}")
    return items
