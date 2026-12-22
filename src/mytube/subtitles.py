"""Find and download subtitles with subliminal."""

from __future__ import annotations

from pathlib import Path


def _configure():
    from subliminal import region

    if not region.is_configured:
        region.configure("dogpile.cache.memory")


def existing(video: Path, langs) -> list[Path]:
    """Subtitle files already next to the video for any of langs."""
    found = []
    for lang in langs:
        found.extend(p for p in video.parent.glob(f"{video.stem}.{lang}*.*")
                     if p.suffix.lower() in (".srt", ".vtt", ".ass", ".ssa", ".sub"))
    return sorted(set(found))


def make_video(path: Path, kind: str | None = None, info: dict | None = None):
    """A subliminal Video for path.

    When kind and info are known (from mytube's classification and
    lookup) they are used rather than subliminal's own guess, which can
    mistake a movie for an episode.
    """
    from subliminal import refine, scan_video
    from subliminal.video import Episode, Movie

    v = scan_video(str(path))
    info = info or {}
    common = {k: getattr(v, k) for k in
              ("source", "release_group", "resolution", "video_codec", "audio_codec")
              if getattr(v, k, None)}
    if kind == "movie" and info.get("title"):
        v = Movie(str(path), info["title"], year=info.get("year"), size=v.size, **common)
    elif kind == "episode" and info.get("title"):
        eps = info.get("episode")
        season = info.get("season", 1)
        v = Episode(str(path), info["title"], season[0] if isinstance(season, list) else season,
                    eps, title=info.get("episode_title"), year=info.get("year"),
                    size=v.size, **common)
    refine(v)
    return v


def fetch(video: Path, langs=("en",), providers: list[str] | None = None,
          provider_configs: dict | None = None, hearing_impaired: bool = False,
          kind: str | None = None, info: dict | None = None) -> list[Path]:
    """Download the best subtitle per language and save it beside video.

    Returns the subtitle files written (``<stem>.<lang>.srt``).
    """
    from babelfish import Language
    from subliminal import download_best_subtitles, save_subtitles

    _configure()
    v = make_video(video, kind, info)
    languages = {Language.fromietf(code) for code in langs}
    kwargs = {}
    if providers:
        kwargs["providers"] = providers
    if provider_configs:
        kwargs["provider_configs"] = provider_configs
    if hearing_impaired:
        kwargs["hearing_impaired"] = True
    before = set(video.parent.iterdir())
    found = download_best_subtitles({v}, languages, **kwargs)
    save_subtitles(v, found.get(v, []))
    after = set(video.parent.iterdir())
    return sorted(p for p in after - before if p.name.startswith(video.stem + "."))
