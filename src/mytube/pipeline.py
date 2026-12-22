"""Pipelines: named sequences of atomic actions.

A pipeline is a list of step names (keys of ``actions.ACTIONS``) plus
per-step keyword options.  Built-in pipelines may be adjusted, and new
ones defined, in the ``[pipelines]`` config section::

    [pipelines.movie.transfer]
    library = "films"

    [pipelines.grab]
    steps = ["download", "transfer"]
    transfer = { library = "youtube", move = true }
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field

from .actions import ACTIONS, Context, classify, normalize_kind
from .config import Config, deep_merge, parse_value
from .media import Item

BUILTIN: dict[str, dict] = {
    "youtube": {
        "help": "Download URLs with yt-dlp (with subtitles) and copy to a videos library.",
        "steps": ["download", "transfer"],
    },
    "movie": {
        "help": "Name a movie, rename it, fetch subtitles and copy to a movies library.",
        "steps": ["classify", "name", "rename", "subtitles", "transfer"],
        "classify": {"kind": "movie"},
    },
    "video": {
        "help": "Name a home video or clip (asking for a title) and copy to a videos library.",
        "steps": ["classify", "name", "rename", "transfer"],
        "classify": {"kind": "video"},
    },
    "series": {
        "help": "Name TV episodes, rename them, fetch subtitles and copy to a series library.",
        "steps": ["classify", "name", "rename", "subtitles", "transfer"],
        "classify": {"kind": "episode"},
    },
}

# Which pipeline handles items of each kind in auto detection.
KIND_PIPELINE = {"url": "youtube", "movie": "movie", "episode": "series", "video": "video"}


@dataclass
class Pipeline:
    name: str
    steps: list[str]
    options: dict[str, dict] = field(default_factory=dict)
    help: str = ""

    @classmethod
    def from_dict(cls, name: str, d: dict) -> "Pipeline":
        steps = list(d.get("steps", []))
        if not steps:
            raise ValueError(f"pipeline {name!r} has no steps")
        for s in steps:
            if s not in ACTIONS:
                raise ValueError(f"pipeline {name!r}: unknown step {s!r}")
        opts = {k: v for k, v in d.items() if k in ACTIONS and isinstance(v, dict)}
        return cls(name, steps, opts, d.get("help", ""))


def pipelines(config: Config) -> dict[str, Pipeline]:
    """Built-in pipelines merged with those from the config."""
    merged = deep_merge(BUILTIN, config["pipelines"])
    return {n: Pipeline.from_dict(n, d) for n, d in merged.items()}


def parse_overrides(specs: list[str]) -> dict[str, dict]:
    """Parse ``step.key=value`` strings into {step: {key: value}}."""
    out: dict[str, dict] = {}
    for spec in specs:
        lhs, sep, rhs = spec.partition("=")
        step, dot, key = lhs.partition(".")
        if not sep or not dot or not key:
            raise ValueError(f"bad option {spec!r}, want step.key=value")
        if step not in ACTIONS:
            raise ValueError(f"bad option {spec!r}: unknown step {step!r}")
        out.setdefault(step, {})[key.replace("-", "_")] = parse_value(rhs)
    return out


def _check_options(step: str, opts: dict) -> None:
    params = inspect.signature(ACTIONS[step]).parameters
    bad = [k for k in opts if k not in params or k in ("items", "ctx")]
    if bad:
        allowed = [p for p in params if p not in ("items", "ctx")]
        raise ValueError(f"step {step!r} has no option(s) {bad}; options: {allowed}")


def run(pipe: Pipeline, items: list[Item], ctx: Context,
        overrides: dict[str, dict] | None = None) -> list[Item]:
    """Run each step of the pipeline over the items."""
    overrides = overrides or {}
    plan = []
    for step in pipe.steps:
        opts = {**pipe.options.get(step, {}), **overrides.get(step, {})}
        _check_options(step, opts)
        plan.append((step, opts))
    for step, opts in plan:
        shown = " ".join(f"{k}={v!r}" for k, v in opts.items())
        ctx.say(f"== {pipe.name}: {step} {shown}".rstrip())
        items = ACTIONS[step](items, ctx, **opts)
        if not items:
            ctx.say(f"== {pipe.name}: nothing left after {step}")
            break
    return items


def detect(items: list[Item], ctx: Context, as_kind: str | None = None) -> list[tuple[str | None, list[Item]]]:
    """Group items by the pipeline that should handle them.

    URLs go to youtube; files are classified and grouped by kind.  With
    as_kind (a kind or a pipeline name) every item is forced to it.
    Items no pipeline handles are returned under the name None.
    """
    if as_kind in pipelines(ctx.config):
        return [(as_kind, items)]
    kind = normalize_kind(as_kind) if as_kind else None
    classify([it for it in items if it.path], ctx, kind=kind)
    groups: dict[str | None, list[Item]] = {}
    for it in items:
        key = KIND_PIPELINE.get("url" if it.url and it.path is None else it.kind or "")
        groups.setdefault(key, []).append(it)
    order = list(KIND_PIPELINE.values()) + [None]
    return [(name, groups[name]) for name in order if name in groups]
