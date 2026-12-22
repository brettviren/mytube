import datetime as dt
from pathlib import Path, PurePosixPath

import pytest

from mytube import naming
from mytube.classify import classify


@pytest.mark.parametrize("name, kind", [
    ("The.Matrix.1999.1080p.BluRay.x264-GRP.mkv", "movie"),
    ("Some.Show.S01E02.720p.WEB.mkv", "episode"),
    ("VID_20231225_100000.mp4", "video"),
    ("PXL_20240101_120000123.mp4", "video"),
    ("birthday party.mp4", "video"),
    ("2019-07-04 Fireworks.mp4", "video"),
    ("Me at the zoo [jNQXAC9IVRw].webm", "video"),
    ("The.Daily.Show.2019.07.04.720p.mkv", "episode"),
    ("song.flac", "audio"),
    ("notes.txt", "unknown"),
])
def test_classify(tmp_path, name, kind):
    p = tmp_path / name
    p.write_text("")
    assert classify(p, use_probe=False)[0] == kind


def test_classify_uses_directories(tmp_path):
    p = tmp_path / "Other.Show" / "Season 2" / "03 - pilot.mkv"
    p.parent.mkdir(parents=True)
    p.write_text("")
    kind, info = classify(p, root=tmp_path)
    assert kind == "episode"
    assert (info["title"], info["season"], info["episode"]) == ("Other Show", 2, 3)


def test_movie_relpath():
    rel = naming.movie_relpath({"title": "The Matrix", "year": 1999}, ".mkv")
    assert rel == PurePosixPath("The Matrix (1999)/The Matrix (1999).mkv")
    rel = naming.movie_relpath({"title": "Alien", "year": 1979, "tmdb_id": 348}, ".mkv", ids=True)
    assert rel.parts[0] == "Alien (1979) [tmdbid-348]"


def test_episode_relpath():
    info = {"title": "Show: Name", "season": 1, "episode": [3, 4], "episode_title": "A/B"}
    rel = naming.episode_relpath(info, ".mkv")
    assert rel == PurePosixPath("Show Name/Season 01/Show Name S01E03-E04 - A B.mkv")


def test_video_relpath_and_date(tmp_path):
    p = tmp_path / "VID_20231225_100000.mp4"
    p.write_text("")
    when = naming.video_date(p, meta={})
    assert when == dt.date(2023, 12, 25)
    assert naming.video_relpath("Xmas", when, ".mp4") == PurePosixPath("2023/2023-12-25 Xmas.mp4")
    assert naming.suggest_title(p) == ""
    assert naming.suggest_title(Path("birthday_party.mp4")) == "birthday party"


def test_sidecar_relpath():
    rel = naming.sidecar_relpath(Path("/x/Old.Name.mkv"), PurePosixPath("New (2000)/New (2000).mkv"),
                                 Path("/x/Old.Name.en.forced.srt"))
    assert rel == PurePosixPath("New (2000)/New (2000).en.forced.srt")


@pytest.mark.parametrize("name, title", [
    ("2019-07-04 Fireworks.mp4", "Fireworks"),
    ("20190704_Fireworks.mp4", "Fireworks"),
    ("2019-07-04 18.30 Fireworks.mp4", "Fireworks"),
    ("2019-07-04.mp4", ""),
    ("1984 remembered.mp4", "1984 remembered"),
])
def test_suggest_title_drops_leading_date(name, title):
    assert naming.suggest_title(Path(name)) == title
