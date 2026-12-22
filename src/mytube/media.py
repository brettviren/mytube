"""Media items and file collection.

An ``Item`` is the unit of work that flows through atomic actions and
pipelines.  It starts as a command line argument (a file or a URL) and
accumulates what is learned about it: its kind, guessed metadata, the
library-relative destination path and any sidecar files (subtitles).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

VIDEO_EXTS = {
    ".mkv", ".mp4", ".m4v", ".avi", ".mov", ".wmv", ".webm", ".mpg", ".mpeg",
    ".ts", ".m2ts", ".mts", ".flv", ".3gp", ".ogv",
}
AUDIO_EXTS = {
    ".mp3", ".flac", ".m4a", ".m4b", ".aac", ".ogg", ".opus", ".wav", ".wma",
    ".alac", ".aiff",
}
SUBTITLE_EXTS = {".srt", ".vtt", ".ass", ".ssa", ".sub", ".idx", ".sup"}

# Item kinds and the Jellyfin library type each belongs in.
KINDS = ("movie", "episode", "video", "audio", "subtitle", "unknown")
LIBRARY_TYPE = {
    "movie": "movies",
    "episode": "series",
    "video": "videos",
    "audio": "music",
}

URL_RE = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)


def is_url(arg: str) -> bool:
    return bool(URL_RE.match(arg))


@dataclass
class Item:
    """One media file (or URL to become one) being processed."""

    source: str
    path: Path | None = None
    url: str | None = None
    root: Path | None = None
    kind: str | None = None
    info: dict = field(default_factory=dict)
    relpath: PurePosixPath | None = None
    sidecars: list[Path] = field(default_factory=list)
    library: str | None = None

    @property
    def label(self) -> str:
        if self.path is not None:
            return str(self.path)
        return self.url or self.source

    @property
    def library_type(self) -> str | None:
        return LIBRARY_TYPE.get(self.kind or "")


def ext_kind(path: Path) -> str | None:
    """Return a coarse kind from the file extension alone."""
    ext = path.suffix.lower()
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in SUBTITLE_EXTS:
        return "subtitle"
    return None


def sidecar_suffix(video: Path, sidecar: Path) -> str | None:
    """Return the part of the sidecar name following the video stem.

    For video ``A.mkv`` and sidecar ``A.en.srt`` this is ``.en.srt``.
    Returns None if the sidecar does not belong to the video.
    """
    stem = video.stem
    name = sidecar.name
    if name.startswith(stem + ".") and name != video.name:
        return name[len(stem):]
    return None


def _attach_sidecars(items: list[Item], loose: list[Path]) -> list[Path]:
    """Attach subtitle files to the video items they match; return leftovers."""
    left = []
    by_dir: dict[Path, list[Item]] = {}
    for it in items:
        by_dir.setdefault(it.path.parent, []).append(it)
    for sub in loose:
        owner = None
        for it in by_dir.get(sub.parent, []):
            if sidecar_suffix(it.path, sub):
                # Prefer the longest matching stem (A.part2 over A).
                if owner is None or len(it.path.stem) > len(owner.path.stem):
                    owner = it
        if owner is None:
            left.append(sub)
        elif sub not in owner.sidecars:
            owner.sidecars.append(sub)
    return left


def collect(args: list[str], include_audio: bool = True) -> list[Item]:
    """Turn command line arguments into Items.

    URLs become URL items.  Files become file items.  Directories are
    walked recursively for media files.  An item's root is the directory
    renames are placed under: the given directory, or a file's parent.
    Subtitle files that match a
    video are attached to it as sidecars rather than becoming items.
    """
    items: list[Item] = []
    loose_subs: list[Path] = []
    for arg in args:
        if is_url(arg):
            items.append(Item(source=arg, url=arg))
            continue
        p = Path(arg).expanduser()
        if p.is_dir():
            root = p.resolve()
            files = sorted(f for f in p.rglob("*") if f.is_file())
        elif p.exists():
            root = p.resolve().parent
            files = [p]
        else:
            raise FileNotFoundError(arg)
        for f in files:
            f = f.resolve()
            kind = ext_kind(f)
            if kind == "subtitle":
                loose_subs.append(f)
            elif kind == "video" or (kind == "audio" and include_audio):
                items.append(Item(source=arg, path=f, root=root))
    file_items = [it for it in items if it.path is not None]
    for sub in _attach_sidecars(file_items, loose_subs):
        items.append(Item(source=str(sub), path=sub, root=sub.parent, kind="subtitle"))
    return items


def probe(path: Path) -> dict:
    """Return ffprobe format/stream metadata or {} if unavailable."""
    if not shutil.which("ffprobe"):
        return {}
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "quiet", "-print_format", "json",
             "-show_format", "-show_streams", str(path)],
            capture_output=True, text=True, timeout=60, check=True,
        ).stdout
        return json.loads(out)
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
        return {}


def probe_tags(meta: dict) -> dict:
    """Flatten format and stream tags into one lower-cased dict."""
    tags = {}
    for s in meta.get("streams", []):
        for k, v in (s.get("tags") or {}).items():
            tags.setdefault(k.lower(), v)
    for k, v in (meta.get("format", {}).get("tags") or {}).items():
        tags[k.lower()] = v
    return tags
