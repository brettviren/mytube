"""Jellyfin-style names for media files.

Layouts follow the Jellyfin naming guides:

- movies:  ``Title (Year)/Title (Year).ext``
- series:  ``Show (Year)/Season 01/Show S01E02 - Episode Title.ext``
- videos:  configurable template, default ``YYYY/YYYY-MM-DD Title.ext``
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path, PurePosixPath

from .media import probe, probe_tags, sidecar_suffix

DEFAULT_VIDEO_TEMPLATE = "{date:%Y}/{date:%Y-%m-%d} {title}"

_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_SPACES = re.compile(r"\s+")


def sanitize(text: str) -> str:
    """Make text safe as a single path component."""
    text = _BAD_CHARS.sub(" ", str(text))
    text = _SPACES.sub(" ", text).strip(" .")
    return text or "Untitled"


def _with_year(title: str, year) -> str:
    title = sanitize(title)
    return f"{title} ({year})" if year else title


def movie_relpath(info: dict, ext: str, ids: bool = False) -> PurePosixPath:
    base = _with_year(info.get("title") or "Untitled", info.get("year"))
    folder = base
    if ids and info.get("tmdb_id"):
        folder = f"{base} [tmdbid-{info['tmdb_id']}]"
    return PurePosixPath(folder, base + ext)


def _episodes(info: dict) -> list[int]:
    ep = info.get("episode")
    if ep is None:
        return []
    return list(ep) if isinstance(ep, list) else [ep]


def episode_code(info: dict) -> str:
    season = info.get("season", 1)
    if isinstance(season, list):
        season = season[0]
    eps = _episodes(info)
    if not eps:
        if info.get("date"):
            return str(info["date"])
        return f"S{season:02d}"
    code = f"S{season:02d}E{eps[0]:02d}"
    if len(eps) > 1:
        code += f"-E{eps[-1]:02d}"
    return code


def episode_relpath(info: dict, ext: str) -> PurePosixPath:
    show = sanitize(info.get("title") or "Unknown Show")
    folder = _with_year(show, info.get("year"))
    season = info.get("season", 1)
    if isinstance(season, list):
        season = season[0]
    name = f"{show} {episode_code(info)}"
    title = info.get("episode_title")
    if title:
        name += f" - {sanitize(title)}"
    return PurePosixPath(folder, f"Season {season:02d}", name + ext)


_DATE_PATTERNS = [
    re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})[_-]?(\d{2})(\d{2})(\d{2})"),
    re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})"),
    re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)"),
]


def date_from_name(name: str) -> dt.date | None:
    for pat in _DATE_PATTERNS:
        m = pat.search(name)
        if m:
            y, mo, d = (int(x) for x in m.groups()[:3])
            try:
                date = dt.date(y, mo, d)
            except ValueError:
                continue
            if 1900 < y <= dt.date.today().year + 1:
                return date
    return None


def video_date(path: Path, meta: dict | None = None) -> dt.date:
    """Best guess at when a home video was recorded.

    Tries container creation time, then a date in the file name, then
    the file modification time.
    """
    tags = probe_tags(meta if meta is not None else probe(path))
    for key in ("com.apple.quicktime.creationdate", "creation_time", "date"):
        val = tags.get(key)
        if val:
            try:
                return dt.datetime.fromisoformat(val.replace("Z", "+00:00")).date()
            except ValueError:
                pass
    date = date_from_name(path.stem)
    if date:
        return date
    return dt.date.fromtimestamp(path.stat().st_mtime)


_LEADING_DATE = re.compile(
    r"^\s*\d{4}[-_.]?\d{2}[-_.]?\d{2}(?:[ _T-]?\d{2}[.:-]?\d{2}(?:[.:-]?\d{2})?)?(?:[\s_.-]+|$)")


def suggest_title(path: Path, info: dict | None = None) -> str:
    """A cleaned-up title from the file name, or '' for camera-style names.

    A leading date is dropped since the video template adds its own.
    """
    from .classify import looks_like_camera

    title = _LEADING_DATE.sub("", (info or {}).get("title") or path.stem)
    if not title or looks_like_camera(Path(title)):
        return ""
    title = re.sub(r"[._]+", " ", title).strip()
    return sanitize(title) if title else ""


def video_relpath(title: str, date: dt.date, ext: str,
                  template: str = DEFAULT_VIDEO_TEMPLATE) -> PurePosixPath:
    rel = template.format(date=date, title=sanitize(title or "Untitled"))
    parts = [sanitize(p) for p in PurePosixPath(rel).parts]
    return PurePosixPath(*parts[:-1], parts[-1] + ext)


def sidecar_relpath(video_old: Path, video_rel: PurePosixPath, sidecar: Path) -> PurePosixPath:
    """Library-relative path of a sidecar so it matches its video's new name."""
    suffix = sidecar_suffix(video_old, sidecar) or sidecar.suffix
    return video_rel.with_name(video_rel.stem + suffix)
