import pytest

from mytube import pipeline
from mytube.config import Config
from mytube.media import collect

from conftest import touch


def test_collect_attaches_sidecars(tmp_path):
    v = touch(tmp_path / "A.mkv")
    s = touch(tmp_path / "A.en.srt")
    touch(tmp_path / "Orphan.srt")
    items = collect([str(tmp_path)])
    by_name = {it.path.name: it for it in items}
    assert by_name["A.mkv"].sidecars == [s.resolve()]
    assert by_name["Orphan.srt"].kind == "subtitle"
    assert v.resolve() == by_name["A.mkv"].path


def test_detect_groups(tmp_path, ctx):
    touch(tmp_path / "The.Matrix.1999.1080p.mkv")
    touch(tmp_path / "Show.S01E01.mkv")
    touch(tmp_path / "VID_20230101_000000.mp4")
    items = collect([str(tmp_path), "https://example.com/watch?v=x"])
    groups = dict(pipeline.detect(items, ctx))
    assert [len(groups[k]) for k in ("movie", "series", "video", "youtube")] == [1, 1, 1, 1]


def test_detect_forced(tmp_path, ctx):
    touch(tmp_path / "Show.S01E01.mkv")
    groups = pipeline.detect(collect([str(tmp_path)]), ctx, as_kind="video")
    assert [name for name, _ in groups] == ["video"]


def test_overrides():
    assert pipeline.parse_overrides(["transfer.move=true", "name.title=Hello there"]) == {
        "transfer": {"move": True}, "name": {"title": "Hello there"}}
    with pytest.raises(ValueError):
        pipeline.parse_overrides(["nostep.x=1"])


def test_config_pipelines():
    cfg = Config({"pipelines": {"grab": {"steps": ["download", "transfer"],
                                         "transfer": {"library": "yt"}},
                                "movie": {"transfer": {"library": "films"}}}})
    pipes = pipeline.pipelines(cfg)
    assert pipes["grab"].options == {"transfer": {"library": "yt"}}
    assert pipes["movie"].options["transfer"] == {"library": "films"}
    assert pipes["movie"].options["classify"] == {"kind": "movie"}


def test_bad_step_option(tmp_path, ctx):
    pipe = pipeline.Pipeline("p", ["transfer"])
    with pytest.raises(ValueError, match="no option"):
        pipeline.run(pipe, [], ctx, {"transfer": {"bogus": 1}})


def _tree(root):
    touch(root / "in/The.Matrix.1999.1080p.BluRay.mkv", "movie")
    touch(root / "in/The.Matrix.1999.1080p.BluRay.en.srt", "subs")
    touch(root / "in/Some.Show.S01/Some.Show.S01E01.720p.mkv", "ep1")
    touch(root / "in/Some.Show.S01/Some.Show.S01E02.720p.mkv", "ep2")


def test_dry_run_changes_nothing(tmp_path, ctx):
    _tree(tmp_path)
    before = sorted(p for p in tmp_path.rglob("*"))
    ctx.dry_run = True
    pipes = pipeline.pipelines(ctx.config)
    for name, items in pipeline.detect(collect([str(tmp_path / "in")]), ctx):
        steps = [s for s in pipes[name].steps if s != "subtitles"]
        pipeline.run(pipeline.Pipeline(name, steps, pipes[name].options), items, ctx)
    assert sorted(p for p in tmp_path.rglob("*")) == before
    assert any("[dry-run] transfer" in m for m in ctx.msgs)


def test_movie_and_series_pipelines(tmp_path, ctx):
    _tree(tmp_path)
    pipes = pipeline.pipelines(ctx.config)
    for name, items in pipeline.detect(collect([str(tmp_path / "in")]), ctx):
        steps = [s for s in pipes[name].steps if s != "subtitles"]
        pipeline.run(pipeline.Pipeline(name, steps, pipes[name].options), items, ctx)
    lib = tmp_path / "lib"
    movie = lib / "movies/The Matrix (1999)"
    assert (movie / "The Matrix (1999).mkv").read_text() == "movie"
    assert (movie / "The Matrix (1999).en.srt").read_text() == "subs"
    season = lib / "series/Some Show/Season 01"
    assert sorted(p.name for p in season.iterdir()) == ["Some Show S01E01.mkv", "Some Show S01E02.mkv"]
    # renamed in place, old season directory pruned
    assert not (tmp_path / "in/Some.Show.S01").exists()
    assert (tmp_path / "in/Some Show/Season 01/Some Show S01E01.mkv").exists()


def test_video_pipeline_prompts(tmp_path, ctx):
    touch(tmp_path / "in/VID_20231225_100000.mp4", "clip")
    ctx.interactive = True
    ctx.ask = lambda q, d: "Christmas morning"
    pipes = pipeline.pipelines(ctx.config)
    pipeline.run(pipes["video"], collect([str(tmp_path / "in")]), ctx)
    assert (tmp_path / "lib/home/2023/2023-12-25 Christmas morning.mp4").read_text() == "clip"


def test_subtitles_off_with_empty_langs(tmp_path, ctx):
    from mytube.actions import subtitles

    touch(tmp_path / "The.Matrix.1999.1080p.mkv")
    items = collect([str(tmp_path)])
    items[0].kind = "movie"
    subtitles(items, ctx, langs=[])
    assert not any("search" in m for m in ctx.msgs)
