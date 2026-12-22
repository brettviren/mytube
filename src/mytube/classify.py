"""Determine the library kind of a media file."""

from __future__ import annotations

import re
from pathlib import Path

from guessit import guessit

from .media import ext_kind, probe, probe_tags

# File names typical of phones, cameras and screen recorders.
CAMERA_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"^(VID|IMG|PXL|MVI|MOV|DSC|DSCF|DJI|GOPR|GOPRO|GH\d\d|GX\d\d|MAH|CIMG)[_-]?\d",
        r"^\d{8}[_-]\d{6}",
        r"^\d{4}-\d{2}-\d{2}[ _-]\d{2}[.:-]?\d{2}",
        r"^(signal|whatsapp video|screen ?recording|screencast|video)[ _-]?\d",
        r"^(trim|clip)[._-]",
    )
]

# Names starting with a date are personal videos (guessit would take
# "2019-07-04 Fireworks" for an episode of a daily show "Fireworks").
LEADING_DATE = re.compile(r"^\d{4}[-_.]?\d{2}[-_.]?\d{2}(?!\d)")

# yt-dlp's default naming ends with "[<11 character video id>]".
YOUTUBE_ID = re.compile(r"\[([A-Za-z0-9_-]{11})\]$")

# guessit keys that indicate a release (as opposed to a personal clip).
RELEASE_KEYS = {
    "source", "screen_size", "video_codec", "audio_codec", "release_group",
    "streaming_service", "edition", "video_profile", "audio_channels",
}

# Metadata tags written by phones and cameras.
CAMERA_TAGS = (
    "com.apple.quicktime.make", "com.apple.quicktime.model", "make", "model",
    "com.android.version", "com.android.manufacturer", "location",
    "com.apple.quicktime.location.iso6709",
)


def guess(path: Path, root: Path | None = None, kind: str | None = None) -> dict:
    """Run guessit on the path, including directories below root.

    Including parent directory names lets guessit see show names and
    season numbers that only appear in directory names.
    """
    try:
        name = str(path.relative_to(root)) if root else path.name
    except ValueError:
        name = path.name
    options = {}
    if kind in ("movie", "episode"):
        options["type"] = kind
    return dict(guessit(name, options))


def looks_like_camera(path: Path) -> bool:
    return any(p.search(path.stem) for p in CAMERA_PATTERNS)


def has_camera_tags(meta: dict) -> bool:
    tags = probe_tags(meta)
    return any(t in tags for t in CAMERA_TAGS)


def classify(path: Path, root: Path | None = None, use_probe: bool = True) -> tuple[str, dict]:
    """Return (kind, info) for a file.

    kind is one of movie, episode, video, audio, subtitle or unknown.
    Camera-style names, names starting with a date and YouTube downloads
    are videos; guessit decides between movie and episode otherwise.
    info holds the guessit result (and ffprobe data when consulted).
    """
    coarse = ext_kind(path)
    if coarse in (None, "audio", "subtitle"):
        return coarse or "unknown", {}
    if looks_like_camera(path) or LEADING_DATE.match(path.stem):
        return "video", {"title": path.stem}
    m = YOUTUBE_ID.search(path.stem)
    if m:
        return "video", {"title": path.stem, "youtube_id": m[1]}
    info = guess(path, root)
    if info.get("type") == "episode" and ("episode" in info or "date" in info):
        return "episode", info
    if "year" in info or RELEASE_KEYS & info.keys():
        if use_probe:
            meta = probe(path)
            if meta and has_camera_tags(meta):
                info["probe"] = meta
                return "video", info
        return "movie", info
    return "video", info
