"""Find and download subtitles with subliminal."""

from __future__ import annotations

from dataclasses import dataclass, field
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


@dataclass
class Fetched:
    """Outcome of a subtitle search for one video."""

    files: list[Path] = field(default_factory=list)  # subtitle files written
    candidates: int = 0                              # subtitles the providers offered
    problems: dict[str, str] = field(default_factory=dict)  # provider -> what went wrong
    skipped: dict[str, str] = field(default_factory=dict)   # provider -> why it did not apply
    embedded: list[str] = field(default_factory=list)       # requested langs inside the video


def reason(err: Exception) -> str:
    """A short, human reason for a provider error."""
    import requests

    if isinstance(err, requests.Timeout):
        return "timed out"
    if isinstance(err, requests.ConnectionError):
        from urllib.parse import urlparse

        host = urlparse(err.request.url).hostname if err.request is not None else None
        return f"cannot reach {host}" if host else "cannot connect"
    if isinstance(err, requests.HTTPError) and err.response is not None:
        return f"HTTP {err.response.status_code} {err.response.reason}".rstrip()
    return f"{type(err).__name__}: {err}" if str(err) else type(err).__name__


def explain(provider, err: Exception) -> str:
    """A short reason for a provider's download failure.

    OpenSubtitles.com answers an exhausted quota with HTTP 406, which
    subliminal reports as a lost session, so ask the account directly.
    """
    from subliminal.exceptions import DownloadLimitExceeded

    if isinstance(err, DownloadLimitExceeded):
        return "download quota exceeded"
    if hasattr(provider, "user_infos"):
        try:
            data = provider.user_infos().get("data") or {}
        except Exception:
            data = {}
        if data.get("remaining_downloads", 1) <= 0:
            msg = "download quota exceeded"
            if data.get("downloads_count") is not None:
                msg += f" ({data['downloads_count']} used)"
            if data.get("reset_time_utc"):
                msg += f", resets {data['reset_time_utc']}"
            return msg
    return reason(err)


def _pool_class():
    from subliminal.core import ProviderPool, ProviderResult, ProviderResultStatus
    from subliminal.extensions import provider_manager
    from subliminal.exceptions import DiscardingError

    class Pool(ProviderPool):
        """A ProviderPool that remembers why each provider failed or was skipped."""

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.problems: dict[str, str] = {}
            self.skipped: dict[str, str] = {}

        def list_subtitles_provider(self, provider, video, languages):
            languages = set(languages)
            plugin = provider_manager[provider].plugin
            status = None
            if not plugin.check(video):
                self.skipped[provider] = "does not cover this kind of video"
                status = ProviderResultStatus.UNSUPPORTED_VIDEO
            elif not (offered := plugin.check_languages(languages)):
                self.skipped[provider] = "offers none of the languages"
                status = ProviderResultStatus.UNSUPPORTED_LANGUAGES
            else:
                try:
                    found = self[provider].list_subtitles(video, offered)
                except Exception as err:
                    self.problems.setdefault(provider, f"search failed: {reason(err)}")
                    status = (ProviderResultStatus.OUTAGE if isinstance(err, DiscardingError)
                              else ProviderResultStatus.FAILURE)
                else:
                    return ProviderResult(provider, video, languages, subtitles=found)
            return ProviderResult(provider, video, languages, status=status)

        def download_subtitle(self, subtitle):
            name = subtitle.provider_name
            if name in self.discarded_providers:
                return False
            try:
                self[name].download_subtitle(subtitle)
            except Exception as err:
                self.problems.setdefault(name, explain(self.initialized_providers.get(name), err))
                if isinstance(err, DiscardingError):
                    self._discard_provider(name)
                else:
                    self.failed_providers.add(name)
                return False
            return subtitle.is_valid()

    return Pool


def fetch(video: Path, langs=("en",), providers: list[str] | None = None,
          provider_configs: dict | None = None, hearing_impaired: bool = False,
          kind: str | None = None, info: dict | None = None,
          skip_embedded: bool = True) -> Fetched:
    """Download the best subtitle per language and save it beside video.

    Subtitles are written as ``<stem>.<lang>.srt``.  The result also
    counts the candidates found and why any provider failed, so "none
    exist" can be told apart from "none could be downloaded".  Languages
    the video already carries as embedded tracks are not searched unless
    skip_embedded is false.
    """
    from babelfish import Language
    from subliminal import save_subtitles

    _configure()
    v = make_video(video, kind, info)
    wanted = {code: Language.fromietf(code) for code in langs}
    result = Fetched(embedded=[c for c, lang in wanted.items() if lang in v.subtitle_languages])
    languages = set(wanted.values())
    if skip_embedded:
        languages -= v.subtitle_languages
    if not languages:
        return result
    with _pool_class()(providers=providers or None, provider_configs=provider_configs or {}) as pool:
        candidates = pool.list_subtitles(v, languages)
        result.candidates = len(candidates)
        found = pool.download_best_subtitles(
            candidates, v, languages,
            subtitle_categories="hi,n" if hearing_impaired else "")
        result.problems = dict(pool.problems)
        result.skipped = dict(pool.skipped)
    before = set(video.parent.iterdir())
    save_subtitles(v, found)
    after = set(video.parent.iterdir())
    result.files = sorted(p for p in after - before if p.name.startswith(video.stem + "."))
    return result
