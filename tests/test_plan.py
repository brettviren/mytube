import os
import tomllib

import pytest

from mytube import plan
from mytube.media import collect
from mytube.transfer import parse_chmod

from conftest import touch


@pytest.fixture
def mixed(tmp_path):
    old = tmp_path / "old"
    for name in ("The.Matrix.1999.1080p.mkv", "The.Matrix.1999.1080p.en.srt",
                 "Show.S01E01.mkv", "2019-07-04 Fireworks.mp4", "song.mp3"):
        touch(old / name, name)
    return old


def test_make_dump_load(mixed, ctx, tmp_path):
    entries = plan.make(collect([str(mixed)]), ctx)
    text = plan.dump(entries, move=True, subtitles=["en"], sources=[str(mixed)])
    (tmp_path / "p.toml").write_text(text)
    defaults, loaded = plan.load(tmp_path / "p.toml")
    assert defaults == {"move": True, "subtitles": ["en"]}
    got = {os.path.basename(e["source"]): (e["kind"], e["library"], e["name"]) for e in loaded}
    assert got["The.Matrix.1999.1080p.mkv"] == ("movie", "movies", "The Matrix (1999)/The Matrix (1999).mkv")
    assert got["Show.S01E01.mkv"] == ("episode", "series", "Show/Season 01/Show S01E01.mkv")
    assert got["2019-07-04 Fireworks.mp4"] == ("video", "home", "2019/2019-07-04 Fireworks.mp4")
    assert got["song.mp3"][0] == "skip"
    assert any(e.get("sidecars") for e in loaded)


def test_plan_quotes_odd_names(tmp_path, ctx):
    f = touch(tmp_path / 'He said "hi" \\ bye.mkv')
    text = plan.dump(plan.make(collect([str(f)]), ctx))
    assert tomllib.loads(text)["item"][0]["source"] == str(f)


def test_check_reports_all_problems(mixed, ctx):
    src = str(mixed / "Show.S01E01.mkv")
    entries = [
        {"source": src, "kind": "film", "library": "series", "name": "a.mkv"},
        {"source": src, "kind": "episode", "library": "nope", "name": "a.mkv"},
        {"source": src, "kind": "episode", "library": "series", "name": "../a.mkv"},
        {"source": src, "kind": "episode", "library": "series", "name": "a.mp4"},
        {"source": src, "kind": "episode", "library": "series", "name": "b.mkv"},
        {"source": src, "kind": "episode", "library": "series", "name": "b.mkv"},
        {"source": str(mixed / "gone.mkv"), "kind": "video", "library": "home", "name": "c.mkv"},
        {"source": "", "kind": "skip", "library": "", "name": ""},
    ]
    errors = "\n".join(plan.check(entries, ctx))
    for want in ("kind 'film'", "unknown library 'nope'", "relative path", "changes the extension",
                 "same destination", "is not a file"):
        assert want in errors
    assert len(plan.check(entries, ctx)) == 6


def test_apply_moves_by_rename(mixed, ctx, tmp_path):
    entries = plan.make(collect([str(mixed)]), ctx)
    for e in entries:
        if e["kind"] == "video":
            e["name"] = "2019/2019-07-04 Fireworks on the lake.mp4"
    p = tmp_path / "p.toml"
    p.write_text(plan.dump(entries, move=True))
    inode = (mixed / "The.Matrix.1999.1080p.mkv").stat().st_ino
    plan.apply(p, ctx)
    lib = tmp_path / "lib"
    movie = lib / "movies/The Matrix (1999)/The Matrix (1999).mkv"
    assert movie.stat().st_ino == inode           # renamed, not copied
    assert (movie.parent / "The Matrix (1999).en.srt").exists()
    assert (lib / "home/2019/2019-07-04 Fireworks on the lake.mp4").read_text() == "2019-07-04 Fireworks.mp4"
    assert (lib / "series/Show/Season 01/Show S01E01.mkv").exists()
    assert sorted(p.name for p in mixed.iterdir()) == ["song.mp3"]


def test_apply_refuses_bad_plan(mixed, ctx, tmp_path):
    p = tmp_path / "p.toml"
    p.write_text(f'[[item]]\nsource = "{mixed}/Show.S01E01.mkv"\nkind = "episode"\n'
                 'library = "series"\nname = "x.mp4"\n')
    with pytest.raises(plan.PlanError):
        plan.apply(p, ctx)
    assert (mixed / "Show.S01E01.mkv").exists()
    assert not (tmp_path / "lib").exists()


def test_parse_chmod():
    assert parse_chmod(None) == (None, None)
    assert parse_chmod("D2775,F664") == (0o2775, 0o664)
    assert parse_chmod("F600") == (None, 0o600)
    assert parse_chmod("Dg+s,ug+w") is None
