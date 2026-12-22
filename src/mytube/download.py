"""Download media with yt-dlp."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_TEMPLATE = "%(channel,uploader|Unknown)s/%(title)s [%(id)s].%(ext)s"


@dataclass
class Downloaded:
    url: str
    path: Path
    title: str = ""
    sidecars: list[Path] = field(default_factory=list)
    info: dict = field(default_factory=dict)


def ydl_options(directory: Path, template: str = DEFAULT_TEMPLATE,
                cookies: Path | None = None, fmt: str | None = None,
                sub_langs: list[str] | tuple[str, ...] = ("en",),
                auto_subs: bool = True, sub_format: str = "srt",
                quiet: bool = False) -> dict:
    opts = {
        "paths": {"home": str(directory)},
        "outtmpl": {"default": template},
        "windowsfilenames": True,
        "quiet": quiet,
        "noprogress": quiet,
    }
    if cookies:
        opts["cookiefile"] = str(cookies)
    if fmt:
        opts["format"] = fmt
    if sub_langs:
        opts.update({
            "writesubtitles": True,
            "writeautomaticsub": auto_subs,
            "subtitleslangs": list(sub_langs),
        })
        if sub_format:
            opts["postprocessors"] = [
                {"key": "FFmpegSubtitlesConvertor", "format": sub_format},
            ]
    return opts


def _entries(info: dict):
    if info.get("_type") == "playlist":
        for e in info.get("entries") or []:
            if e:
                yield from _entries(e)
    else:
        yield info


def download(url: str, opts: dict, dry_run: bool = False) -> list[Downloaded]:
    """Download url (a video or playlist) and return what was produced.

    With dry_run, only metadata is fetched and the would-be file names
    are returned.
    """
    import yt_dlp

    results = []
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=not dry_run)
        info = ydl.sanitize_info(info)
        for entry in _entries(info):
            if dry_run:
                path = Path(ydl.prepare_filename(entry))
                subs = []
            else:
                reqs = entry.get("requested_downloads") or [{}]
                path = Path(reqs[0].get("filepath") or ydl.prepare_filename(entry))
                subs = [Path(s["filepath"]) for s in
                        (entry.get("requested_subtitles") or {}).values()
                        if s.get("filepath")]
                subs = [_converted(s, opts) for s in subs]
                subs = [s for s in subs if s.exists()]
            results.append(Downloaded(
                url=entry.get("webpage_url") or url, path=path,
                title=entry.get("title", ""), sidecars=subs,
                info={k: entry.get(k) for k in
                      ("id", "title", "channel", "uploader", "upload_date",
                       "duration", "extractor")},
            ))
    return results


def _converted(sub: Path, opts: dict) -> Path:
    """Path of a subtitle after the format conversion postprocessor."""
    for pp in opts.get("postprocessors", []):
        if pp.get("key") == "FFmpegSubtitlesConvertor":
            conv = sub.with_suffix("." + pp["format"])
            if conv.exists():
                return conv
    return sub
