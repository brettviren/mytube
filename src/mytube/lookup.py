"""Online lookup of canonical titles via mnamer's providers.

Lookups are best effort: any failure (no network, no match) yields None
and callers fall back to what guessit found in the file name.
"""

from __future__ import annotations

import functools


@functools.cache
def movie(title: str, year: int | None = None) -> dict | None:
    """Return {title, year, tmdb_id} for the best TMDb match."""
    try:
        from mnamer.metadata import MetadataMovie
        from mnamer.providers import Tmdb

        query = MetadataMovie(name=title, year=str(year) if year else None)
        for meta in Tmdb().search(query):
            found = {"title": meta.name, "tmdb_id": meta.id_tmdb}
            if meta.year:
                found["year"] = int(str(meta.year)[:4])
            return found
    except Exception:
        return None
    return None


@functools.cache
def episode(series: str, season: int, episode: int) -> dict | None:
    """Return {title, episode_title} for the best TVMaze match."""
    try:
        from mnamer.metadata import MetadataEpisode
        from mnamer.providers import TvMaze

        query = MetadataEpisode(series=series, season=season, episode=episode)
        for meta in TvMaze().search(query):
            return {"title": meta.series, "episode_title": meta.title}
    except Exception:
        return None
    return None
