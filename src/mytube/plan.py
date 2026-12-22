"""Plan files: write down what would happen, edit it, then apply it.

A plan is a TOML file with one ``[[item]]`` table per media file giving
its ``source``, ``kind``, destination ``library`` and ``name`` (the path
inside the library).  Applying a plan fetches subtitles if asked and
transfers each file straight from its source to its library, so nothing
is renamed in place.
"""

from __future__ import annotations

import datetime as dt
import json
import tomllib
from pathlib import Path, PurePosixPath

from guessit import guessit

from . import actions, pipeline
from .actions import Context, describe
from .media import Item
from .transfer import local_hostname

PLAN_KINDS = ("movie", "episode", "video", "skip")


class PlanError(ValueError):
    """A plan that cannot be applied; args[0] lists the problems."""


def _library(ctx: Context, it: Item) -> str | None:
    """Library for an item, as the pipeline auto-detection would choose."""
    key = "youtube" if it.info.get("youtube_id") else pipeline.KIND_PIPELINE.get(it.kind or "")
    pipe = pipeline.pipelines(ctx.config).get(key)
    lib = pipe.options.get("transfer", {}).get("library") if pipe else None
    try:
        return lib or ctx.config.library_for(it.kind)
    except KeyError:
        return None


def make(items: list[Item], ctx: Context, as_kind: str | None = None,
         lookup: bool | None = None) -> list[dict]:
    """Classify and name items, returning plan entries."""
    files = [it for it in items if it.path is not None]
    actions.classify(files, ctx, kind=as_kind)
    for it in files:
        if it.info.get("youtube_id"):
            it.relpath = PurePosixPath(it.path.name)  # keep yt-dlp's name
    handled = [it for it in files if it.kind in ("movie", "episode", "video")]
    actions.name(handled, ctx, lookup=lookup)
    entries = []
    for it in files:
        lib = _library(ctx, it) if it in handled else None
        e = {"source": str(it.path), "kind": it.kind, "library": lib or "",
             "name": str(it.relpath or ""), "sidecars": [str(s) for s in it.sidecars],
             "note": describe(it).strip()}
        if it not in handled or not it.relpath or not lib:
            e["kind"] = "skip"
            e["note"] += "  (no library for this kind)" if it in handled else f"  ({it.kind} files are not handled)"
        entries.append(e)
    return entries


def _q(value) -> str:
    """A TOML value (JSON strings and lists are valid TOML)."""
    return json.dumps(value, ensure_ascii=False)


def dump(entries: list[dict], move: bool = False, subtitles: list[str] | None = None,
         sources: list[str] | None = None) -> str:
    lines = [
        f"# mytube plan made {dt.date.today()} on {local_hostname()}"
        + (f" from {' '.join(sources)}" if sources else ""),
        "#",
        "# Edit each [[item]]: kind (movie, episode, video, or skip to leave the",
        "# file alone), library (see `mytube admin libraries`) and name (path",
        "# inside the library; sidecars such as subtitles follow it).  Then:",
        "#   mytube apply THIS-FILE -n     # check",
        "#   mytube apply THIS-FILE        # do it",
        "",
        "[defaults]",
        f"move = {'true' if move else 'false'}        # false copies and keeps the sources",
        f"subtitles = {_q(list(subtitles or []))}    # e.g. [\"en\"] fetches them for movies and episodes",
        "",
    ]
    for e in entries:
        lines += [
            "[[item]]",
            f"# {e['note']}",
            f"source = {_q(e['source'])}",
            f"kind = {_q(e['kind'])}",
            f"library = {_q(e['library'])}",
            f"name = {_q(e['name'])}",
        ]
        if e["sidecars"]:
            lines.append(f"sidecars = {_q(e['sidecars'])}")
        lines.append("")
    return "\n".join(lines)


def load(path: Path) -> tuple[dict, list[dict]]:
    with open(path, "rb") as fp:
        data = tomllib.load(fp)
    return data.get("defaults", {}), data.get("item", [])


def check(entries: list[dict], ctx: Context) -> list[str]:
    """Problems that would stop the plan from applying cleanly."""
    errors = []
    seen: dict[tuple[str, str], str] = {}
    for n, e in enumerate(entries, 1):
        where = f"item {n} ({Path(e.get('source', '?')).name})"
        kind = e.get("kind")
        if kind not in PLAN_KINDS:
            errors.append(f"{where}: kind {kind!r} is not one of {', '.join(PLAN_KINDS)}")
            continue
        if kind == "skip":
            continue
        src = Path(e.get("source", ""))
        if not src.is_file():
            errors.append(f"{where}: source {src} is not a file")
        for sc in e.get("sidecars", []):
            if not Path(sc).is_file():
                errors.append(f"{where}: sidecar {sc} is not a file")
        try:
            ctx.config.library_dest(e.get("library", ""))
        except KeyError as err:
            errors.append(f"{where}: {err.args[0]}")
        rel = PurePosixPath(e.get("name", ""))
        if not e.get("name") or rel.is_absolute() or ".." in rel.parts:
            errors.append(f"{where}: name must be a relative path inside the library")
        elif rel.suffix.lower() != src.suffix.lower():
            errors.append(f"{where}: name {rel} changes the extension of {src.name}")
        key = (e.get("library", ""), str(rel))
        if key in seen:
            errors.append(f"{where}: same destination as {seen[key]}")
        seen[key] = where
    return errors


def items(entries: list[dict]) -> list[Item]:
    """Items to transfer from checked plan entries."""
    out = []
    for e in entries:
        if e["kind"] == "skip":
            continue
        rel = PurePosixPath(e["name"])
        kind = e["kind"]
        info = dict(guessit(str(rel), {"type": kind})) if kind in ("movie", "episode") else {"title": rel.stem}
        src = Path(e["source"])
        out.append(Item(source=e["source"], path=src, root=src.parent, kind=kind, info=info,
                        relpath=rel, sidecars=[Path(s) for s in e.get("sidecars", [])],
                        library=e["library"]))
    return out


def apply(path: Path, ctx: Context, move: bool | None = None,
          subtitles: list[str] | None = None) -> list[Item]:
    """Check and carry out a plan file."""
    defaults, entries = load(path)
    errors = check(entries, ctx)
    if errors:
        raise PlanError(errors)
    todo = items(entries)
    ctx.say(f"plan {path}: {len(todo)} to transfer, {len(entries) - len(todo)} skipped")
    langs = defaults.get("subtitles", []) if subtitles is None else subtitles
    if langs:
        todo = actions.subtitles(todo, ctx, langs=langs)
    return actions.transfer(todo, ctx, move=defaults.get("move", False) if move is None else move)
